"""Scheduled jobs: run a saved skill on a cron schedule, plus a heartbeat.

Jobs are saved to scheduled_tasks.json in the data directory and restored on every start.
Each run's result is kept with the job (list_tasks shows it) and, when TELEGRAM_BOT_TOKEN
and TELEGRAM_OWNER_ID are set, sent to the owner on Telegram.

Only the web server starts a scheduler (one per process). On Cloud Run that needs CPU
allocated between requests, or jobs only run while a request happens to be in flight
(see cpu_always_on in terraform/variables.tf).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from .paths import tasks_file

log = logging.getLogger(__name__)

_HEARTBEAT_MINUTES = 360
MAX_TASKS = 20
_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_active: TaskScheduler | None = None


def active() -> TaskScheduler | None:
    """The scheduler running in this process, if any."""
    return _active


def notify_owner(text: str) -> None:
    """Best effort: message the owner on Telegram. Does nothing if the bot isn't set up."""
    token, owner = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_OWNER_ID", "").strip()
    if not token or not owner.isdigit():
        return
    try:
        import httpx
        httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                   json={"chat_id": int(owner), "text": text[:4000]}, timeout=10)
    except Exception:
        log.exception("Could not send the Telegram notification")


class TaskScheduler:
    def __init__(self, skill_registry=None, path: Path | None = None) -> None:
        self._sched = BackgroundScheduler(daemon=True, timezone=timezone.utc)
        self._registry = skill_registry
        self._path = path or tasks_file()
        self._tasks: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        global _active
        self._sched.add_job(lambda: log.info("Shelby heartbeat — alive, %d job(s)", len(self._tasks)),
                            trigger="interval", minutes=_HEARTBEAT_MINUTES, id="heartbeat")
        self._sched.start()
        self._restore()
        _active = self
        log.info("Scheduler started — heartbeat every %d min, %d job(s)", _HEARTBEAT_MINUTES, len(self._tasks))

    def shutdown(self) -> None:
        global _active
        if _active is self:
            _active = None
        if self._sched.running:  # stopping twice is harmless
            self._sched.shutdown(wait=False)
            log.info("Scheduler stopped")

    # ── Jobs ──────────────────────────────────────────────────────────────────

    def schedule(self, name: str, cron: str, skill_name: str, kwargs: dict | None = None) -> str:
        """Run `skill_name` with `kwargs` on `cron` (5 fields, UTC). Replaces a job of the same name."""
        if not _NAME.match(name or ""):
            return "The job name must be 1-64 letters, digits, '_' or '-'."
        if self._registry is None or not self._registry.exists(skill_name):
            return f"There is no skill named '{skill_name}'. Save it with learn_skill first."
        try:
            trigger = CronTrigger.from_crontab(cron, timezone=timezone.utc)
        except ValueError as exc:
            return f"'{cron}' is not a valid cron expression: {exc}"
        with self._lock:
            if name not in self._tasks and len(self._tasks) >= MAX_TASKS:
                return f"There are already {MAX_TASKS} jobs. Cancel one first."
            self._tasks[name] = {"cron": cron, "skill": skill_name, "kwargs": kwargs or {}}
            self._add(name, trigger)
            self._save()
        return f"Job '{name}' scheduled: skill '{skill_name}' at '{cron}' (UTC). Next run: {self._next_run(name)}."

    def cancel(self, name: str) -> str:
        with self._lock:
            if self._tasks.pop(name, None) is None:
                return f"There is no job named '{name}'."
            self._sched.remove_job(name)
            self._save()
        return f"Job '{name}' cancelled."

    def list_tasks(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{"name": n, **info, "next_run": self._next_run(n)} for n, info in self._tasks.items()]

    def run_now(self, name: str) -> None:
        """Run one job immediately (what the schedule calls)."""
        with self._lock:
            info = dict(self._tasks.get(name) or {})
        if not info:
            return
        log.info("Running job '%s' -> skill '%s'", name, info["skill"])
        try:
            result = self._registry.run(info["skill"], info["kwargs"])
        except Exception as exc:  # the registry catches skill errors; this is a last resort
            result = f"failed: {exc!r}"
        with self._lock:
            if name in self._tasks:
                self._tasks[name]["last_run"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                self._tasks[name]["last_result"] = str(result)[:500]
                self._save()
        notify_owner(f"Scheduled job '{name}' ran:\n\n{result}")

    # ── Internals ─────────────────────────────────────────────────────────────

    def _add(self, name: str, trigger: CronTrigger) -> None:
        # Run a late job within 5 minutes rather than skipping it, and run a backlog only once.
        self._sched.add_job(self.run_now, trigger=trigger, args=[name], id=name, replace_existing=True,
                            misfire_grace_time=300, coalesce=True)

    def _next_run(self, name: str) -> str:
        job = self._sched.get_job(name)
        return job.next_run_time.isoformat(timespec="minutes") if job and job.next_run_time else "not scheduled"

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._tasks, indent=2))
        tmp.replace(self._path)  # never leave a half-written file behind

    def _restore(self) -> None:
        if not self._path.exists():
            return
        try:
            saved: dict = json.loads(self._path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            log.error("Could not read scheduled jobs from %s: %s", self._path, exc)
            return
        with self._lock:
            for name, info in saved.items():
                try:
                    self._tasks[name] = info
                    self._add(name, CronTrigger.from_crontab(info["cron"], timezone=timezone.utc))
                except (KeyError, ValueError) as exc:
                    self._tasks.pop(name, None)
                    log.error("Skipping saved job %r: %s", name, exc)
        log.info("Restored %d scheduled job(s)", len(self._tasks))
