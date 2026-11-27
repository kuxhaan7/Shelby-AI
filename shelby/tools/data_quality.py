"""The data-quality loop as tools: inspect a CSV, repair and score it, and watch a recurring
file for schema drift. The work itself lives in shelby/dataquality/; these only check the
path, call it, and turn the result into text for the model.

Files must be inside Shelby's data directory (uploads land in uploads/, results go to outbox/).
pandas and langgraph are imported on first use, so Shelby starts without them.
"""

from __future__ import annotations

from .base import ToolContext, data_file, schema

_PATH = {"type": "string", "description": "Path to the CSV (or .csv.gz), e.g. the one given when the file was uploaded."}
_NAME = {"type": "string", "description": "Name for this recurring dataset, e.g. 'weekly-customers'. Defaults to the file name."}

SCHEMAS = [
    schema(
        "inspect_dataset",
        "Inspect a CSV for data-quality defects without changing it: missing values, duplicate "
        "rows, numbers or dates stored as messy text, and inconsistent categories ('CA', 'ca', "
        "'California'). Use this first when the user shares a dataset.",
        {"path": _PATH},
        required=("path",),
    ),
    schema(
        "repair_dataset",
        "Repair a CSV and score it before and after (completeness, uniqueness, validity, "
        "consistency, 0-100). Runs a LangGraph pipeline: it cleans conservatively, and if the "
        "score is only high because missing values were filled in, it moves those rows to a "
        "separate quarantine file for human review and re-scores the rest, so the final score "
        "is earned. Writes the cleaned CSV (and any quarantine file) and attaches them for the "
        "user. Report every change from the changelog; never claim more than it says.",
        {"path": _PATH},
        required=("path",),
    ),
    schema(
        "data_quality_demo",
        "Run the built-in demo: a deliberately broken CRM export and ERP export that have to "
        "join on customer_id. Inspects, repairs and scores them, including broken joins and "
        "noisy join keys. Use only when the user asks for a demo or has no file; always say "
        "the data is synthetic.",
    ),
    schema(
        "check_schema_drift",
        "Compare a CSV's columns (and each column's rough type: numeric, date, text) with the "
        "saved baseline for that dataset name, and report columns added, removed or retyped. "
        "The first check for a name saves the baseline. Use on a file that arrives repeatedly.",
        {"path": _PATH, "name": _NAME},
        required=("path",),
    ),
    schema(
        "list_schema_baselines",
        "List the datasets being watched for schema drift and how many columns each has.",
    ),
    schema(
        "reset_schema_baseline",
        "Make a file's current columns the new baseline for a dataset name, after the user "
        "confirms a schema change was expected, so it stops being reported as drift.",
        {"path": _PATH, "name": _NAME},
        required=("path",),
    ),
]


def _scores_table(before: dict, after: dict) -> list[str]:
    lines = [f"{'dimension':<14}{'before':>8}{'after':>8}"]
    for dim, b in before["dimensions"].items():
        lines.append(f"{dim:<14}{b:>8.1f}{after['dimensions'][dim]:>8.1f}")
    lines.append(f"{'OVERALL':<14}{before['overall']:>8.1f}{after['overall']:>8.1f}")
    return lines


def inspect_dataset(args: dict, _ctx: ToolContext) -> str:
    from ..dataquality.generic import profile_path

    p = data_file(args.get("path"))
    if isinstance(p, str):
        return p
    try:
        prof = profile_path(p)
    except Exception as exc:
        return f"Could not read {p.name} as a CSV: {exc}"
    lines = [f"Inspected {p.name}: {prof['rows']:,} rows x {len(prof['columns'])} columns."]
    lines += [f"- {issue}" for issue in prof["issues"]] or ["- No obvious defects found."]
    return "\n".join(lines)


