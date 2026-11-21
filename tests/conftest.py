"""Shared test setup: nothing remembered by one test may leak into the next."""

import pytest


@pytest.fixture(autouse=True)
def fresh_state():
    from shelby.guardrails import rate_limiter
    from shelby.observability import metrics
    from shelby.rag import retriever
    from shelby.tools import clear_external

    for thing in (retriever.clear_cache, rate_limiter.reset, metrics.reset, clear_external):
        thing()
    yield
