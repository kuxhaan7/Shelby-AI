"""Background scheduler — a periodic heartbeat that proves the process is alive."""

from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler

log = logging.getLogger(__name__)

_HEARTBEAT_MINUTES = 360


class HeartbeatScheduler:
    """Logs a heartbeat line every few hours."""

    def __init__(self) -> None:
        self._sched = BackgroundScheduler(daemon=True)

    def start(self) -> None:
        self._sched.add_job(
            lambda: log.info("Shelby heartbeat — alive"),
            trigger="interval",
            minutes=_HEARTBEAT_MINUTES,
            id="heartbeat",
        )
        self._sched.start()
        log.info("Scheduler started — heartbeat every %d min", _HEARTBEAT_MINUTES)

    def shutdown(self) -> None:
        self._sched.shutdown(wait=False)
        log.info("Scheduler stopped")
