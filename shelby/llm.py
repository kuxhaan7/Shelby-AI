"""One door for model calls: LiteLLM underneath, with opt-in caching and cost tracking.

Caching is exact-match only (same model, same full prompt, same settings) and OFF unless a
call asks for it with cache=True. Ask only when the whole prompt already decides who may
see the answer. The RAG answer call qualifies, because the retrieved sources are inside the
prompt, so a public prompt and an owner prompt can never share an entry. Never cache calls
that use tools or private memory.

Settings (environment):
    SHELBY_MODEL          model to use, e.g. claude-sonnet-5-5 (default)
    SHELBY_LLM_CACHE      "off" disables the cache entirely (default: on, opt-in per call)
    SHELBY_LLM_CACHE_TTL  seconds an entry lives (default 3600)
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from typing import Any

# Use the price list bundled with the package instead of downloading one at import time.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

import litellm  # noqa: E402
from litellm.caching.caching import Cache, CacheMode  # noqa: E402

log = logging.getLogger(__name__)

litellm.suppress_debug_info = True

DEFAULT_MODEL = "claude-sonnet-5-5"

# Dollars per million tokens (input, output). The price list bundled with the pinned LiteLLM
# predates these models, so without this every call would be recorded as costing $0.
# Source: Anthropic's published pricing as of 2026-11-03. Update here when prices change.
PRICES_PER_MILLION: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-haiku-5-5": (0.10, 0.50),
    # Older models in the agent's fallback chain (shelby/agent.py MODEL_CHAIN).
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-haiku-4-5-20251001": (1.00, 5.00),  # the dated name the API may report back
}

litellm.register_model({
    name: {
        "litellm_provider": "anthropic",
        "mode": "chat",
        "input_cost_per_token": price_in / 1_000_000,
        "output_cost_per_token": price_out / 1_000_000,
    }
    for name, (price_in, price_out) in PRICES_PER_MILLION.items()
})


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    finish_reason: str | None
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cache_hit: bool


_stats_lock = threading.Lock()
_stats = {"calls": 0, "cache_hits": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}


def stats() -> dict[str, float]:
    """Running totals since the process started (or since reset_stats)."""
    with _stats_lock:
        return dict(_stats)


def reset_stats() -> None:
    with _stats_lock:
        for key in _stats:
            _stats[key] = 0 if key != "cost_usd" else 0.0


def record_usage(model: str, input_tokens: int, output_tokens: int,
                 cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> float:
    """Count a call that didn't go through complete() (the owner agent calls Anthropic directly),
    so stats() and the daily spend cap see it. Returns its cost in dollars.

    Prices come from PRICES_PER_MILLION; cache reads cost 10% and cache writes 125% of the input
    price (Anthropic's prompt-caching rates). An unknown model is recorded as $0 with a warning."""
    price_in, price_out = PRICES_PER_MILLION.get(model.split("/")[-1], (0.0, 0.0))
    if not price_in:
        log.warning("No price for %s: its spend is recorded as $0", model)
    cost = (input_tokens * price_in + output_tokens * price_out
            + cache_read_tokens * price_in * 0.1 + cache_write_tokens * price_in * 1.25) / 1_000_000
    with _stats_lock:
        _stats["calls"] += 1
        _stats["input_tokens"] += input_tokens
        _stats["output_tokens"] += output_tokens
        _stats["cost_usd"] += cost
    return cost


def _model_name(model: str | None) -> str:
    name = model or os.getenv("SHELBY_MODEL", DEFAULT_MODEL)
    return name if "/" in name else f"anthropic/{name}"


def _ensure_cache() -> None:
    """Create the in-memory cache once. default_off means a call only reads or writes it when it asks."""
    if litellm.cache is not None or os.getenv("SHELBY_LLM_CACHE", "on").lower() == "off":
        return
    ttl = int(os.getenv("SHELBY_LLM_CACHE_TTL", "3600"))
    litellm.cache = Cache(type="local", mode=CacheMode.default_off, default_in_memory_ttl=ttl)


def clear_cache() -> None:
    """Throw away every cached answer (e.g. after re-indexing documents)."""
    litellm.cache = None
    _ensure_cache()


def _cost(response: Any, model: str, cache_hit: bool) -> float:
    if cache_hit:
        return 0.0  # a cached answer costs nothing
    try:
        # Pass the full "provider/model" name: the bare name on the response can miss the price table.
        return float(litellm.completion_cost(completion_response=response, model=model))
    except Exception as exc:  # unknown model, odd response: never let bookkeeping break a call
        log.warning("Could not price a call to %s (cost recorded as 0): %s", model, exc)
        return 0.0


def complete(
    messages: list[dict],
    *,
    system: str | None = None,
    model: str | None = None,
    max_tokens: int = 16000,
    cache: bool = False,
    **extra: Any,
) -> LLMResult:
    """Send one chat request. Set cache=True only when the prompt alone decides who sees the answer."""
    _ensure_cache()
    full_messages = ([{"role": "system", "content": system}] if system else []) + list(messages)

    kwargs: dict[str, Any] = dict(model=_model_name(model), messages=full_messages, max_tokens=max_tokens)
    if cache and litellm.cache is not None:
        kwargs["cache"] = {"use-cache": True}
    response = litellm.completion(**kwargs, **extra)

    choice = response.choices[0]
    usage = getattr(response, "usage", None)
    cache_hit = bool(getattr(response, "_hidden_params", {}).get("cache_hit"))
    result = LLMResult(
        text=choice.message.content or "",
        model=getattr(response, "model", kwargs["model"]),
        finish_reason=choice.finish_reason,
        input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
        output_tokens=getattr(usage, "completion_tokens", 0) or 0,
        cost_usd=_cost(response, kwargs["model"], cache_hit),
        cache_hit=cache_hit,
    )

    with _stats_lock:
        _stats["calls"] += 1
        _stats["cache_hits"] += int(cache_hit)
        _stats["input_tokens"] += 0 if cache_hit else result.input_tokens
        _stats["output_tokens"] += 0 if cache_hit else result.output_tokens
        _stats["cost_usd"] += result.cost_usd
    log.info(
        "llm call model=%s in=%d out=%d cost=$%.5f cache_hit=%s",
        result.model, result.input_tokens, result.output_tokens, result.cost_usd, cache_hit,
    )
    return result
