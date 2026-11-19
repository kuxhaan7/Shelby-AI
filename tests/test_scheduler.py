"""Heartbeat scheduler — needs apscheduler, skipped where it isn't installed."""

import pytest

pytest.importorskip("apscheduler")

from shelby.scheduler import HeartbeatScheduler  # noqa: E402


def test_heartbeat_registers_one_job_and_stops_cleanly():
    sched = HeartbeatScheduler()
    sched.start()
    try:
        jobs = sched._sched.get_jobs()
        assert [j.id for j in jobs] == ["heartbeat"]
        assert jobs[0].next_run_time is not None
    finally:
        sched.shutdown()
