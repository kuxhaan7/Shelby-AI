from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from shelby.KushEstates.ledger import Ledger, LedgerEntry
from shelby.KushEstates.settings import EstatesSettings, SettingsStore


def _entry(ts, agent="comms", deal_id=None, workspace="kushestates", cost=0.5, inp=100, out=50):
    return LedgerEntry(
        ts=ts, workspace=workspace, agent=agent, deal_id=deal_id, model="m",
        input_tokens=inp, output_tokens=out, cache_read_tokens=3, cache_write_tokens=4, cost_usd=cost,
    )


def test_settings_default_when_missing_and_round_trip(db):
    store = SettingsStore(db)
    assert store.get() == EstatesSettings()
    saved = store.put(EstatesSettings(flip_rate=0.65, default_assignment_fee=12000))
    assert saved.flip_rate == 0.65
    again = SettingsStore(db).get()
    assert again.flip_rate == 0.65 and again.default_assignment_fee == 12000
    store.put(EstatesSettings(flip_rate=0.6))
    assert store.get().flip_rate == 0.6 and store.get().default_assignment_fee is None
    assert SettingsStore(db, workspace="other").get() == EstatesSettings()


def test_invalid_stored_settings_fall_back_to_defaults(db):
    with db.begin() as conn:
        conn.execute(
            text("INSERT INTO estates_settings (workspace, data) VALUES ('kushestates', CAST(:d AS jsonb))"),
            {"d": '{"flip_rate": "not a number", "repair_ranges": 5}'},
        )
    assert SettingsStore(db).get() == EstatesSettings()


def test_ledger_record_and_read_back_one_entry(db):
    ledger = Ledger(db)
    ts = datetime(2026, 11, 28, 15, 30, tzinfo=timezone.utc)
    ledger.record(_entry(ts, deal_id="d" * 32, cost=0.0123))
    got = ledger.entries(date(2026, 11, 28))
    assert len(got) == 1
    e = got[0]
    assert e.ts == ts and e.workspace == "kushestates" and e.agent == "comms"
    assert e.deal_id == "d" * 32 and e.model == "m"
    assert (e.input_tokens, e.output_tokens, e.cache_read_tokens, e.cache_write_tokens) == (100, 50, 3, 4)
    assert isinstance(e.cost_usd, float) and e.cost_usd == 0.0123


def test_entries_are_scoped_to_the_day_and_workspace(db):
    ledger = Ledger(db)
    last = datetime(2026, 11, 27, 23, 59, 59, tzinfo=timezone.utc)
    first = datetime(2026, 11, 28, 0, 0, 0, tzinfo=timezone.utc)
    late = datetime(2026, 11, 28, 23, 59, 59, tzinfo=timezone.utc)
    next_day = datetime(2026, 11, 29, 0, 0, 0, tzinfo=timezone.utc)
    ledger.record(_entry(last, agent="a"))
    ledger.record(_entry(first, agent="b"))
    ledger.record(_entry(late, agent="c"))
    ledger.record(_entry(next_day, agent="d"))
    ledger.record(_entry(first, agent="x", workspace="other"))
    assert [e.agent for e in ledger.entries(date(2026, 11, 28))] == ["b", "c"]
    assert [e.agent for e in ledger.entries(date(2026, 11, 28), workspace="other")] == ["x"]
    # a non-UTC timestamp is placed by its UTC instant
    est = timezone(timedelta(hours=-5))
    ledger.record(_entry(datetime(2026, 11, 28, 20, 0, tzinfo=est), agent="e"))  # 2026-11-29 01:00 UTC
    assert "e" not in [e.agent for e in ledger.entries(date(2026, 11, 28))]
    assert "e" in [e.agent for e in ledger.entries(date(2026, 11, 29))]


