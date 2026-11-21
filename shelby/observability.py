"""See what Shelby is doing: a request ID on every log line, and running counters.

  request_id_var   set once per request by the web middleware; the log filter stamps it on
                   every log line, including ones written deep inside a model call
  configure_logging()   plain text by default, one JSON object per line if SHELBY_LOG_FORMAT=json
  metrics          in-memory counters and latency percentiles, shown at GET /admin/metrics

Counters live in memory and reset on restart. For history across restarts, ship the JSON logs
to a log service (the request ID ties one request's lines together).
"""

from __future__ import annotations

import json
import logging
import os
import statistics
import threading
from collections import Counter, deque
from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def configure_logging() -> None:
    """Put the request ID on every log line. Safe to call more than once."""
    root = logging.getLogger()
    if not root.handlers:
        root.addHandler(logging.StreamHandler())
    root.setLevel(os.getenv("SHELBY_LOG_LEVEL", "INFO").upper())
    use_json = os.getenv("SHELBY_LOG_FORMAT", "text").lower() == "json"
    for handler in root.handlers:
        if not any(isinstance(f, RequestIdFilter) for f in handler.filters):
            handler.addFilter(RequestIdFilter())
        handler.setFormatter(
            JsonFormatter() if use_json
            else logging.Formatter("%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s")
        )


class Metrics:
    """Request counts by route and status, event counters, and recent latencies."""

    def __init__(self, keep_latencies: int = 1000) -> None:
        self._lock = threading.Lock()
        self._requests: Counter[str] = Counter()
        self._events: Counter[str] = Counter()
        self._latencies: dict[str, deque[float]] = {}
        self._keep = keep_latencies

    def record_request(self, method: str, route: str, status: int, seconds: float) -> None:
        with self._lock:
            self._requests[f"{method} {route} {status}"] += 1
            self._latencies.setdefault(f"{method} {route}", deque(maxlen=self._keep)).append(seconds)

    def incr(self, event: str, amount: int = 1) -> None:
        """Count something that happened: chat.answer, chat.abstained, guard.rate_limited, ..."""
        with self._lock:
            self._events[event] += amount

    def snapshot(self) -> dict:
        with self._lock:
            latency = {}
            for route, values in self._latencies.items():
                ordered = sorted(values)
                latency[route] = {
                    "count": len(ordered),
                    "p50_seconds": round(statistics.median(ordered), 3),
                    "p95_seconds": round(ordered[int(0.95 * (len(ordered) - 1))], 3),
                }
            return {"requests": dict(self._requests), "events": dict(self._events), "latency": latency}

    def reset(self) -> None:
        with self._lock:
            self._requests.clear()
            self._events.clear()
            self._latencies.clear()


metrics = Metrics()
