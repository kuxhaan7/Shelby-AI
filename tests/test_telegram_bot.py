"""Telegram bot tests — owner gating and the conversation flow, with no network."""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("telegram")

from telegram import Chat, Message, Update, User  # noqa: E402

from shelby import telegram_bot as bot  # noqa: E402


def update_from(user_id: int, text: str = "hi") -> Update:
    msg = Message(
        message_id=1, date=datetime.now(timezone.utc), chat=Chat(id=user_id, type="private"),
        from_user=User(id=user_id, first_name="x", is_bot=False), text=text,
    )
    return Update(update_id=1, message=msg)


def test_only_the_owner_passes_the_filter(monkeypatch):
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "42")
    gate = bot.owner_filter()
    assert gate.check_update(update_from(42))
    assert not gate.check_update(update_from(7))


@pytest.mark.parametrize("value", ["", "abc", " "])
def test_bot_fails_closed_without_a_valid_owner_id(monkeypatch, value):
    monkeypatch.setenv("TELEGRAM_OWNER_ID", value)
    gate = bot.owner_filter()
    assert not gate.check_update(update_from(42))
    assert not gate.check_update(update_from(0))


class Sent:
    """Stands in for update.message, recording replies."""

    def __init__(self):
        self.texts, self.docs = [], []
        self.chat = SimpleNamespace(send_action=self._noop)

    async def _noop(self, *_):
        pass

    async def reply_text(self, text):
        self.texts.append(text)

    async def reply_document(self, fh, filename):
        self.docs.append(filename)


def run_converse(agent, content="hi"):
    msg = Sent()
    bot.agent = agent
    asyncio.run(bot.converse(SimpleNamespace(message=msg), content))
    return msg


@pytest.fixture(autouse=True)
def fresh_history():
    bot.history.clear()
    yield
    bot.history.clear()


def test_reply_is_sent_and_remembered():
    agent = SimpleNamespace(chat_with_usage=lambda msgs, collect_files: ("hello", None))
    sent = run_converse(agent)
    assert sent.texts == ["hello"]
    assert [m["role"] for m in bot.history] == ["user", "assistant"]


def test_long_replies_are_split_to_telegram_limits():
    agent = SimpleNamespace(chat_with_usage=lambda msgs, collect_files: ("x" * 5000, None))
    assert [len(t) for t in run_converse(agent).texts] == [4096, 904]


def test_a_failed_turn_is_dropped_from_history():
    def boom(msgs, collect_files):
        raise RuntimeError("down")

    sent = run_converse(SimpleNamespace(chat_with_usage=boom))
    assert "RuntimeError" in sent.texts[0] and bot.history == []


def test_queued_files_are_delivered(tmp_path):
    f = tmp_path / "report.txt"
    f.write_text("data")

    def chat(msgs, collect_files):
        collect_files.append(str(f))
        return "done", None

    sent = run_converse(SimpleNamespace(chat_with_usage=chat))
    assert sent.docs == ["report.txt"]


def test_history_window_always_starts_on_a_user_turn():
    bot.history.extend({"role": "assistant" if i % 2 else "user", "content": "x"} for i in range(60))
    agent = SimpleNamespace(chat_with_usage=lambda msgs, collect_files: ("ok", None))
    run_converse(agent)
    assert len(bot.history) <= bot.MAX_HISTORY + 1 and bot.history[0]["role"] == "user"
