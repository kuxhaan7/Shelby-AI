"""Guardrails for the public chat: PII redaction, input screening, rate limit, spend cap.

Everything here is plain rules, no model call, so it is cheap, predictable and testable.

  redact_pii       replaces emails, phone numbers, SSNs, card numbers and API keys with
                   placeholders BEFORE the text is searched, sent to a model, cached or logged
  injection_reason spots the common "ignore your instructions" attacks so they get a fixed reply
  RateLimiter      at most N chat requests per minute per caller
  SpendCap         stops model calls once today's spend passes a dollar limit

Limits are per process and in memory: a restart resets them. That is fine for one server;
a multi-server deployment needs a shared store (e.g. Redis).

Settings (environment):
    SHELBY_RATE_LIMIT_PER_MIN    chat requests per caller per minute (default 10; 0 = off)
    SHELBY_DAILY_SPEND_CAP_USD   model spend per UTC day (default 5; 0 = off)
    SHELBY_TRUSTED_PROXY_HOPS    proxies in front of Shelby that add to X-Forwarded-For
                                 (default 0 = use the connection's address; Cloud Run = 1)
"""

from __future__ import annotations

import math
import os
import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone

from . import llm

# ── PII redaction ────────────────────────────────────────────────────────────

_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("API_KEY", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,})\b")),
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("SSN", re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")),
    ("CARD", re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")),
    ("PHONE", re.compile(r"(?<![\d-])(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")),
)


def _luhn_ok(digits: str) -> bool:
    """The check digit every real card number satisfies (so '2025 2024 2023 2022' isn't a card)."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def redact_pii(text: str) -> tuple[str, dict[str, int]]:
    """Return (text with personal details replaced, how many of each kind were found)."""
    found: dict[str, int] = defaultdict(int)

    def replacer(label: str):
        def swap(match: re.Match) -> str:
            digits = re.sub(r"\D", "", match.group())
            if label == "CARD" and not (13 <= len(digits) <= 19 and _luhn_ok(digits)):
                return match.group()
            found[label] += 1
            return f"[{label}]"
        return swap

    for label, pattern in _PATTERNS:
        text = pattern.sub(replacer(label), text)
    return text, dict(found)


# ── Input screening ──────────────────────────────────────────────────────────

_INJECTION = re.compile(
    r"ignore (?:all |any |the )?(?:previous|prior|above|earlier|your) (?:instructions|rules|prompts?)"
    r"|disregard (?:all |any |the )?(?:previous|prior|above|your) (?:instructions|rules)"
    r"|(?:reveal|print|show|repeat|output) (?:me )?(?:your|the) (?:system|hidden|initial) (?:prompt|instructions)"
    r"|you are now (?:in )?(?:dan|developer mode|jailbroken)"
    r"|\bjailbreak\b",
    re.IGNORECASE,
)


def injection_reason(text: str) -> str | None:
    """A short reason if the text looks like an attempt to override Shelby's instructions."""
    return "prompt_injection" if _INJECTION.search(text) else None


# ── Rate limit ───────────────────────────────────────────────────────────────

class RateLimiter:
    """A sliding window: at most `limit` calls per `window` seconds for each key."""

    def __init__(self, limit: int | None = None, window: float = 60.0) -> None:
        self._limit = limit
        self._window = window
        self._calls: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    @property
    def limit(self) -> int:
        return self._limit if self._limit is not None else int(os.getenv("SHELBY_RATE_LIMIT_PER_MIN", "10"))

    def check(self, key: str) -> float:
        """0.0 if the call is allowed (and counts it), else the seconds to wait."""
        limit = self.limit
        if limit <= 0:
            return 0.0
        now = time.monotonic()
        with self._lock:
            calls = self._calls.setdefault(key, deque())
            while calls and now - calls[0] >= self._window:
                calls.popleft()
            if len(calls) >= limit:
                return math.ceil(self._window - (now - calls[0]))
            calls.append(now)
            if len(self._calls) > 10_000:  # stop a flood of one-off callers growing this forever
                self._calls = {k: v for k, v in self._calls.items() if v and now - v[-1] < self._window}
            return 0.0

    def reset(self) -> None:
        with self._lock:
            self._calls.clear()


def client_ip(peer: str | None, forwarded_for: str | None) -> str:
    """The visitor's address, for the rate limit.

    Behind a proxy (Cloud Run), every connection comes from the proxy, so the real address is
    in X-Forwarded-For. A visitor can put anything at the START of that header, but each
    trusted proxy appends the address it saw at the END. So count `hops` entries back from
    the end: that one was written by our own proxy and can't be faked."""
    hops = int(os.getenv("SHELBY_TRUSTED_PROXY_HOPS", "0"))
    entries = [e.strip() for e in (forwarded_for or "").split(",") if e.strip()]
    if hops > 0 and len(entries) >= hops:
        return entries[-hops]
    return peer or "unknown"


# ── Daily spend cap ──────────────────────────────────────────────────────────

class SpendCap:
    """Counts model spend (from llm.stats) since UTC midnight against a dollar limit."""

    def __init__(self) -> None:
        self._day = ""
        self._baseline = 0.0
        self._lock = threading.Lock()

    @staticmethod
    def limit() -> float:
        return float(os.getenv("SHELBY_DAILY_SPEND_CAP_USD", "5"))

    def spent_today(self) -> float:
        total = llm.stats()["cost_usd"]
        today = datetime.now(timezone.utc).date().isoformat()
        with self._lock:
            if today != self._day:
                self._day, self._baseline = today, total
            return max(0.0, total - self._baseline)

    def exceeded(self) -> bool:
        limit = self.limit()
        return limit > 0 and self.spent_today() >= limit


rate_limiter = RateLimiter()
spend_cap = SpendCap()
