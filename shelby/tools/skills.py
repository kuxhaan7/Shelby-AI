"""Learned skills: Python the agent writes, saves, and re-runs."""

from __future__ import annotations

from .base import ToolContext, schema

SCHEMAS = [
    schema(
        "learn_skill",
        "Write and save a new Python skill that Shelby can run later. "
        "The code MUST define a `run(**kwargs) -> str` function. "
        "Skills persist across sessions. Use this to teach Shelby reusable capabilities.",
        {
            "name": {"type": "string", "description": "Short snake_case name for the skill, e.g. 'get_weather'."},
            "description": {"type": "string", "description": "One sentence describing what the skill does."},
            "code": {
                "type": "string",
                "description": (
                    "Complete Python code defining `run(**kwargs) -> str`. "
                    "May import stdlib or requests. Must return a string."
                ),
            },
        },
        required=("name", "description", "code"),
    ),
    schema(
        "run_skill",
        "Execute a previously learned skill by name and return its output.",
        {
            "name": {"type": "string", "description": "Skill name (as saved with learn_skill)."},
            "args": {
                "type": "object",
                "description": "Arguments to pass to the skill's run() function.",
                "default": {},
            },
        },
        required=("name",),
    ),
    schema("list_skills", "List all skills Shelby has learned, with their names and descriptions."),
]

_NO_REGISTRY = "Skill registry not initialised."


def learn_skill(args: dict, ctx: ToolContext) -> str:
    if ctx.skill_registry is None:
        return _NO_REGISTRY
    path = ctx.skill_registry.save(args["name"], args["description"], args["code"])
    return f"Skill '{args['name']}' saved to {path}. Run it with run_skill."


def run_skill(args: dict, ctx: ToolContext) -> str:
    if ctx.skill_registry is None:
        return _NO_REGISTRY
    return ctx.skill_registry.run(args["name"], args.get("args") or {})


def list_skills(_: dict, ctx: ToolContext) -> str:
    if ctx.skill_registry is None:
        return _NO_REGISTRY
    skills = ctx.skill_registry.list()
    if not skills:
        return "No skills learned yet. Use learn_skill to teach Shelby new capabilities."
    return "\n".join(f"• {s['name']}: {s['description']}" for s in skills)


HANDLERS = {"learn_skill": learn_skill, "run_skill": run_skill, "list_skills": list_skills}