def repair_dataset(args: dict, ctx: ToolContext) -> str:
    from ..dataquality import graph

    p = data_file(args.get("path"))
    if isinstance(p, str):
        return p
    try:
        r = graph.run(p)
    except Exception as exc:
        return f"Could not repair {p.name}: {exc}"

    lines = [f"Repaired {p.name}: {r['rows']:,} rows in, {r['rows_out']:,} rows in the cleaned file."]
    lines += _scores_table(r["before"], r["after"])
    for h in r["history"]:
        lines.append(f"pass {h['attempt']} ({h['strategy']}): score {h['score']}, "
                     f"{h['imputed_share'] * 100:.1f}% of cells had to be filled in")
    if r["escalated"] and r["quarantined"]:
        lines.append(f"Escalated: the first score leaned on filled-in values, so {r['quarantined']} "
                     f"row(s) with gaps were quarantined for review and the rest re-scored.")
    elif r["escalated"]:
        lines.append("Escalated, but no rows with gaps were found to quarantine.")
    else:
        lines.append("No escalation needed: the score was earned, not filled in.")
    lines.append("Changelog:")
    lines += [f"- {c}" for c in r["changelog"]] or ["- No changes were needed."]

    files = [r["clean_file"]] + ([r["quarantine_file"]] if r["quarantine_file"] else [])
    lines.append("Files: " + ", ".join(files))
    if ctx.outbox is not None:
        ctx.outbox.extend(files)
        lines.append("Both are attached for the user." if len(files) > 1 else "It is attached for the user.")
    return "\n".join(lines)


def data_quality_demo(_args: dict, ctx: ToolContext) -> str:
    from ..dataquality.cleaner import clean_dataset
    from ..dataquality.evaluate import evaluate_quality
    from ..dataquality.generate_broken import generate
    from ..dataquality.profiler import profile_dataset
    from ..paths import outbox_dir

    gen = generate()
    report = profile_dataset(gen["customers"], gen["orders"])
    before = evaluate_quality(gen["customers"], gen["orders"])
    result = clean_dataset(gen["customers"], gen["orders"], out_dir=outbox_dir())
    after = evaluate_quality(result["customers_clean"], result["orders_clean"])

    lines = ["SYNTHETIC DEMO DATA (a built-in customers x orders pair, not a real file).",
             f"Input: {gen['customers_rows']} customers, {gen['orders_rows']} orders.", "Defects found:"]
    for table, info in report["tables"].items():
        lines += [f"- {table}: {issue}" for issue in info["issues"]]
    lines += [f"- {d}" for d in report["defects"]]
    lines += _scores_table(before, after)
    lines.append("Changelog:")
    lines += [f"- {c}" for c in result["changelog"]]
    if result["quarantine"] and ctx.outbox is not None:
        ctx.outbox.append(result["quarantine"])
        lines.append(f"{result['quarantined_rows']} orphaned orders quarantined (file attached).")
    return "\n".join(lines)


def check_schema_drift(args: dict, _ctx: ToolContext) -> str:
    from ..dataquality import drift

    p = data_file(args.get("path"))
    if isinstance(p, str):
        return p
    try:
        r = drift.check(args.get("name", ""), p)
    except Exception as exc:
        return f"Could not check schema drift: {exc}"
    if r["first_run"]:
        return (f"No baseline existed for '{r['name']}', so its current {len(r['columns'])} columns "
                f"are now the baseline: {', '.join(r['columns'])}.")
    if not r["drifted"]:
        return f"No schema drift for '{r['name']}': {len(r['columns'])} columns, unchanged."
    lines = [f"Schema drift for '{r['name']}':"]
    if r["added"]:
        lines.append(f"- added: {', '.join(r['added'])}")
    if r["removed"]:
        lines.append(f"- removed: {', '.join(r['removed'])}")
    lines += [f"- '{t['column']}' changed from {t['was']} to {t['now']}" for t in r["type_changed"]]
    return "\n".join(lines)


def list_schema_baselines(_args: dict, _ctx: ToolContext) -> str:
    from ..dataquality import drift

    baselines = drift.list_baselines()
    if not baselines:
        return "No datasets are watched yet. check_schema_drift on a file starts watching it."
    return "\n".join(f"- {b['name']}: {len(b['columns'])} columns" for b in baselines)


def reset_schema_baseline(args: dict, _ctx: ToolContext) -> str:
    from ..dataquality import drift

    p = data_file(args.get("path"))
    if isinstance(p, str):
        return p
    r = drift.update_baseline(args.get("name", ""), p)
    return f"The baseline for '{r['name']}' is now this file's {len(r['columns'])} columns."


HANDLERS = {
    "inspect_dataset": inspect_dataset,
    "repair_dataset": repair_dataset,
    "data_quality_demo": data_quality_demo,
    "check_schema_drift": check_schema_drift,
    "list_schema_baselines": list_schema_baselines,
    "reset_schema_baseline": reset_schema_baseline,
}
