# KushEstates Phases 0 and 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the logged-in owner a KushEstates dashboard with a deal board, tasks, an approval queue and an Acquisitions agent that drafts call scripts, call summaries, deal analysis and offers, with nothing leaving the system unapproved.

**Architecture:** A new `shelby/KushEstates/` package holds PostgreSQL-backed repositories (deals, tasks, approvals, settings, agents, usage ledger) with versioned compare-and-swap updates, pure deal math, house-rule checks, a usage ledger, role-scoped agent definitions and an orchestrator state machine. `shelby/api/KushEstates_routes.py` exposes it under one owner-only permission. A React/TypeScript app in `web/` is built in a Node Docker stage and served at `/` to the owner only; visitors keep the current public chat.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, PostgreSQL 16 (Docker locally, Cloud SQL in production), SQLAlchemy 2 + psycopg 3, Alembic, pytest; React, TypeScript, Vite, Tailwind, React Router, TanStack Query, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-27-kushestates-design.md` (phases 0 and 1 of section 6, storage in 5.9, integrations in 5.12). Read it with this plan.

**Execution:** subagent-driven (the owner's choice). Tasks 1 to 13 run in order. Task 14 changes cloud infrastructure and needs the owner's explicit go-ahead before any `terraform apply`.

## Global Constraints

- Python 3.11 (Dockerfile base `python:3.11-slim`). Local venv: `.venv` (activate before running anything).
- **KushEstates data is in PostgreSQL 16** (owner's decision), never in files and never SQLite. Access through SQLAlchemy 2 + `psycopg` 3; schema changes only through Alembic revisions in `migrations/versions/`. Every update is compare-and-swap on a `version` column. Nested data is `JSONB`; fields we filter or sort on are real columns.
- **The database is optional at import and at startup.** When `SHELBY_DATABASE_URL` is unset the app starts as it does today, `/estates/*` returns 503 "KushEstates database is not configured", and every pre-existing test still passes without Docker. Only tests under `tests/KushEstates/` need Postgres (`docker compose up -d postgres`).
- Every row carries `workspace = 'kushestates'` and every query filters on it. No route or tool reads across workspaces.
- Deal stages, in order: `lead → analysis → offer → contract → open_title → marketing → showings → assignment → title_clearance → closing → post_close`, plus `dead` (with a reason). Exit type: `assignment` or `double_close`.
- Margin math (Handbook): ARV = the **lower** of the comps average and (average $/sqft × subject sqft); MAO = 0.70 × ARV − repairs for flips, 0.80 for rentals (per-buyer-type settings); maximum contract price with the seller = MAO − assignment fee; repairs get a 10% buffer by default; stress test deducts 4% of ARV (spec says 3 to 5%; this is my call). Repair screen ranges per sqft: light $10 to 20, medium $25 to 35, heavy $40 to 60.
- **Numbers come from Python, never from the model.** The agent narrates figures the code computed.
- Phase 1 agents have **no outbound tools**. Allowed tools for any estates agent are limited to `search_documents`, `calculate`, `get_current_time` and `web_search` (read-only). Gmail, Facebook, Instagram and Twilio are phases 6 and 7 (spec 5.12) and are not in this plan.
- Nothing moves a deal's stage except an approved approval or the owner's own manual move, and both are recorded in `history`.
- The Handbook PDF (already at `data/docs/owner/KushEstates Real Estate Handbook.pdf`) contains the owner's phone and email: it is ingested **owner-only** and must never appear in a public or viewer search.
- Dashboard stack: React + TypeScript + Vite + Tailwind, built in a Node stage of the Dockerfile. Logged-out visitors and viewers get the existing public chat unchanged.
- Every new route needs a permission dependency (the route-audit test enforces it). New permission: `Permission.MANAGE_ESTATES` (owner only, automatically, since the owner holds every permission).
- Commits: one per task, sentence-case message in the style of the existing log, ending with the line `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

Inputs the spec implies that no happy-path test would hit. Each has its test in the owning task.

1. **Too few or bad comps** (0, 1 or 2 comps, subject sqft missing or 0): analysis refuses with a clear error, never a divide-by-zero or a made-up ARV. (Task 3)
2. **Double or stale approval** (approving twice; approving after the deal was moved by hand): second action is a 409, the deal moves once. (Task 8)
3. **Agent produced nothing usable** (empty reply, or the loop's `"Max iterations reached."`): no approval is created and the owner sees a failure, not a blank draft. (Task 8)
4. **Daily spend cap already reached:** a stage run is refused with no approval created. (Task 8)
5. **Bad ids and bad rows** (a deal id like `../../x`, a row whose JSON no longer matches the model after a hand edit, two requests updating the same deal at once): 404, skipped with a warning, and exactly one winner respectively; never a crash or a lost update. (Tasks 1, 9)

---

### Task 1: Postgres foundation and the versioned repository

**Files:**
- Create: `docker-compose.yml` (service `postgres`, image `postgres:16`, port 5432, volume, healthcheck, user/password/db `shelby`), `docker/initdb/01-test-db.sql` (creates `shelby_test`), `alembic.ini`, `migrations/env.py`, `migrations/versions/0001_baseline.py` (empty upgrade), `shelby/KushEstates/__init__.py` (empty for now), `shelby/KushEstates/db.py`, `shelby/KushEstates/repo.py`
- Modify: `requirements.txt` (add `psycopg[binary]>=3.2` and `alembic>=1.13`)
- Test: `tests/KushEstates/__init__.py`, `tests/KushEstates/conftest.py`, `tests/KushEstates/test_repo.py`

**Interfaces:**
- Produces in `db.py`: `database_url() -> str | None` (reads `SHELBY_DATABASE_URL`; a plain `postgresql://` value is rewritten to `postgresql+psycopg://`); `get_engine(url: str | None = None) -> Engine` (cached per URL, `pool_pre_ping=True`); `run_migrations(url: str | None = None) -> None` (Alembic `upgrade head`, wrapped in a Postgres advisory lock so two Cloud Run instances starting together don't race).
- Produces in `repo.py`: `NotFound(KeyError)`; `VersionConflict(Exception)` with `.current_version: int`; `VersionedRepo[M]` with `__init__(engine, table: Table, model: type[M], workspace: str = "kushestates", index: Callable[[M], dict[str, Any]] = lambda m: {})`, `create(record: M) -> M`, `get(record_id: str) -> M`, `list(**filters) -> list[M]` (equality filters on indexed columns; newest first), `update(record: M, expected_version: int) -> M`. Tables follow one shape: `id String(32) primary key`, `workspace`, `version int`, `data JSONB` (the full Pydantic dump), `created_at`, `updated_at`, plus the indexed columns each table adds. Models are Pydantic with `id: str` and `version: int`.
- Test fixtures in `tests/KushEstates/conftest.py`: `engine` (session scope; uses `SHELBY_TEST_DATABASE_URL`, default `postgresql+psycopg://shelby:shelby@localhost:5432/shelby_test`; runs migrations once; **fails with the message "Start Postgres: docker compose up -d postgres" if it cannot connect**) and `db` (per test; truncates every table, yields the engine).

- [ ] **Step 1: Write the failing tests** in `tests/KushEstates/test_repo.py` with a tiny `Thing(BaseModel)` (`id`, `version`, `name`, `color`) and a `things` table the test creates itself, indexed on `color`:
  - `test_create_then_get_round_trips_and_sets_version_1`
  - `test_update_with_current_version_bumps_version`
  - `test_update_with_stale_version_raises_version_conflict_carrying_the_current_one` (`exc.current_version == 2`)
  - **Review Focus 5:** `test_two_concurrent_updates_with_the_same_version_only_one_wins` (two threads; exactly one `VersionConflict`)
  - **Review Focus 5:** `test_get_rejects_ids_that_are_not_32_hex_chars` (`"../../x"`, `"a/b"`, `""` raise `NotFound` without touching the database)
  - **Review Focus 5:** `test_list_skips_a_row_that_no_longer_validates_and_warns` (insert a row with `data = '{"id": 1}'` by raw SQL; `caplog` has the warning)
  - `test_list_filters_on_indexed_columns_newest_first`
  - `test_queries_are_scoped_to_the_workspace` (a repo built with `workspace="other"` sees nothing)
  - `test_run_migrations_is_idempotent_and_safe_from_two_threads`
  - `test_database_url_rewrites_plain_postgres_scheme_and_is_none_when_unset`
- [ ] **Step 2: Start Postgres and run to confirm failure:** `docker compose up -d postgres` then `.venv\Scripts\python.exe -m pytest tests/KushEstates/test_repo.py -q` -> FAIL (module not found).
- [ ] **Step 3: Implement** the compose file, Alembic scaffold (`migrations/env.py` reads `db.database_url()`), `db.py` and `repo.py`. Compare-and-swap is `UPDATE ... SET version = :v + 1, data = :data, ... WHERE id = :id AND workspace = :w AND version = :v`; zero rows updated means re-read to raise `NotFound` or `VersionConflict(current_version=...)`.
- [ ] **Step 4: Run tests** -> all PASS. Also run `.venv\Scripts\python.exe -m pytest tests -q --ignore=tests/KushEstates` to confirm nothing else needed the database.
- [ ] **Step 5: Commit** "Add Postgres, Alembic and a versioned repository for KushEstates".

### Task 2: Deal models, pipeline and deal store

**Files:**
- Create: `shelby/KushEstates/models.py`, `shelby/KushEstates/pipeline.py`, `shelby/KushEstates/deals.py`, `migrations/versions/0002_deals.py` (table `deals`: shared columns plus indexed `stage`)
- Test: `tests/KushEstates/test_deals.py`

**Interfaces:**
- Consumes: `VersionedRepo`, `VersionConflict`, `NotFound`, the `db` fixture (Task 1).
- Produces in `models.py`: `Stage`, `ExitType` (str Enums with the values in Global Constraints); `Comp(address: str, sold_price: float > 0, sqft: float > 0, distance_mi: float | None, sold_date: date | None)`; `Numbers(asking_price, arv, repairs, repair_level: Literal["light","medium","heavy"] | None, assignment_fee, buyer_price, subject_sqft, comps: list[Comp], buyer_type: Literal["flip","rental"] = "flip")` (all money fields `float | None`, all `>= 0`); `HistoryEvent(at: datetime, actor: str, kind: str, detail: dict)`; `Deal(id, version, workspace="kushestates", address, state="NJ", seller_name, seller_phone, motivation, stage=Stage.LEAD, exit_type=ExitType.ASSIGNMENT, numbers: Numbers, notes: str, history: list[HistoryEvent], dead_reason: str | None, created_at, updated_at)`; `Check(rule: str, passed: bool, detail: str)`; `Task(...)` and `Approval(...)` are added in Task 4.
- Produces in `pipeline.py`: `STAGES: list[Stage]` (happy path, no `dead`); `next_stage(stage: Stage) -> Stage | None`; `KIND_RULES: dict[str, tuple[Stage, Stage | None]]` mapping each agent output kind to `(stage it runs in, stage approval moves to or None)`: `call_script → (lead, None)`, `call_summary → (lead, analysis)`, `deal_analysis → (analysis, offer)`, `offer → (offer, contract)`; `TASK_ON_ENTRY: dict[Stage, tuple[str, str]]` (task title, assignee) for every stage, e.g. `analysis → ("Paste comps and repairs, then run the deal analysis", "kushaan")`.
- Produces in `deals.py`: `review_metrics(deals: list[Deal]) -> dict` returning `{"closed_deals": int, "avg_days_lead_to_contract": float | None, "avg_days_contract_to_closing": float | None}`, computed from the `at` timestamps of `stage_change` history events (`detail` holds `from` and `to`); profit, marketing source and issues metrics come in later phases. `DealStore(engine: Engine)` with `create(address: str, **fields) -> Deal` (appends a `created` history event, actor `kushaan`), `get`, `list`, `update(deal, expected_version) -> Deal` (also stamps `updated_at`), `move_stage(deal_id: str, stage: Stage, *, reason: str, expected_version: int, actor: str, approval_id: str | None = None) -> Deal`.

- [ ] **Step 1: Write failing tests** in `tests/KushEstates/test_deals.py`:
  - `test_new_deal_starts_at_lead_with_a_created_event_and_workspace_kushestates`
  - `test_move_stage_records_actor_from_to_reason_and_approval_id`
  - `test_move_to_the_same_stage_is_rejected` (`ValueError`)
  - `test_move_to_dead_requires_a_reason_and_stores_it`
  - `test_move_with_a_stale_version_raises_version_conflict`
  - `test_next_stage_follows_the_handbook_order_and_ends_at_post_close` (assert full list equals Global Constraints order; `next_stage(Stage.POST_CLOSE) is None`)
  - `test_every_stage_has_an_entry_task`
  - `test_review_metrics_average_the_days_between_stage_entries` (two deals with hand-built history; assert both averages and `closed_deals == 2`) and `test_review_metrics_are_none_when_no_deal_has_closed`
- [ ] **Step 2: Run to confirm failure.**
- [ ] **Step 3: Implement** the models, pipeline tables and `DealStore` (thin layer over `VersionedRepo` with the `0002_deals` migration; new ids are `uuid4().hex`).
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** "Add deal models, the Handbook pipeline and the deal store".

### Task 3: Deal analysis (pure math)

**Files:**
- Create: `shelby/KushEstates/settings.py` (model only here; store comes in Task 6), `shelby/KushEstates/analysis.py`
- Test: `tests/KushEstates/test_analysis.py`

**Interfaces:**
- Consumes: `Numbers`, `Comp` (Task 2).
- Produces in `settings.py`: `EstatesSettings(BaseModel)` with `flip_rate=0.70`, `rental_rate=0.80`, `repair_buffer=0.10`, `stress_pct=0.04`, `default_assignment_fee: float | None = None`, `repair_ranges: dict[str, tuple[float, float]] = {"light": (10, 20), "medium": (25, 35), "heavy": (40, 60)}`, `agent_models: dict[str, str] = {}`.
- Produces in `analysis.py`: `AnalysisError(ValueError)`; `Analysis` (frozen dataclass: `arv_comps_avg`, `arv_ppsf`, `arv`, `arv_method: Literal["comps","ppsf"]`, `repairs_base`, `repairs_total`, `rate`, `mao`, `max_seller_price`, `buyer_profit: float | None`, `buyer_profit_stressed: float | None`, `fee: float | None`, `flags: list[str]`, `inputs: dict`); `analyze(numbers: Numbers, settings: EstatesSettings) -> Analysis`; `render(analysis: Analysis) -> str` (Markdown table of every figure with its inputs, amounts formatted `f"{x:,.0f}"`).

- [ ] **Step 1: Write failing tests** (comps helper builds 3 comps with distinct addresses). Exact values:
  - `test_arv_takes_the_lower_of_comps_average_and_ppsf`: comps `(310000,1550),(320000,1600),(316000,1580)`, subject 1560 → `arv == 312000`, `arv_method == "ppsf"`, `arv_comps_avg ≈ 315333.33`.
  - `test_mao_matches_the_handbook_example`: that ARV, repairs 25000, `repair_buffer=0` → `mao == 193400`.
  - `test_mao_199k_example_and_seller_ceiling`: comps all `(320000,1600)`, subject 1600, repairs 25000, fee 10000, buffer 0 → `mao == 199000`, `max_seller_price == 189000`.
  - `test_buyer_price_above_mao_is_flagged_with_the_gap`: buyer_price 210000 → a flag containing `"$11,000 above MAO"`; `buyer_profit == 85000`.
  - `test_asking_price_above_the_seller_ceiling_is_flagged`: asking 190000, fee 10000 → flagged; fee 9000 → not flagged.
  - `test_rental_uses_the_80_percent_rate`: `buyer_type="rental"` → `mao == 231000`.
  - `test_default_ten_percent_buffer_applies_to_repairs`: default settings, repairs 25000 → `repairs_total == 27500`, `mao == 196500`.
  - `test_repairs_come_from_the_level_midpoint_when_not_given`: `repair_level="medium"`, subject 1500 → `repairs_base == 45000`.
  - `test_stress_test_deducts_four_percent_of_arv`.
  - **Review Focus 1:** `test_fewer_than_three_comps_is_an_error` (0, 1 and 2 comps → `AnalysisError` mentioning "3 comps"); `test_missing_or_nonpositive_subject_sqft_is_an_error`; `test_comp_with_zero_sqft_is_rejected_by_the_model` (pydantic `ValidationError`); `test_neither_repairs_nor_level_given_is_an_error`.
  - `test_render_lists_every_figure_with_its_inputs` (output contains `"312,000"`, `"193,400"`, and the method name).
- [ ] **Step 2: Run to confirm failure.**
- [ ] **Step 3: Implement.** Minimum 3 comps is my call (the Handbook's examples use three); say so in the module docstring. Repairs total = base × (1 + buffer). Money is `float`, rounded only in `render`.
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** "Add the deal analysis: ARV, MAO, seller ceiling, flags and stress test".

### Task 4: Task and approval records

**Files:**
- Modify: `shelby/KushEstates/models.py` (add `Task`, `Approval`)
- Create: `shelby/KushEstates/tasks.py`, `shelby/KushEstates/approvals.py`, `migrations/versions/0003_tasks_approvals.py` (tables `tasks` with indexed `status`, `assignee`, `deal_id`; `approvals` with indexed `status`, `deal_id`)
- Test: `tests/KushEstates/test_tasks_approvals.py`

**Interfaces:**
- Consumes: `VersionedRepo`, `Check`, `Stage`.
- Produces: `Task(id, version, workspace, deal_id: str | None, title, assignee: str, due: date | None, status: Literal["open","done"] = "open", source: Literal["human","orchestrator"], created_at)`; `Approval(id, version, workspace, deal_id, agent, kind: str, from_stage: Stage, target_stage: Stage | None, draft: str, edited_body: str | None, checks: list[Check], status: Literal["pending","approved","edited","rejected"] = "pending", override_reason: str | None, decided_by: str | None, decided_at: datetime | None, created_at)`. `TaskStore(engine)`: `create(title, *, assignee, source, deal_id=None, due=None) -> Task`, `get`, `list(status: str | None = None, deal_id: str | None = None)`, `update(task, expected_version)`. `ApprovalStore(engine)`: `create(**fields) -> Approval`, `get`, `list(status: str | None = None, deal_id: str | None = None)`, `update(approval, expected_version)`.

- [ ] **Step 1: Write failing tests:** `test_task_list_filters_by_status_and_deal`; `test_approval_defaults_to_pending_and_keeps_its_checks`; `test_approval_update_with_stale_version_conflicts`; `test_approval_list_newest_first`.
- [ ] **Step 2: Run to confirm failure.**
- [ ] **Step 3: Implement** thin stores over `VersionedRepo` with the migration above. `list` returns newest first.
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** "Add task and approval records".

### Task 5: House-rule checks

**Files:**
- Create: `shelby/KushEstates/rules.py`
- Test: `tests/KushEstates/test_rules.py`

**Interfaces:**
- Consumes: `Check`, `Analysis`, `Deal`.
- Produces: `check_no_ownership_claims(text: str) -> Check`; `check_fair_housing(text: str) -> Check`; `check_marketing(text: str, *, address: str, pof_verified: bool) -> list[Check]`; `check_contract(text: str) -> list[Check]` (requires "and/or assigns" and a mention of attorney review); `check_deal_flags(analysis: Analysis) -> list[Check]` (one failed check per flag); `run_checks(kind: str, draft: str, deal: Deal, analysis: Analysis | None) -> list[Check]`. Rule names are stable strings: `"no_ownership_claim"`, `"fair_housing"`, `"disclosure"`, `"address_withheld"`, `"and_or_assigns"`, `"attorney_review"`, `"above_mao"`.

- [ ] **Step 1: Write failing tests:**
  - `test_ownership_claims_fail`: "I own this property", "we own the house", "our property is available" fail; "KushEstates holds a purchase contract" passes.
  - `test_fair_housing_phrases_fail`: "no kids", "families only", "adults only", "christian neighborhood" fail; neutral text passes.
  - `test_marketing_needs_the_equitable_interest_and_as_is_disclosure`: missing either → `"disclosure"` fails; text containing "KushEstates holds equitable interest; property sold as-is." passes.
  - `test_marketing_address_is_withheld_until_proof_of_funds`: street part of the address in the text with `pof_verified=False` → `"address_withheld"` fails; with `True` passes.
  - `test_contract_needs_and_or_assigns_and_attorney_review`.
  - `test_deal_flags_become_failed_above_mao_checks`.
  - `test_run_checks_by_kind`: `call_script`, `call_summary`, `offer` run ownership + fair housing; `offer` and `deal_analysis` also run deal flags; unknown kind raises `ValueError`.
- [ ] **Step 2: Run to confirm failure.**
- [ ] **Step 3: Implement** with case-insensitive regex lists held as module constants (easy to extend). `check_marketing` and `check_contract` exist now but are wired in by later phases; `run_checks` wires only the kinds Phase 1 produces.
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** "Add the Handbook house-rule checks".

### Task 6: Settings store and usage ledger

**Files:**
- Modify: `shelby/KushEstates/settings.py` (add `SettingsStore`)
- Create: `shelby/KushEstates/ledger.py`, `migrations/versions/0004_settings_ledger.py` (table `estates_settings`: `workspace` primary key, `data` JSONB; table `usage_ledger`: `id` bigserial, `ts` timestamptz, `workspace`, `agent`, `deal_id` nullable, `model`, four token columns, `cost_usd` numeric, index on `(workspace, ts)`)
- Test: `tests/KushEstates/test_settings_ledger.py`

**Interfaces:**
- Consumes: `EstatesSettings` (Task 3), the `db` fixture.
- Produces: `SettingsStore(engine, workspace="kushestates")` with `get() -> EstatesSettings` (defaults if no row or the stored JSON is invalid) and `put(settings: EstatesSettings) -> EstatesSettings` (upsert). `LedgerEntry` (dataclass: `ts: datetime, workspace: str, agent: str, deal_id: str | None, model: str, input_tokens: int, output_tokens: int, cache_read_tokens: int, cache_write_tokens: int, cost_usd: float`). `Ledger(engine)`: `record(entry) -> None` (insert only), `entries(day: date, workspace: str = "kushestates") -> list[LedgerEntry]`, `summary(days: int = 30, workspace: str = "kushestates") -> dict` with keys `by_day` (list of `{date, cost_usd, input_tokens, output_tokens}`), `by_agent`, `by_deal`, `today_usd`.

- [ ] **Step 1: Write failing tests:** `test_settings_default_when_missing_and_round_trip`; `test_invalid_stored_settings_fall_back_to_defaults`; `test_ledger_record_and_read_back_one_entry`; `test_entries_are_scoped_to_the_day_and_workspace`; `test_summary_groups_by_day_agent_and_deal`; `test_two_threads_recording_at_once_lose_no_entries` (50 inserts from 5 threads, all 50 read back).
- [ ] **Step 2: Run to confirm failure.**
- [ ] **Step 3: Implement.** Use SQL `GROUP BY` for the summary. Because Postgres serializes the inserts, there is no per-instance file workaround here.
- [ ] **Step 4: Run tests** -> PASS.
- [ ] **Step 5: Commit** "Add estates settings and the usage ledger in Postgres".

### Task 7: Role-scoped agents and ledger hookup

**Files:**
- Modify: `shelby/agent.py` (`ShelbyAgent.__init__`, `_run`, `stream` untouched), `shelby/prompts.py` (`system_blocks(text: str | None = None)`), `shelby/api/main.py` (owner chat records to the ledger when a database is configured)
- Test: `tests/KushEstates/test_agent_scoping.py`

**Interfaces:**
- Produces: new keyword-only `ShelbyAgent.__init__` params: `system: str | None = None` (replaces the default system prompt text), `allowed_tools: frozenset[str] | None = None` (only these tool names are offered **and** dispatched), `model: str | None = None` (tried first, then the rest of `MODEL_CHAIN`), `usage_sink: Callable[[TokenUsage], None] | None = None` (called once per finished chat with the final `TokenUsage`). `system_blocks(text)` uses `text` when given. Defaults keep today's behavior exactly.

- [ ] **Step 1: Write failing tests** with a scripted fake Anthropic client (copy the `FakeClient` pattern from `tests/test_api.py:20-65`, monkeypatch `shelby.agent.anthropic.Anthropic`):
  - `test_allowed_tools_limits_the_tools_sent_to_the_model` (tool names sent `== ["calculate"]`)
  - `test_a_tool_outside_allowed_tools_is_refused_even_if_the_model_asks` (model asks for `web_search`; the tool_result text contains `"not available to this agent"`)
  - `test_system_override_replaces_the_default_prompt`
  - `test_model_override_is_tried_first_then_the_chain`
  - `test_usage_sink_receives_the_final_token_usage_once`
  - `test_default_agent_behavior_is_unchanged` (no new args: all owner tools offered, default system prompt)
    - Also in `tests/KushEstates/test_agent_scoping.py` (needs the `db` fixture and `SHELBY_DATABASE_URL` set to the test database via `monkeypatch`): `test_owner_chat_writes_a_ledger_entry_tagged_shelby`, using the `client` pattern from `tests/test_api.py`; and `test_owner_chat_still_works_with_no_database_configured`.
- [ ] **Step 2: Run to confirm failure.**
- [ ] **Step 3: Implement.** Filter `_cached_tools` output by `allowed_tools` (keep the cache breakpoint on the last remaining tool). Check `allowed_tools` before calling `dispatch`. In `main.py` the owner agent is built with `usage_sink` writing a `LedgerEntry(agent="shelby", deal_id=None, workspace="kushestates")` to the container's ledger (the container arrives in Task 9; until then add a helper `_ledger() -> Ledger | None` in `main.py` that returns a `Ledger` when `db.database_url()` is set and `None` otherwise, and have Task 9 replace it with the container's ledger). With no database configured the sink does nothing. Public RAG chat (`llm.complete`) is out of the ledger in this phase: my call, to keep owner-agent spend as the first, accurate number.
- [ ] **Step 4: Run** `tests/KushEstates/test_agent_scoping.py`, `tests/test_agent.py`, `tests/test_api.py`, `tests/test_tool_permissions.py` → PASS.
- [ ] **Step 5: Commit** "Let an agent run with its own prompt, tools and model, and record its spend in the ledger".

### Task 8: Agent definitions and the orchestrator

**Files:**
- Create: `shelby/KushEstates/agents.py`, `shelby/KushEstates/orchestrator.py`, `shelby/KushEstates/prompts/acquisitions.md` (role prompt text), `migrations/versions/0005_agents.py` (table `agents`: shared columns, `name` unique per workspace)

- Modify: `shelby/KushEstates/__init__.py` (add `Estates` container)
- Test: `tests/KushEstates/test_agents.py`, `tests/KushEstates/test_orchestrator.py`

**Interfaces:**
- Consumes: everything from Tasks 1 to 7.
- Produces in `agents.py`: `SAFE_TOOLS = frozenset({"search_documents", "calculate", "get_current_time", "web_search"})`; `AgentDefinition(name: str, role_prompt: str, model: str | None = None, allowed_tools: list[str], stages: list[Stage])` (validator: `allowed_tools ⊆ SAFE_TOOLS`, else `ValueError`); `DEFAULT_AGENTS: dict[str, AgentDefinition]` containing `"acquisitions"` (stages lead, analysis, offer; prompt loaded from `prompts/acquisitions.md`); `AgentRegistry(engine)` with `ensure_defaults()` (inserts missing rows, never overwrites an edited one), `get(name) -> AgentDefinition`, `put(definition) -> AgentDefinition` (validates), `list() -> list[AgentDefinition]`.
- Produces in `orchestrator.py`: errors `StageHasNoAgent`, `AgentFailed`, `SpendCapReached`, `AlreadyDecided`, `StaleApproval` (all `Exception`), `ChecksFailed(checks: list[Check])`; `Orchestrator(deals, tasks, approvals, settings, agents, ledger, agent_factory=None)` with:
  - `run_stage(deal_id: str, kind: str, instructions: str | None = None) -> Approval`
  - `decide(approval_id: str, decision: Literal["approve","edit","reject"], *, edited_body: str | None = None, override_reason: str | None = None, actor: str = "kushaan") -> Approval`
  - `move_stage(deal_id, stage, *, reason, expected_version, actor="kushaan") -> Deal` (delegates to `DealStore.move_stage`)
- Produces in `__init__.py`: `Estates` (dataclass-like container built by `Estates.open(engine: Engine)`) exposing `deals, tasks, approvals, settings, agents, ledger, orchestrator`.

`acquisitions.md` must say, in the agent's own voice: it prepares work for Kushaan and never contacts anyone; it never claims KushEstates owns a property (it holds a purchase contract and offers equitable interest); figures in the "Computed analysis" block are final and must not be recomputed or changed; it uses `search_documents` for the Handbook's guidance (seller types and approaches, power questions, NJ essentials) and `web_search` for current market or public-record facts, citing what it found; and the output for each kind: `call_script` (opening, discovery questions in the Handbook's lead-intake order, motivation probes, objection answers by seller type), `call_summary` (facts captured, motivation, seller type, next step, red flags, from the owner's call notes), `deal_analysis` (plain-language reading of the computed table and what to verify), `offer` (an offer message using certainty + speed, within the computed seller ceiling).

- [ ] **Step 1: Write failing tests** (fake model via the Task 7 pattern; the `db` fixture; `spend_cap` patched where noted):
  - `test_default_acquisitions_agent_only_has_safe_tools_and_covers_lead_analysis_offer`
    - `test_putting_an_agent_that_lists_send_file_is_rejected` (`ValueError`), and `test_a_stored_agent_row_with_a_forbidden_tool_is_skipped_on_list_with_a_warning`
  - `test_ensure_defaults_does_not_overwrite_an_edited_agent`
  - `test_the_acquisitions_agent_can_use_web_search_but_not_send_file`
  - `test_run_call_script_creates_a_pending_approval_with_no_target_stage` (draft equals the model text; the user message sent to the model contains the deal address and `call_script`; one ledger entry with `agent == "acquisitions"` and the deal id)
  - `test_approving_a_call_script_creates_a_task_for_kushaan_and_does_not_move_the_stage`
  - `test_approving_a_call_summary_moves_the_deal_to_analysis_with_an_entry_task_and_history_linking_the_approval`
  - `test_deal_analysis_prompt_contains_the_computed_numbers` (ARV/MAO deal from Task 3; prompt contains `"193,400"`; the approval's draft is the model text but `checks` include the `above_mao` result)
  - `test_a_failed_check_blocks_approval_until_an_override_reason_is_given` (model says "I own this property"; `decide("approve")` raises `ChecksFailed`; with `override_reason="quoting the seller"` it is approved and the reason is stored)
  - `test_edit_stores_the_edited_body_and_moves_the_stage_like_approve` and `test_reject_changes_nothing_but_the_approval`
  - `test_stage_without_an_agent_raises_stage_has_no_agent` (deal at `contract`)
  - `test_kind_must_match_the_deal_stage` (`offer` on a `lead` deal → `ValueError`)
  - **Review Focus 2:** `test_deciding_twice_raises_already_decided_and_moves_the_deal_once`; `test_approving_after_a_manual_move_raises_stale_approval` (run `call_summary`, manually move the deal, then approve).
  - **Review Focus 3:** `test_empty_or_max_iterations_reply_is_a_failure_with_no_approval` (parametrize `""`, `"   "`, `"Max iterations reached."` → `AgentFailed`; `approvals.list()` empty).
  - **Review Focus 4:** `test_spend_cap_reached_refuses_the_run_with_no_approval` (monkeypatch `shelby.guardrails.spend_cap.exceeded` to `True`).
- [ ] **Step 2: Run to confirm failure.**
- [ ] **Step 3: Implement.** `run_stage`: validate kind against `KIND_RULES` and the deal's stage → `StageHasNoAgent` if the stage has no agent; check the spend cap; for `deal_analysis` compute `analyze(...)` and put `render(analysis)` into the prompt under a "Computed analysis" heading; build `ShelbyAgent(system=role_prompt, allowed_tools=..., model=settings.agent_models.get(name) or definition.model, usage_sink=<ledger writer tagged with agent and deal id>)`; treat empty/whitespace/`"Max iterations reached."` as `AgentFailed`; run `rules.run_checks`; create the approval with `from_stage = deal.stage`. `decide`: reject if status is not `pending` (`AlreadyDecided`); on approve/edit require every check passed or an `override_reason` (`ChecksFailed`); if `deal.stage != approval.from_stage` raise `StaleApproval`; with `target_stage` move the deal and create the entry task from `TASK_ON_ENTRY`, otherwise (`call_script`) create the task "Make the call using the approved script" for `kushaan`; stamp `decided_by`/`decided_at`. The `agent_factory` argument exists only so tests can inject a fake; the default builds a real `ShelbyAgent`.
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** "Add the Acquisitions agent and the approval-gated orchestrator".

### Task 9: API routes and permission

**Files:**
- Modify: `shelby/api/rbac.py` (add `MANAGE_ESTATES`), `shelby/api/main.py` (lifespan: when `db.database_url()` is set, run migrations, `Estates.open(get_engine())`, `ensure_defaults()` and store it on `app.state.estates`, else store `None`; include the router; replace the Task 7 `_ledger()` helper with the container's ledger), `tests/test_route_audit.py`, `tests/test_rbac.py` if it enumerates permissions
- Create: `shelby/api/estates_routes.py`
- Test: `tests/KushEstates/test_routes.py`

**Interfaces:**
- Consumes: `Estates` container, orchestrator errors.
- Produces: `router = APIRouter(prefix="/estates", dependencies=[Depends(require(Permission.MANAGE_ESTATES))])` with:
  - `GET /overview` → `{"deals_by_stage": {stage: n}, "pending_approvals": n, "open_tasks": n, "spend_today_usd": float, "review": review_metrics(...)}`
  - `GET /deals`, `POST /deals` (201, body `{address, state?, seller_name?, seller_phone?, motivation?, exit_type?, numbers?}`), `GET /deals/{deal_id}`, `PATCH /deals/{deal_id}` (body: `expected_version` plus any editable fields), `POST /deals/{deal_id}/move` (`{stage, reason, expected_version}`), `POST /deals/{deal_id}/analysis` (computes and returns `Analysis` plus `render`, no state change), `POST /deals/{deal_id}/run` (`{kind, instructions?}` → the new approval)
  - `GET /tasks?status=&deal_id=`, `POST /tasks`, `PATCH /tasks/{task_id}`
  - `GET /approvals?status=&deal_id=`, `POST /approvals/{approval_id}/decision` (`{decision, edited_body?, override_reason?}`)
  - `GET /agents`, `GET /settings`, `PUT /settings`
  - Error mapping: `NotFound` 404; `VersionConflict` 409 `{"detail": ..., "current_version": n}`; `ChecksFailed` 409 `{"detail": ..., "checks": [...]}`; `AlreadyDecided`/`StaleApproval` 409; `StageHasNoAgent`/`ValueError` 400; `AnalysisError`/pydantic 422; `SpendCapReached` 503; `AgentFailed` 502. Agent runs execute in `run_in_threadpool`.

- [ ] **Step 1: Write failing tests** (use the `client` fixture pattern from `tests/test_api.py`, with `OWNER` header; a viewer cookie via the helpers in `tests/test_login.py`):
    - `test_estates_routes_return_503_when_no_database_is_configured` (owner header, `SHELBY_DATABASE_URL` unset)
  - `test_anonymous_and_viewer_are_refused_on_every_estates_route` (iterate `router.routes`, fill path params with `"x"`, expect 401/403 for anonymous and 403 for viewer)
  - `test_create_get_and_list_deals` (201, id is 32 hex, version 1)
  - `test_patch_with_a_stale_version_is_409_with_current_version`
  - `test_string_currency_like_$320,000_is_422`
  - **Review Focus 5:** `test_a_deal_id_with_path_characters_is_404` (`/estates/deals/..%2F..%2Fx`, `/estates/deals/not-a-real-id`)
  - `test_analysis_with_two_comps_is_422`
  - `test_run_then_decision_flow_through_http` (fake model; run `call_script`, list approvals, approve, task exists)
  - `test_a_failed_check_decision_is_409_with_the_checks`
  - `test_overview_counts_deals_by_stage_and_pending_approvals`
  - `test_settings_round_trip`
  - In `tests/test_route_audit.py`: assert `("GET", "/estates/deals")` requires `{Permission.MANAGE_ESTATES}` (inherited counts, since the dependency sits on the router; extend the assertion helper if needed).
- [ ] **Step 2: Run to confirm failure.**
- [ ] **Step 3: Implement** the permission, router and wiring. Routes get the container through a dependency `get_estates(request) -> Estates` that raises 503 when it is `None`. Tests set `SHELBY_DATABASE_URL` to the test database before the app starts (the `client` fixture pattern plus `monkeypatch.setenv`).
- [ ] **Step 4: Run** `tests/KushEstates tests/test_route_audit.py tests/test_rbac.py tests/test_api.py` → PASS.
- [ ] **Step 5: Commit** "Expose KushEstates through owner-only API routes".

### Task 10: Ingest the Handbook as an owner-only document

**Files:**
- Modify: `tests/test_rag_visibility.py` (one test)
- Data (gitignored, already in place): `data/docs/owner/KushEstates Real Estate Handbook.pdf`

**Interfaces:**
- Consumes: `shelby.rag.ingest.ingest(root)`, `shelby.rag.retriever.retrieve`.

- [ ] **Step 1: Write the test** `test_files_in_the_owner_folder_are_never_returned_for_public_visibility` using a tiny generated PDF in a tmp `docs/owner/` folder (follow the existing fixtures in that file): after ingest, retrieval with `visibility=["public"]` returns nothing from it and with `["owner"]` returns it. It may pass immediately if visibility already works; keep it as the regression guard and say so in the commit.
- [ ] **Step 2: Run it:** `.venv\Scripts\python.exe -m pytest tests/test_rag_visibility.py -q`.
- [ ] **Step 3: Ingest the real file:** `.venv\Scripts\python.exe -m shelby.rag.ingest data/docs`; expect the `owner` chunk count to rise.
- [ ] **Step 4: Verify by hand:** `retrieve("What is the MAO formula?", visibility=["owner"])` returns a Handbook chunk; the same call with `visibility=["public"]` returns none from it.
- [ ] **Step 5: Commit** the test only ("Guard owner-only documents from public search"). The PDF and the index stay out of git.

### Task 11: Dashboard shell, Docker build and owner-only serving

**Files:**
- Create: `web/` (Vite React-TS app: `package.json`, `vite.config.ts` with `base: "/dashboard-assets/"` and a dev proxy for `/estates`, `/auth`, `/chat` to `localhost:8000`, `tailwind` setup, `src/main.tsx`, `src/App.tsx`, `src/api.ts`, `src/layout/Shell.tsx`, `src/pages/Placeholder.tsx`, `src/setupTests.ts`), `web/.gitignore`
- Modify: `Dockerfile` (Node build stage producing `web/dist`, copied into the runtime image), `.dockerignore` (exclude `web/node_modules`, `web/dist`), `.gitignore`, `shelby/api/main.py` (serve `/` per role; mount `/dashboard-assets`)
- Test: `tests/KushEstates/test_dashboard_serving.py`, `web/src/App.test.tsx`

**Interfaces:**
- Consumes: `GET /auth/me` → `{"role": "anonymous"|"viewer"|"owner", "email": str | null}`.
- Produces: `main.DASHBOARD_DIR: Path` (default `Path(__file__).resolve().parents[2] / "web" / "dist"`); `GET /` returns `DASHBOARD_DIR/index.html` when the caller is the owner **and** that file exists, otherwise the existing public chat page (Google verification behavior unchanged); `/dashboard-assets` mounts `DASHBOARD_DIR/assets` when it exists. In `web/src/api.ts`: `api<T>(path: string, init?: RequestInit): Promise<T>` that sends cookies, adds `Authorization: Bearer ${import.meta.env.VITE_OWNER_TOKEN}` only in dev when set, and throws `ApiError(status, body)`; a 409 body keeps `current_version` and `checks`. Navigation: Overview, Deals, Tasks, Approvals, Agents (built in Task 12), and Knowledge, Automations, Usage & Models, Memory, Settings as placeholders reading "Coming in phase N" (3, 2, 2, 2, 2).

- [ ] **Step 1: Write failing tests.** Backend (`monkeypatch main.DASHBOARD_DIR` to a tmp dir with an `index.html` containing `DASHBOARD-MARKER`): `test_owner_gets_the_dashboard_at_root_when_it_is_built`; `test_anonymous_and_viewer_still_get_the_public_chat_at_root`; `test_owner_gets_the_public_chat_when_no_dashboard_build_exists`. Frontend (`web/src/App.test.tsx`, Vitest with `fetch` mocked): `shows a sign-in link when /auth/me says anonymous`; `shows a not-allowed message for a viewer`; `renders every navigation item for the owner`; `placeholder pages say which phase they arrive in`.
- [ ] **Step 2: Run to confirm failure:** `.venv\Scripts\python.exe -m pytest tests/KushEstates/test_dashboard_serving.py -q` and `cd web && npm test`.
- [ ] **Step 3: Scaffold and implement.** Add dependencies: `react`, `react-dom`, `react-router-dom`, `@tanstack/react-query`, `tailwindcss` with its Vite plugin, `typescript`, `vite`, `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom` (latest at implementation; record the resolved versions in `package.json`). Dockerfile: new first stage `FROM node:22-slim AS web` running `npm ci && npm run build` in `/web`; runtime stage `COPY --from=web /web/dist /app/web/dist`. Keep the existing `static/index.html` public chat untouched.
- [ ] **Step 4: Run** the backend tests, `cd web && npm test && npm run build` → PASS and a `dist/` produced; then `docker build .` if Docker is available (it is not installed on this machine; skip and say so).
- [ ] **Step 5: Commit** "Add the KushEstates dashboard shell, built in Docker and served to the owner only".

### Task 12: Dashboard screens for phase 1

**Files:**
- Create: `web/src/pages/Overview.tsx`, `Deals.tsx` (board), `DealDetail.tsx`, `Tasks.tsx`, `Approvals.tsx`, `Agents.tsx`, `web/src/components/AskShelby.tsx`, `web/src/types.ts`, `web/src/hooks.ts`
- Modify: `web/src/App.tsx` (routes)
- Test: `web/src/pages/*.test.tsx`

**Interfaces:**
- Consumes: the `/estates/*` routes from Task 9 and `POST /chat` (`{messages: [{role, content}]}` → `{reply, ...}`); `types.ts` mirrors the Pydantic models field for field.
- Produces: screens and behavior below.
  - **Overview:** the four counts and the two deal-review averages from `/estates/overview` (a dash when `null`).
  - **Deals (board):** columns for the 11 stages in order plus Dead; each card shows address, stage, the deal's next open task and a margin chip (assignment fee when known); "New deal" form (address required).
  - **Deal detail:** edit seller and numbers fields (comps entered as rows, numbers parsed to numbers before sending; money fields reject text like `$320,000` with an inline message), buttons "Run analysis" (shows the rendered table), "Draft call script", "Summarize call" (opens a notes box), "Draft offer" (each calls `/run` and links to the new approval), manual "Move stage" with a required reason, and the history list.
  - **Approvals:** pending first; shows the draft, each check with a pass/fail badge; Approve is disabled while any check failed and no override reason is typed; Edit lets the body change before approving; Reject.
  - **Tasks:** open and done, mark done, add a task.
  - **Agents:** read-only list of definitions (name, stages, model, tools).
  - **AskShelby:** a drawer on every page that sends one message to `/chat` and shows the reply.
  - A 409 with `current_version` shows "This changed elsewhere. Reload to continue." and a Reload button (refetch).

- [ ] **Step 1: Write failing tests** (Vitest + Testing Library, `fetch` mocked with fixtures):
  - `board groups deals into stage columns in handbook order and shows Dead last`
  - `a card shows the next open task and the fee chip`
  - `new deal requires an address`
  - `money fields reject currency-formatted text and send plain numbers`
  - `approve is disabled while a check has failed until an override reason is entered`
  - `a 409 version conflict shows the reload message`
  - `run analysis renders the table returned by the API`
  - `an agent failure (502) shows the error and no approval link`
  - `the ask-shelby drawer posts to /chat and shows the reply`
- [ ] **Step 2: Run to confirm failure:** `cd web && npm test`.
- [ ] **Step 3: Implement** the screens with React Query for fetching and mutations (invalidate `deals`, `tasks`, `approvals`, `overview` after each mutation); Tailwind for layout. Visual design (spacing, color, empty states) is the builder's call; keep it consistent with the existing page's light and dark themes.
- [ ] **Step 4: Run** `cd web && npm test && npm run build` → PASS.
- [ ] **Step 5: Commit** "Add the deal board, deal detail, approvals, tasks and agents screens".

### Task 13: End-to-end walk and documentation

**Files:**
- Create: `tests/KushEstates/test_end_to_end.py`
- Modify: `README.md` (a short "KushEstates" section: what it is, `docker compose up -d postgres`, `SHELBY_DATABASE_URL`, how to run `web` in dev with `VITE_OWNER_TOKEN`, how to ingest the Handbook), `PROJECT_STATUS.md` (a dated entry), `.claude/CLAUDE.md` is untouched

- [ ] **Step 1: Write the test** `test_a_deal_goes_from_lead_to_contract_through_approvals` over HTTP with the fake model: create a deal; run and approve `call_script` (task appears, stage unchanged); run `call_summary` with notes and approve (stage `analysis`); patch numbers with three comps; run `deal_analysis` (draft stored, `checks` present) and approve (stage `offer`); run `offer` and approve (stage `contract`); run any kind at `contract` → 400; history shows four entries from approvals plus `created`; the ledger shows one entry per run tagged `acquisitions` with the deal id; the viewer and anonymous callers are refused throughout.
- [ ] **Step 2: Run it** → expect PASS (if it fails, fix the earlier task, not the test).
- [ ] **Step 3: Update `README.md` and `PROJECT_STATUS.md`** (mention the new routes, the dashboard build step and that the first release has no outbound actions).
- [ ] **Step 4: Run the whole suite:** `.venv\Scripts\python.exe -m pytest -q` (the known Windows line-ending failure in `test_downloads_come_only_from_the_outbox` is pre-existing; fix it in this task by writing the file with `write_bytes(b"a\n1\n")`) and `cd web && npm test && npm run build`. Expected: all green.
- [ ] **Step 5: Commit** "Add the end-to-end deal walk and document KushEstates".

---

### Task 14: Cloud SQL for production (needs the owner's go-ahead to apply)

**Files:**
- Modify: `terraform/modules/tenant/main.tf`, `terraform/modules/tenant/variables.tf`, `terraform/modules/tenant/outputs.tf`, `terraform/main.tf` and `terraform/variables.tf` only as needed to pass new variables, `terraform/README.md`

**Interfaces:**
- Produces: a Cloud SQL for PostgreSQL 16 instance (smallest shared-core tier) with one database and one user; a generated password stored in Secret Manager; the Cloud Run service gets the Cloud SQL connection and a `SHELBY_DATABASE_URL` environment variable built from the secret that connects through the unix socket `/cloudsql/<connection name>`; the service account holds `roles/cloudsql.client`; the `sqladmin.googleapis.com` API is enabled. Variables: `enable_database` (bool, default `false`, so nothing changes until it is turned on) and `database_tier`.

- [ ] **Step 1: Add the resources behind `enable_database`** following the module's existing patterns (per-tenant naming, labels, service account). The instance must have no authorized networks (reached only through the Cloud Run connection) and deletion protection on.
- [ ] **Step 2: Validate:** from `terraform/`, `terraform fmt -check`, `terraform validate`, and `terraform plan` with `enable_database = false`. Expected: **no changes**.
- [ ] **Step 3: Plan with it on:** `terraform plan -var enable_database=true`. Expected: only additions (instance, database, user, password secret, IAM binding, API). Show the owner the plan summary.
- [ ] **Step 4: Stop and ask the owner before applying.** The apply creates a billed resource (a small instance costs roughly ten dollars a month; check current pricing). Apply only after an explicit yes, then confirm a fresh Cloud Run revision starts, runs the Alembic migrations (advisory lock) and `/estates/overview` returns 200 for the owner.
- [ ] **Step 5: Commit** "Add an optional Cloud SQL Postgres database to the Terraform tenant module".

## Out of this plan (later phases, from the spec)

Usage and Models, Memory and Automations screens and the model/cap overrides (phase 2); vault, Librarian and graph view (phase 3); Documents agent (4); Marketing and Buyers agents (5); outbound sending (6); calls (7). The checks `check_marketing` and `check_contract` exist now and are wired in by phases 4 and 5.

**Accounts to open now so phases 6 and 7 are not blocked** (spec 5.12): a Twilio account and phone number (plus SMS and voice registration); a Google Cloud OAuth client and consent screen for the business Gmail mailbox; a Meta developer app, a Facebook Page and an Instagram professional account linked to it (app review takes time). Facebook Marketplace has no posting API, so Marketplace listings stay drafted-by-Shelby, posted-by-you.
