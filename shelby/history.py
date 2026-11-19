"""Keep a conversation inside the model's input budget.

Without this, a long conversation eventually gets bounced by Anthropic with a 400
("input length exceeds context limit"). fit_to_budget() counts the pre-send tokens
and drops the oldest messages until the payload is back under the cap.

Trimming keeps the payload valid:
  - The last (current) message is always kept. If it alone is over the cap, that's
    a user-input problem, and the API will say so.
  - When an assistant message containing a tool_use is dropped, its tool_result
    (the next message) is dropped too, or the API rejects the orphan.
"""

from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

# Anthropic's window is 200k on modern models; 150k leaves headroom for the
# model's own output and cached-write overhead.
_INPUT_TOKEN_CAP = int(os.getenv("SHELBY_INPUT_TOKEN_CAP", "150000"))


def _is_orphan_tool_result(msg: dict) -> bool:
    """True for a user turn carrying tool_result blocks."""
    content = msg.get("content")
    if msg.get("role") != "user" or not isinstance(content, list):
        return False
    return any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def _count_tokens(client, model: str, system, tools, messages: list[dict]) -> int:
    """Anthropic's pre-send count. On failure, report "over the cap" so we trim
    rather than send a payload we couldn't size."""
    try:
        kwargs: dict[str, Any] = {"model": model, "messages": messages}
        if system is not None:
            kwargs["system"] = system
        if tools is not None:
            kwargs["tools"] = tools
        return client.messages.count_tokens(**kwargs).input_tokens
    except Exception as exc:
        log.warning("count_tokens failed (%s); treating payload as over cap", exc)
        return _INPUT_TOKEN_CAP + 1


def fit_to_budget(client, model: str, system, tools, messages: list[dict]) -> list[dict]:
    """Return *messages* trimmed from the front so the request fits under the cap."""
    # Cheap gate: ~4 characters per token, so anything under cap * 3 characters is
    # nowhere near the limit and doesn't need an API call to confirm.
    if sum(len(str(m.get("content", ""))) for m in messages) < _INPUT_TOKEN_CAP * 3:
        return messages

    count = initial = _count_tokens(client, model, system, tools, messages)
    if count <= _INPUT_TOKEN_CAP:
        return messages

    trimmed, dropped = list(messages), 0
    while len(trimmed) > 1 and count > _INPUT_TOKEN_CAP:
        trimmed.pop(0)
        dropped += 1
        while len(trimmed) > 1 and _is_orphan_tool_result(trimmed[0]):
            trimmed.pop(0)
            dropped += 1
        count = _count_tokens(client, model, system, tools, trimmed)

    log.warning(
        "Dropped %d oldest message(s) to fit the %d-token input cap (was %d, now %d).",
        dropped, _INPUT_TOKEN_CAP, initial, count,
    )
    return trimmed
