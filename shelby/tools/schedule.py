"""Scheduled jobs as tools: run a saved skill on a cron schedule (see shelby/scheduler.py)."""

from __future__ import annotations

from .base import ToolContext, schema

SCHEMAS = [
    schema(
        "schedule_task",
        "Run a saved skill automatically on a cron schedule (5 fields, UTC), e.g. '0 8 * * *' "
        "for 08:00 UTC every day or '0 9 * * 1-5' for weekdays at 09:00 UTC. The skill must "
        "already exist (save it with learn_skill first). Each run's result is kept with the job "
        "and sent to the owner on Telegram. Using an existing name replaces that job.",
        {
            "name": {"type": "string", "description": "Short name for the job, e.g. 'morning_headlines'."},
            "cron": {"type": "string", "description": "5-field cron expression in UTC."},
            "skill_name": {"type": "string", "description": "The saved skill to run."},
            "kwargs": {"type": "object", "description": "Arguments for the skill's run() function.", "default": {}},
        },
        required=("name", "cron", "skill_name"),
    ),
    schema("list_tasks", "List the scheduled jobs: schedule, skill, next run, and the last run's result."),
    schema(
        "cancel_task",
        "Cancel a scheduled job by name.",
        {"name": {"type": "string", "description": "The job to cancel."}},
        required=("name",),
    ),
]


def _active():
    from .. import scheduler  # imported on use, so the tools load without apscheduler
    return scheduler.active()


_NOT_RUNNING = "Scheduling isn't running here. Jobs run in the web server, so schedule them from the website."


def schedule_task(args: dict, _ctx: ToolContext) -> str:
    sched = _active()
    if sched is None:
        return _NOT_RUNNING
    return sched.schedule(args.get("name", ""), args.get("cron", ""), args.get("skill_name", ""),
                          args.get("kwargs") or {})


def list_tasks(_args: dict, _ctx: ToolContext) -> str:
    sched = _active()
    if sched is None:
        return _NOT_RUNNING
    tasks = sched.list_tasks()
    if not tasks:
        return "No scheduled jobs. schedule_task creates one."
    lines = []
    for t in tasks:
        line = f"- {t['name']}: skill '{t['skill']}' at '{t['cron']}' UTC, next {t['next_run']}"
        if t.get("last_run"):
            line += f"; last ran {t['last_run']}: {t.get('last_result', '')[:200]}"
        lines.append(line)
    return "\n".join(lines)


def cancel_task(args: dict, _ctx: ToolContext) -> str:
    sched = _active()
    return sched.cancel(args.get("name", "")) if sched else _NOT_RUNNING


HANDLERS = {"schedule_task": schedule_task, "list_tasks": list_tasks, "cancel_task": cancel_task}
