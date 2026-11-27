"""Scheduled jobs — need apscheduler, skipped where it isn't installed."""

import json

import pytest

pytest.importorskip("apscheduler")

from shelby import scheduler as scheduler_module  # noqa: E402
from shelby.scheduler import MAX_TASKS, TaskScheduler  # noqa: E402
from shelby.skills.registry import SkillRegistry  # noqa: E402
from shelby.tools import dispatch  # noqa: E402

GREET = "def run(**kwargs):\n    return 'hello ' + kwargs.get('who', 'world')\n"


@pytest.fixture
def registry(tmp_path):
    reg = SkillRegistry(str(tmp_path / "skills"))
    reg.save("greet", "Say hello", GREET)
    return reg


@pytest.fixture
def sched(tmp_path, registry, monkeypatch):
    sent = []
    monkeypatch.setattr(scheduler_module, "notify_owner", sent.append)
    s = TaskScheduler(skill_registry=registry, path=tmp_path / "tasks.json")
    s.start()
    s.sent = sent
    yield s
    s.shutdown()


def test_the_heartbeat_runs_and_this_scheduler_becomes_the_active_one(sched):
    assert [j.id for j in sched._sched.get_jobs()] == ["heartbeat"]
    assert scheduler_module.active() is sched


def test_shutdown_clears_the_active_scheduler(tmp_path, registry):
    s = TaskScheduler(skill_registry=registry, path=tmp_path / "t.json")
    s.start()
    s.shutdown()
    assert scheduler_module.active() is None


def test_schedule_list_and_cancel_through_the_tools(sched):
    out = dispatch("schedule_task", {"name": "morning", "cron": "0 8 * * *", "skill_name": "greet",
                                     "kwargs": {"who": "Kush"}})
    assert "Job 'morning' scheduled" in out and "08:00" in out
    listed = dispatch("list_tasks", {})
    assert "morning: skill 'greet' at '0 8 * * *' UTC" in listed
    assert "Job 'morning' cancelled" in dispatch("cancel_task", {"name": "morning"})
    assert "No scheduled jobs" in dispatch("list_tasks", {})
    assert "no job named" in dispatch("cancel_task", {"name": "morning"})


def test_bad_requests_are_refused_with_a_reason(sched):
    assert "no skill named 'nope'" in sched.schedule("job", "0 8 * * *", "nope")
    assert "not a valid cron" in sched.schedule("job", "every day", "greet")
    assert "1-64 letters" in sched.schedule("../evil", "0 8 * * *", "greet")
    assert "1-64 letters" in sched.schedule("heartbeat!", "0 8 * * *", "greet")


def test_the_number_of_jobs_is_capped(sched):
    for i in range(MAX_TASKS):
        assert "scheduled" in sched.schedule(f"j{i}", "0 8 * * *", "greet")
    assert f"already {MAX_TASKS} jobs" in sched.schedule("one_more", "0 8 * * *", "greet")
    assert "scheduled" in sched.schedule("j0", "0 9 * * *", "greet")  # replacing one is fine


def test_a_run_keeps_the_result_and_tells_the_owner(sched):
    sched.schedule("hi", "0 8 * * *", "greet", {"who": "Kush"})
    sched.run_now("hi")
    task = sched.list_tasks()[0]
    assert task["last_result"] == "hello Kush" and task["last_run"]
    assert sched.sent == ["Scheduled job 'hi' ran:\n\nhello Kush"]
    assert "last ran" in dispatch("list_tasks", {}) and "hello Kush" in dispatch("list_tasks", {})


def test_a_failing_skill_is_reported_not_raised(sched, registry):
    registry.save("boom", "Fails", "def run(**kwargs):\n    raise ValueError('nope')\n")
    sched.schedule("bad", "0 8 * * *", "boom")
    sched.run_now("bad")
    assert "ValueError" in sched.list_tasks()[0]["last_result"]


def test_jobs_survive_a_restart(tmp_path, registry, sched):
    sched.schedule("hi", "30 7 * * 1-5", "greet")
    sched.shutdown()
    saved = json.loads((tmp_path / "tasks.json").read_text())
    assert saved["hi"]["cron"] == "30 7 * * 1-5"

    again = TaskScheduler(skill_registry=registry, path=tmp_path / "tasks.json")
    again.start()
    try:
        assert [t["name"] for t in again.list_tasks()] == ["hi"]
        assert again._sched.get_job("hi") is not None
    finally:
        again.shutdown()


def test_a_corrupt_saved_job_is_skipped_not_fatal(tmp_path, registry):
    (tmp_path / "tasks.json").write_text(json.dumps({
        "good": {"cron": "0 8 * * *", "skill": "greet", "kwargs": {}},
        "bad": {"cron": "not cron", "skill": "greet", "kwargs": {}},
    }))
    s = TaskScheduler(skill_registry=registry, path=tmp_path / "tasks.json")
    s.start()
    try:
        assert [t["name"] for t in s.list_tasks()] == ["good"]
    finally:
        s.shutdown()


def test_the_tools_say_so_when_no_scheduler_is_running():
    assert scheduler_module.active() is None
    for tool, args in (("schedule_task", {"name": "a", "cron": "0 8 * * *", "skill_name": "greet"}),
                       ("list_tasks", {}), ("cancel_task", {"name": "a"})):
        assert "isn't running here" in dispatch(tool, args)


def test_notify_owner_does_nothing_without_telegram(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    calls = []
    monkeypatch.setattr("httpx.post", lambda *a, **k: calls.append(a))
    scheduler_module.notify_owner("hi")
    assert calls == []


def test_notify_owner_messages_the_owner_on_telegram(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "123")
    calls = []
    monkeypatch.setattr("httpx.post", lambda url, json, timeout: calls.append((url, json)))
    scheduler_module.notify_owner("hi")
    assert calls == [("https://api.telegram.org/bottok/sendMessage", {"chat_id": 123, "text": "hi"})]
