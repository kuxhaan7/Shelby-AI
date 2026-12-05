"""Core agent loop — Claude with tool use, memory, and model fallback."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any

import anthropic

from . import llm, mcp_client
from .api.rbac import OWNER_USER, User
from .history import fit_to_budget
from .memory.notes import NotesStore
from .prompts import system_blocks
from .skills.registry import SkillRegistry
from .tools import dispatch, schemas_for

log = logging.getLogger(__name__)

# Ordered fallback chain: Sonnet 5.5 first, then Sonnet 4.6, then the Haikus.
# Override the primary via SHELBY_MODEL; the rest of the chain is fixed. Every model here must
# be in llm.PRICES_PER_MILLION, or a fallback call is recorded as $0 and the spend cap misses it.
_PRIMARY = os.getenv("SHELBY_MODEL", "claude-sonnet-5-5")

# dict.fromkeys de-duplicates while preserving order (SHELBY_MODEL may already
# be one of the fallbacks).
MODEL_CHAIN: list[str] = list(dict.fromkeys([
    _PRIMARY,
    "claude-sonnet-5-5",
    "claude-sonnet-4-6",
    "claude-haiku-5-5",
    "claude-haiku-4-5",
]))

# Only fall back on transient / capacity errors, not on bad-request / auth errors.
_FALLBACK_STATUS_CODES = {429, 500, 502, 503, 529}


def _cached_tools(user: User, allowed: frozenset[str] | None = None) -> list[dict]:
    """The tools this user may use (narrowed to `allowed` when given), with a cache breakpoint on
    the last one so the whole tools payload is cached across turns. Builds a new list; the shared
    schemas stay unmutated."""
    tools = schemas_for(user)
    if allowed is not None:
        tools = [t for t in tools if t["name"] in allowed]
    if tools:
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
    cost_usd: float = 0.0

    def add(self, usage: Any) -> None:
        self.input_tokens += getattr(usage, "input_tokens", 0) or 0
        self.output_tokens += getattr(usage, "output_tokens", 0) or 0
        self.cache_read_tokens += getattr(usage, "cache_read_input_tokens", 0) or 0
        self.cache_write_tokens += getattr(usage, "cache_creation_input_tokens", 0) or 0

    def log(self) -> None:
        """Log the totals and add them to the shared spend count (so the daily cap sees them)."""
        self.cost_usd = llm.record_usage(self.model, self.input_tokens, self.output_tokens,
                                         self.cache_read_tokens, self.cache_write_tokens)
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
    """Claude agent with tool use, memory, skills, and model fallback. It acts for `user`
    (the owner by default) and can only use that user's tools. The website's chat is public_chat."""

    def __init__(
        self,
        user: User = OWNER_USER,
        notes_store: NotesStore | None = None,
        skill_registry: SkillRegistry | None = None,
        *,
        system: str | None = None,
        allowed_tools: frozenset[str] | None = None,
        model: str | None = None,
        usage_sink: Callable[[TokenUsage], None] | None = None,
    ) -> None:
        mcp_client.ensure_registered()  # adds MCP tools when SHELBY_MCP=on (once per process)
        self._client = anthropic.Anthropic()
        self._user = user
        self._notes = notes_store or NotesStore()
        self._skills = skill_registry or SkillRegistry()
        self._system = system
        self._allowed_tools = allowed_tools
        self._models = list(dict.fromkeys([model, *MODEL_CHAIN])) if model else MODEL_CHAIN
        self._usage_sink = usage_sink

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
        for model in self._models:
            try:
                text, usage = self._run(messages, model, max_iterations, collect_files)
                usage.log()
                self._report(usage)
                return text, usage
            except Exception as exc:
                if not _should_fall_back(exc, model):
                    raise
                log.warning("Model %s failed (%s), falling back.", model, exc)
        raise RuntimeError("unreachable: MODEL_CHAIN is never empty")

    def _report(self, usage: TokenUsage) -> None:
        """Hand the finished chat's usage to the sink. A broken sink never breaks the chat."""
        if self._usage_sink is None:
            return
        try:
            self._usage_sink(usage)
        except Exception:
            log.exception("usage sink failed; continuing")

    def _run(
        self, messages: list[dict], model: str, max_iterations: int,
        collect_files: list[str] | None = None,
    ) -> tuple[str, TokenUsage]:
        msgs = list(messages)
        usage = TokenUsage(model=model)
        system = system_blocks(self._system)
        tools = _cached_tools(self._user, self._allowed_tools)

        for _ in range(max_iterations):
            # A tool-use loop appends a tool_result every round, so re-check the
            # input budget each iteration.
            msgs = fit_to_budget(self._client, model, system, tools or None, msgs)

            # A user who may use no tools gets a plain chat; the API rejects an empty tools list.
            response = self._client.messages.create(
                model=model, max_tokens=2048, system=system, messages=msgs, **({"tools": tools} if tools else {}),
            )
            usage.add(response.usage)

            if response.stop_reason != "tool_use":
                return _extract_text(response), usage

            msgs.append({"role": "assistant", "content": response.content})
            msgs.append({"role": "user", "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": self._call_tool(block, collect_files),
                }
                for block in response.content if block.type == "tool_use"
            ]})

        return "Max iterations reached.", usage

    def _call_tool(self, block: Any, collect_files: list[str] | None) -> str:
        if self._allowed_tools is not None and block.name not in self._allowed_tools:
            return f"Tool {block.name} is not available to this agent."
        return str(dispatch(
            block.name, block.input,
            notes_store=self._notes, skill_registry=self._skills, outbox=collect_files, user=self._user,
        ))

    def stream(self, messages: list[dict]) -> Generator[str, None, None]:
        """Stream the final response. No tool calls on this path."""
        system = system_blocks()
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
