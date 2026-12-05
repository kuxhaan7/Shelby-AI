"""The LLM gateway: caching is opt-in and exact-match, and usage is tracked.

Uses LiteLLM's built-in mock_response, so there is no network and no API credit involved.
"""

import pytest

from shelby import llm


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv("SHELBY_LLM_CACHE", raising=False)
    llm.clear_cache()
    llm.reset_stats()


def ask(text, **kw):
    return llm.complete([{"role": "user", "content": text}], mock_response="the answer", **kw)


def test_result_has_text_and_usage():
    result = ask("hello")
    assert result.text == "the answer"
    assert result.input_tokens > 0 and result.output_tokens > 0
    assert result.cost_usd > 0
    assert result.cache_hit is False


def test_cost_matches_the_price_table():
    # LiteLLM's mock reports 10 input and 20 output tokens. Sonnet 5.5 is $2 / $10 per million.
    result = ask("hello", model="claude-sonnet-5-5")
    assert result.input_tokens == 10 and result.output_tokens == 20
    assert result.cost_usd == pytest.approx(10 * 2 / 1_000_000 + 20 * 10 / 1_000_000)


@pytest.mark.parametrize("model", sorted(llm.PRICES_PER_MILLION))
def test_every_model_in_the_price_table_is_priced(model):
    assert ask("hello", model=model).cost_usd > 0


def test_nothing_is_cached_unless_the_call_asks():
    ask("same question")
    assert ask("same question").cache_hit is False


def test_repeat_with_cache_on_is_a_hit_and_costs_nothing():
    first = ask("same question", cache=True)
    second = ask("same question", cache=True)
    assert first.cache_hit is False
    assert second.cache_hit is True and second.cost_usd == 0.0


def test_a_different_prompt_is_not_a_hit():
    ask("question one", cache=True)
    assert ask("question two", cache=True).cache_hit is False


def test_a_different_system_prompt_is_not_a_hit():
    ask("same question", system="You are A.", cache=True)
    assert ask("same question", system="You are B.", cache=True).cache_hit is False


def test_a_call_that_did_not_ask_never_reads_the_cache():
    ask("same question", cache=True)
    assert ask("same question").cache_hit is False


def test_cache_can_be_switched_off_entirely(monkeypatch):
    monkeypatch.setenv("SHELBY_LLM_CACHE", "off")
    import litellm
    litellm.cache = None
    ask("same question", cache=True)
    assert ask("same question", cache=True).cache_hit is False


def test_clear_cache_forgets_everything():
    ask("same question", cache=True)
    llm.clear_cache()
    assert ask("same question", cache=True).cache_hit is False


def test_stats_count_calls_hits_and_cost():
    ask("q", cache=True)
    ask("q", cache=True)  # hit
    totals = llm.stats()
    assert totals["calls"] == 2 and totals["cache_hits"] == 1
    assert totals["cost_usd"] > 0 and totals["input_tokens"] > 0


def test_model_name_gets_a_provider_prefix(monkeypatch):
    monkeypatch.setenv("SHELBY_MODEL", "claude-sonnet-5-5")
    assert llm._model_name(None) == "anthropic/claude-sonnet-5-5"
    assert llm._model_name("openai/gpt-x") == "openai/gpt-x"


def test_calls_made_outside_complete_are_counted_and_priced():
    llm.reset_stats()
    cost = llm.record_usage("claude-sonnet-5-5", 1_000_000, 100_000, cache_read_tokens=1_000_000)
    # $2 input + $1 output + cache reads at 10% of the input price ($0.20)
    assert round(cost, 4) == 3.2
    assert llm.stats()["cost_usd"] == cost and llm.stats()["input_tokens"] == 1_000_000


def test_an_unpriced_model_is_recorded_as_zero_not_an_error():
    assert llm.record_usage("anthropic/some-unknown-model", 10, 10) == 0.0


def test_the_agent_fallback_chain_is_sonnet_then_haiku_and_every_model_is_priced(monkeypatch):
    # The owner agent prices its calls from PRICES_PER_MILLION; an unpriced fallback records $0
    # and the daily spend cap would never see it.
    import importlib

    import shelby.agent as agent

    monkeypatch.delenv("SHELBY_MODEL", raising=False)
    chain = importlib.reload(agent).MODEL_CHAIN
    assert chain == ["claude-sonnet-5-5", "claude-sonnet-4-6", "claude-haiku-5-5", "claude-haiku-4-5"]
    for model in chain:
        assert llm.PRICES_PER_MILLION.get(model, (0, 0))[0] > 0, model
