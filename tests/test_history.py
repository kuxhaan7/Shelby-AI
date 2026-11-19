"""Input-budget trimming — a fake client stands in for the token counter."""

from types import SimpleNamespace

import shelby.history as history
from shelby.history import fit_to_budget


class FakeClient:
    """Counts one 'token' per character of message content."""

    def __init__(self):
        self.count_calls = 0
        self.messages = SimpleNamespace(count_tokens=self._count)

    def _count(self, model, messages, **_):
        self.count_calls += 1
        return SimpleNamespace(input_tokens=sum(len(str(m["content"])) for m in messages))


def _msgs(*contents):
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": c} for i, c in enumerate(contents)]


def test_small_conversation_is_untouched_and_costs_no_api_call():
    client = FakeClient()
    messages = _msgs("hi", "hello", "how are you")
    assert fit_to_budget(client, "m", None, None, messages) == messages
    assert client.count_calls == 0


def test_drops_oldest_messages_until_under_the_cap(monkeypatch):
    monkeypatch.setattr(history, "_INPUT_TOKEN_CAP", 120)
    messages = _msgs("a" * 200, "b" * 100, "c" * 50, "d" * 30)  # 380 > cap * 3, so tokens get counted
    out = fit_to_budget(FakeClient(), "m", None, None, messages)
    assert out == messages[2:]  # dropping "a" leaves 180, dropping "b" too leaves 80 <= 120


def test_never_drops_the_last_message(monkeypatch):
    monkeypatch.setattr(history, "_INPUT_TOKEN_CAP", 10)
    messages = _msgs("a" * 400, "b" * 400, "c" * 400)
    assert fit_to_budget(FakeClient(), "m", None, None, messages) == messages[-1:]


def test_orphan_tool_result_is_dropped_with_its_tool_use(monkeypatch):
    monkeypatch.setattr(history, "_INPUT_TOKEN_CAP", 100)
    tool_use = {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "x", "input": {}}]}
    tool_result = {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "r" * 5}]}
    messages = [
        {"role": "user", "content": "q" * 300},
        tool_use,
        tool_result,
        {"role": "assistant", "content": "final answer"},
    ]
    out = fit_to_budget(FakeClient(), "m", None, None, messages)
    assert tool_result not in out  # would have been an orphan at the head
    assert out[0]["role"] != "user" or not isinstance(out[0]["content"], list)


def test_token_count_failure_trims_instead_of_sending(monkeypatch):
    monkeypatch.setattr(history, "_INPUT_TOKEN_CAP", 100)

    class Broken:
        messages = SimpleNamespace(count_tokens=lambda **_: (_ for _ in ()).throw(RuntimeError("down")))

    messages = _msgs("a" * 400, "b" * 400)
    assert fit_to_budget(Broken(), "m", None, None, messages) == messages[-1:]
