"""The data-quality loop: inspect, repair with an honest score, schema drift, and the demo."""

import pytest

pytest.importorskip("pandas")

import pandas as pd  # noqa: E402

from shelby import paths  # noqa: E402
from shelby.tools import dispatch  # noqa: E402

MESSY = (
    "id,state,amount,signup_date\n"
    "1,CA,\"$1,200.00\",2024-01-05\n"
    "2,ca,$30.00,01/07/2024\n"
    "2,ca,$30.00,01/07/2024\n"      # an exact duplicate
    "3, TX ,$15.50,2024-02-01\n"
    "4,TX,$99.00,2024-02-03\n"
)


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    (tmp_path / "uploads").mkdir()
    return tmp_path


def upload(data_dir, text, name="sales.csv"):
    p = data_dir / "uploads" / name
    p.write_text(text)
    return str(p)


# ── inspect ──────────────────────────────────────────────────────────────────

def test_inspect_lists_the_real_defects_without_changing_the_file(data_dir):
    path = upload(data_dir, MESSY)
    out = dispatch("inspect_dataset", {"path": path})
    assert "5 rows x 4 columns" in out
    assert "'amount' stores currency as text" in out
    assert "1 exact duplicate rows" in out
    assert "'state' has inconsistent categorical variants" in out
    assert (data_dir / "uploads" / "sales.csv").read_text() == MESSY


def test_the_tools_only_open_files_inside_the_data_directory(data_dir, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere") / "secret.csv"
    outside.write_text("a\n1\n")
    for tool in ("inspect_dataset", "repair_dataset", "check_schema_drift", "reset_schema_baseline"):
        assert "outside the data directory" in dispatch(tool, {"path": str(outside)})
        assert "No file found" in dispatch(tool, {"path": "uploads/missing.csv"})
        assert "No path provided" in dispatch(tool, {})


def test_a_file_that_is_not_a_csv_gets_a_message_not_a_crash(data_dir):
    path = data_dir / "uploads" / "bad.csv"
    path.write_bytes(b"\x00\x01\x02")
    assert dispatch("inspect_dataset", {"path": str(path)})  # some message, no exception


# ── repair (the LangGraph pipeline) ──────────────────────────────────────────

@pytest.fixture
def graph():
    pytest.importorskip("langgraph")
    from shelby.dataquality import graph
    return graph


def test_repair_cleans_scores_and_attaches_the_cleaned_file(data_dir, graph):
    path = upload(data_dir, MESSY)
    outbox: list[str] = []
    out = dispatch("repair_dataset", {"path": path}, outbox=outbox)

    clean = pd.read_csv(data_dir / "outbox" / "sales_clean.csv")
    assert len(clean) == 4                                       # the duplicate is gone
    assert set(clean["state"]) == {"ca", "TX"}                    # trimmed, then one spelling each
    assert clean["amount"].tolist() == [1200.0, 30.0, 15.5, 99.0]
    assert "No escalation needed" in out and "OVERALL" in out
    assert outbox == [str(data_dir / "outbox" / "sales_clean.csv")]


def test_a_score_that_leans_on_filled_in_values_is_escalated_and_those_rows_quarantined(data_dir, graph):
    # 3 of 24 cells are empty (over the 10% limit), in a text column and a number column.
    # Filling them in would give a perfect but dishonest score, so those rows are quarantined.
    rows = ["id,city,amount"] + [f"{i},Austin,{i}0" for i in range(1, 9)]
    rows[2] = "2,,20"
    rows[4] = "4,Dallas,"
    rows[6] = "6,,"
    path = upload(data_dir, "\n".join(rows) + "\n", "gaps.csv")
    outbox: list[str] = []

    out = dispatch("repair_dataset", {"path": path}, outbox=outbox)

    quarantined = pd.read_csv(data_dir / "outbox" / "gaps_quarantined.csv")
    assert sorted(quarantined["id"]) == [2, 4, 6]                # both kinds of gap
    clean = pd.read_csv(data_dir / "outbox" / "gaps_clean.csv")
    assert sorted(clean["id"]) == [1, 3, 5, 7, 8]
    assert "UNKNOWN" not in clean.to_string()                    # nothing invented ships
    assert clean["amount"].tolist() == [10, 30, 50, 70, 80]      # and no median was filled in
    assert "3 row(s) with gaps were quarantined" in out
    assert len(outbox) == 2


def test_a_few_gaps_under_the_limit_are_filled_in_and_disclosed(data_dir, graph):
    rows = ["id,city,amount"] + [f"{i},Austin,{i}0" for i in range(1, 9)]
    rows[2] = "2,,20"                                            # 1 of 24 cells
    out = dispatch("repair_dataset", {"path": upload(data_dir, "\n".join(rows) + "\n", "few.csv")})
    assert "No escalation needed" in out and "4.2% of cells had to be filled in" in out
    assert "Imputed 1 missing values" in out


def test_the_report_counts_rows_in_and_out(data_dir, graph):
    r = graph.run(upload(data_dir, MESSY))
    assert (r["rows"], r["rows_out"]) == (5, 4)
    assert r["after"]["overall"] >= r["before"]["overall"]


# ── schema drift ─────────────────────────────────────────────────────────────

def test_schema_drift_saves_a_baseline_then_reports_changes(data_dir):
    first = upload(data_dir, "id,amount\n1,10\n2,20\n", "weekly.csv")
    assert "are now the baseline" in dispatch("check_schema_drift", {"path": first})
    assert "No schema drift" in dispatch("check_schema_drift", {"path": first})

    changed = upload(data_dir, "id,amount,region\n1,ten,N\n2,twenty,S\n", "weekly.csv")
    out = dispatch("check_schema_drift", {"path": changed})
    assert "added: region" in out and "'amount' changed from numeric to text" in out
    assert "weekly: 2 columns" in dispatch("list_schema_baselines", {})

    dispatch("reset_schema_baseline", {"path": changed})
    assert "No schema drift" in dispatch("check_schema_drift", {"path": changed})
    assert (data_dir / "schema_baselines.json").exists()


def test_no_baselines_yet(data_dir):
    assert "No datasets are watched yet" in dispatch("list_schema_baselines", {})


# ── the built-in demo ────────────────────────────────────────────────────────

def test_the_demo_is_labelled_synthetic_and_reaches_a_perfect_score(data_dir):
    outbox: list[str] = []
    out = dispatch("data_quality_demo", {}, outbox=outbox)
    assert out.startswith("SYNTHETIC DEMO DATA")
    overall = next(line for line in out.splitlines() if line.startswith("OVERALL")).split()
    assert float(overall[1]) < 90 and float(overall[2]) == 100.0
    assert "orphaned orders quarantined" in out
    assert outbox == [str(data_dir / "outbox" / "orders_quarantine.csv")]
