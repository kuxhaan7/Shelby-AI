"""Core agent loop — Claude with tool use, memory, and model fallback."""

from __future__ import annotations

import logging
import os
from collections.abc import Generator
from dataclasses import dataclass
from typing import Any

import anthropic

from .history import fit_to_budget
from .memory.notes import NotesStore
from .prompts import system_blocks
from .skills.registry import SkillRegistry
from .tools import TOOL_SCHEMAS, dispatch

log = logging.getLogger(__name__)

# Ordered fallback chain: primary first, cheapest/fastest last.
# Override the primary via SHELBY_MODEL; the rest of the chain is fixed.
_PRIMARY = os.getenv("SHELBY_MODEL", "claude-sonnet-5")

# dict.fromkeys de-duplicates while preserving order (SHELBY_MODEL may already
# be one of the fallbacks).
MODEL_CHAIN: list[str] = list(dict.fromkeys([
    _PRIMARY,
    "claude-sonnet-4-6",
    "claude-haiku-4-5-20251001",
]))

# Only fall back on transient / capacity errors, not on bad-request / auth errors.
_FALLBACK_STATUS_CODES = {429, 500, 502, 503, 529}


def _cached_tools() -> list[dict]:
    """Tool schemas with a cache breakpoint on the last one, so the whole tools
    payload is cached across turns. Copies the list; TOOL_SCHEMAS stays unmutated."""
    tools = list(TOOL_SCHEMAS)
    tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}
    return tools


@dataclass
class TokenUsage:
    """Token counts accumulated across every model call in one chat."""

    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def add(self, usage: Any) -> None:
        self.input_tokens += getattr(usage, "input_tokens", 0) or 0
        self.output_tokens += getattr(usage, "output_tokens", 0) or 0
        self.cache_read_tokens += getattr(usage, "cache_read_input_tokens", 0) or 0
        self.cache_write_tokens += getattr(usage, "cache_creation_input_tokens", 0) or 0

    def log(self) -> None:
        log.info(
            "tokens [%s] in=%d out=%d cache_read=%d cache_write=%d",
            self.model, self.input_tokens, self.output_tokens,
            self.cache_read_tokens, self.cache_write_tokens,
        )


def _should_fall_back(exc: Exception, model: str) -> bool:
    """True for transient errors (rate limit, 5xx, network) when a cheaper model remains."""
    transient = isinstance(exc, (anthropic.RateLimitError, anthropic.APIConnectionError)) or (
        isinstance(exc, anthropic.APIStatusError) and exc.status_code in _FALLBACK_STATUS_CODES
    )
    return transient and model != MODEL_CHAIN[-1]


class ShelbyAgent:
    """Claude agent with tool use, memory, skills, and model fallback.

    public=True builds the website's agent: no tools, no memory, no skills. It never
    opens the owner's stores, so a conversation with it has nothing private to reach.
    """

    def __init__(
        self,
        public: bool = False,
        notes_store: NotesStore | None = None,
        skill_registry: SkillRegistry | None = None,
    ) -> None:
        self._client = anthropic.Anthropic()
        self._public = public
        self._notes = None if public else (notes_store or NotesStore())
        self._skills = None if public else (skill_registry or SkillRegistry())

    def chat(self, messages: list[dict], max_iterations: int = 6) -> str:
        """Run the full agentic loop and return the final text response."""
        text, _ = self.chat_with_usage(messages, max_iterations)
        return text

    def chat_with_usage(
        self, messages: list[dict], max_iterations: int = 6,
        collect_files: list[str] | None = None,
    ) -> tuple[str, TokenUsage]:
        """Like chat() but also returns accumulated TokenUsage.

        Pass a list as *collect_files* to receive the paths of any files the
        agent queued for delivery (via the send_file tool) during this call.
        """
        for model in MODEL_CHAIN:
            try:
                text, usage = self._run(messages, model, max_iterations, collect_files)
                usage.log()
                return text, usage
            except Exception as exc:
                if not _should_fall_back(exc, model):
                    raise
                log.warning("Model %s failed (%s), falling back.", model, exc)
        raise RuntimeError("unreachable: MODEL_CHAIN is never empty")

    def _run(
        self, messages: list[dict], model: str, max_iterations: int,
        collect_files: list[str] | None = None,
    ) -> tuple[str, TokenUsage]:
        msgs = list(messages)
        usage = TokenUsage(model=model)
        system = system_blocks(self._public)
        tools = [] if self._public else _cached_tools()

        for _ in range(max_iterations):
            # A tool-use loop appends a tool_result every round, so re-check the
            # input budget each iteration.
            msgs = fit_to_budget(self._client, model, system, tools or None, msgs)

            kwargs: dict[str, Any] = dict(model=model, max_tokens=2048, system=system, messages=msgs)
            if tools:
                kwargs["tools"] = tools
            response = self._client.messages.create(**kwargs)
            usage.add(response.usage)

            # The public agent has no tools, so a tool_use stop is never acted on.
            if response.stop_reason != "tool_use" or self._public:
                return _extract_text(response), usage

            msgs.append({"role": "assistant", "content": response.content})
            msgs.append({"role": "user", "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": str(dispatch(
                        block.name, block.input,
                        notes_store=self._notes, skill_registry=self._skills, outbox=collect_files,
                    )),
                }
                for block in response.content if block.type == "tool_use"
            ]})

        return "Max iterations reached.", usage

    def stream(self, messages: list[dict]) -> Generator[str, None, None]:
        """Stream the final response. No tool calls on this path."""
        system = system_blocks(self._public)
        for model in MODEL_CHAIN:
            try:
                msgs = fit_to_budget(self._client, model, system, None, messages)
                with self._client.messages.stream(
                    model=model, max_tokens=2048, system=system, messages=msgs
                ) as stream:
                    yield from stream.text_stream
                    usage = TokenUsage(model)
                    usage.add(stream.get_final_message().usage)
                    usage.log()
                return
            except Exception as exc:
                if not _should_fall_back(exc, model):
                    raise
                log.warning("Stream model %s failed (%s), falling back.", model, exc)


def _extract_text(response: Any) -> str:
    return "".join(b.text for b in response.content if hasattr(b, "text"))