def test_summary_groups_by_day_agent_and_deal(db):
    ledger = Ledger(db)
    now = datetime.now(timezone.utc)
    today = now.replace(hour=12, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    old = today - timedelta(days=40)
    ledger.record(_entry(today, agent="comms", deal_id="d1", cost=1.0, inp=10, out=1))
    ledger.record(_entry(today, agent="analyst", deal_id="d1", cost=2.0, inp=20, out=2))
    ledger.record(_entry(yesterday, agent="comms", deal_id="d2", cost=4.0, inp=40, out=4))
    ledger.record(_entry(today, agent="comms", deal_id=None, cost=8.0, inp=80, out=8))
    ledger.record(_entry(old, agent="comms", deal_id="d1", cost=100.0))
    ledger.record(_entry(today, agent="comms", deal_id="d1", cost=100.0, workspace="other"))
    s = ledger.summary(days=30)
    assert s["by_day"] == [
        {"date": yesterday.date().isoformat(), "cost_usd": 4.0, "input_tokens": 40, "output_tokens": 4},
        {"date": today.date().isoformat(), "cost_usd": 11.0, "input_tokens": 110, "output_tokens": 11},
    ]
    assert s["by_agent"]["comms"] == {"cost_usd": 13.0, "input_tokens": 130, "output_tokens": 13}
    assert s["by_agent"]["analyst"] == {"cost_usd": 2.0, "input_tokens": 20, "output_tokens": 2}
    assert s["by_deal"]["d1"] == {"cost_usd": 3.0, "input_tokens": 30, "output_tokens": 3}
    assert s["by_deal"]["d2"]["cost_usd"] == 4.0
    assert None not in s["by_deal"]
    assert s["today_usd"] == 11.0
    assert ledger.summary(days=30, workspace="other")["today_usd"] == 100.0
    assert Ledger(db).summary(days=30, workspace="empty") == {
        "by_day": [], "by_agent": {}, "by_deal": {}, "today_usd": 0.0,
    }


def test_two_threads_recording_at_once_lose_no_entries(db):
    ledger = Ledger(db)
    ts = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)

    def work(i):
        for j in range(10):
            ledger.record(_entry(ts, agent="t%d-%d" % (i, j)))

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(work, range(5)))
    got = ledger.entries(date(2026, 11, 28))
    assert len(got) == 50
    assert len({e.agent for e in got}) == 50


def test_out_of_range_stored_settings_fall_back_to_defaults(db):
    import json

    for bad in ({"flip_rate": 1.5}, {"flip_rate": -0.1}, {"repair_ranges": {"light": [60, 10], "medium": [1, 2], "heavy": [3, 4]}}):
        with db.begin() as conn:
            conn.execute(text("DELETE FROM estates_settings"))
            conn.execute(
                text("INSERT INTO estates_settings (workspace, data) VALUES ('kushestates', CAST(:d AS jsonb))"),
                {"d": json.dumps(bad)},
            )
        assert SettingsStore(db).get() == EstatesSettings()


def test_settings_model_rejects_non_finite_and_bad_bounds():
    import pytest
    from pydantic import ValidationError

    for bad in ({"flip_rate": float("nan")}, {"rental_rate": 0}, {"stress_pct": 2}, {"repair_buffer": -1},
                {"default_assignment_fee": -5}, {"default_assignment_fee": float("inf")},
                {"agent_models": {"": "m"}}, {"agent_models": {"a": ""}}, {"agent_models": {"a": "x" * 101}}):
        with pytest.raises(ValidationError):
            EstatesSettings(**bad)


def test_falling_back_from_invalid_stored_settings_logs_a_warning(db, caplog):
    import logging

    with db.begin() as conn:
        conn.execute(
            text("INSERT INTO estates_settings (workspace, data) VALUES ('kushestates', CAST(:d AS jsonb))"),
            {"d": '{"flip_rate": 7}'},
        )
    with caplog.at_level(logging.WARNING, logger="shelby.KushEstates.settings"):
        assert SettingsStore(db).get() == EstatesSettings()
    assert "kushestates" in caplog.text and "defaults" in caplog.text
