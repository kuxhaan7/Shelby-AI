# KushEstates on Shelby: design

Date: 2026-11-27 · Status: draft, awaiting owner approval · Owner: Kushaan

## 1. Intent

Kushaan runs a property wholesaling business (finds properties, gets them under contract with the owner,
assigns the contract to a cash buyer, gets paid at closing). Today every step is manual. The goal is a
**company of AI agents** that runs the paperwork and thinking around each deal, with Kushaan approving every
step that leaves the building.

- **Shelby** is the superbrain: login, models, token spend, global memory, orchestration.
- **KushEstates** is the first company living inside Shelby: its own deals, tasks, agents, knowledge graph,
  memory and rules. Shelby runs it; Kushaan oversees it.
- The web frontend becomes a real dashboard for the logged-in owner. Logged-out visitors keep the existing
  public chat.

## 2. Goals, non-goals, anti-goals

**Goals**
1. A deal board: every deal visible by stage, with its next task and who owns that task (human or agent).
2. Specialist agents, one per stage, run by an orchestrator, each with its own prompt, model and tool set.
3. A knowledge graph (Obsidian-compatible markdown with `[[wikilinks]]`) that grows as documents and deal
   outcomes are fed in, and is browsable in the dashboard and openable in Obsidian.
4. Visibility and control over Shelby itself: tasks, automations, sub-agents, models, token spend, memory.
5. Everything outbound waits for the owner's approval, with an audit trail.

**Non-goals (this design)**
- Finding properties. Kushaan finds them himself and adds them to Shelby.
- Placing phone calls, sending texts or email, posting listings or emailing attorneys **in phases 0 and 1**.
  The owner wants all of these (Twilio, Gmail, Facebook, Instagram); they are phases 6 and 7, each behind the
  approval gate and the compliance checks in 5.10 and 5.12. Read-only web search is available from phase 1.
- Multi-company UI. Data is tagged by workspace from day one, but there is exactly one workspace.
- Legal advice. Shelby fills a lawyer-approved template and flags gaps; an attorney decides.

**Anti-goals (failure even if it works)**
- Anything reaching an owner, buyer or attorney that the owner didn't approve.
- A wrong margin or contract number that looks authoritative. Every figure shows its inputs.
- Deal data lost or corrupted by two instances writing at once.
- KushEstates data leaking into Shelby's public chat or its general document search.

## 3. Constraints (found in the repo)

- Backend is FastAPI; the frontend is one static `shelby/api/static/index.html` (732 lines, no framework).
- Roles exist (owner, viewer) with per-permission route guards (`rbac.py`); Google login is in place.
- Existing data lives under `SHELBY_DATA_DIR` = `/data`, a gcsfuse mount of a GCS bucket on Cloud Run, up to 2
  instances, as JSON files. That is fine for Shelby's own notes but unsafe for concurrent writes, so
  **KushEstates records go in PostgreSQL** (owner's decision), not in files.
- Docker Desktop is installed on the owner's machine (daemon not always running), so local development and
  tests use a Postgres container. Production Postgres is Cloud SQL, managed by the existing Terraform.
- Scheduler (APScheduler, cron to saved skills), webhooks, spend cap, model fallback chain and the RAG store
  all exist and are reused.
- Metrics and token counts are in memory and reset on restart.
- Python 3.11, Docker multi-stage build, Terraform-managed infra with state in GCS.

## 4. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Fixed pipeline in code; a specialist agent per stage; React dashboard built into the Docker image | Predictable where money and contracts are involved; adds a Node build stage |
| B | Same pipeline, dashboard stays plain HTML/JS | No build step, but a board and a graph view get painful |
| C | Supervisor agent decides who acts (LangGraph) | Most flexible, hardest to test; a wrong turn on a contract is expensive. May be added later *inside* a stage |

## 5. Design

### 5.1 Workspace
Every row carries `workspace = 'kushestates'`. Shelby-level data (global notes, public docs, scheduler) stays
where it is. Tools and routes take the workspace from the session and every query filters on it; there is no
cross-workspace query. The vault (5.6) lives at `data/workspaces/kushestates/vault/`. A second company later is
a new workspace value and a vault folder.

### 5.2 Deals
A `deals` row, with a `version` column checked on every update (`UPDATE ... WHERE id = :id AND version = :v`)
so a stale write is rejected rather than overwriting, even across two instances. Fields: address, state, owner contact, stage,
numbers (asking, ARV, repairs, comps, MAO, assignment fee, buyer price), `history[]` (every stage change and
approval), links to its knowledge-graph note, its tasks and its documents.

**Stages** (from the KushEstates Handbook's transaction workflow): `lead → analysis → offer → contract (PSA)
→ open_title → marketing → showings → assignment (AOC) → title_clearance → closing → post_close`, plus `dead`
with a reason, which feeds the knowledge graph. `lead` starts when Kushaan adds a property he found and
captures the seller details from the discovery call. Each deal also has an **exit type**, `assignment` or
`double_close`, which changes the documents and the cash needed. Deal review metrics (days lead → contract,
days contract → closing, marketing source, profit, issues) are computed from the stage history.

**Deal analysis (the Handbook's rules, configurable per workspace):**
- **ARV:** computed two ways, the sold-comps average and average $/sqft × subject sqft, and the **lower** is
  used. Comp rules: 0.25 to 0.5 mi, 3 to 6 months, size within ±10%, no cherry-picked outliers.
- **MAO (the most the end buyer can pay)** = 0.70 × ARV − repairs for flips (0.80 for rentals; the percentage
  is a per-buyer-type setting). **Maximum contract price with the seller** = MAO − your assignment fee.
- **Repairs:** a $/sqft screen (light $10 to 20, medium $25 to 35, heavy $40 to 60+) plus a 10% buffer, and
  3 to 5% of ARV for closing and holding when stress-testing.
- **Output:** buyer profit, assignment fee and the margin, each with its inputs, and a flag when a proposed
  buyer price is above MAO. Comps and ARV come from what Kushaan pastes (address, links, screenshots; the app
  already reads images). The data source is a swappable provider; the Handbook names PropStream and
  BatchLeads as paid options for owner info, comps and skip tracing, to evaluate in a later phase.

### 5.3 Agents and orchestrator
- **Orchestrator:** a plain Python state machine. `advance(deal)` picks the agent for the deal's stage, runs
  it, stores its structured output (Pydantic) on the deal, creates an **approval item**, and moves the stage
  only when Kushaan approves.
- **Agent definition** (file per agent): name, role prompt, model, allowed tools, stage. Each runs the existing
  `ShelbyAgent` loop with a role-scoped tool set, reusing the existing tool-permission mechanism.
- **Agents:** Acquisitions (discovery-call scripts by seller type, objection handling, call summaries, deal
  analysis, the offer), Documents (PSA and AOC field fill, the open-title email, the title or attorney
  package, closing checklist), Marketing (deal sheet and listing copy), Buyers (proof-of-funds requests, reply
  drafts that protect the margin), Librarian (feeds the knowledge graph).
- **Phase 1 agents have no outbound tools at all.** Sending is added later as separate, approval-gated tools.

### 5.4 Approvals and audit
Every agent output that is meant to leave the system, or to move a deal forward, is an approval item:
draft, target, deal, agent, status (`pending/approved/edited/rejected`), who and when. Approved edits are
kept next to the original so the Librarian can learn from the corrections.

### 5.5 Tasks and automations
- A **task** has title, deal (optional), assignee (`kushaan` or an agent), due date, status, source. The
  orchestrator creates the next task on every stage change; Kushaan can add his own.
- **Automations** reuse the scheduler: listed in the dashboard with next run, run-now, pause/delete, and
  last result. Webhooks get the same treatment.

### 5.6 Knowledge graph (Obsidian-compatible)
- A vault of markdown files at `workspaces/kushestates/vault/` with folders `owners/ properties/ buyers/
  comps/ attorneys/ deals/ playbook/`, YAML frontmatter, and `[[wikilinks]]`.
- **Growth:** documents and deal outcomes go through the Librarian, which extracts entities and relations and
  creates or updates notes. It only **appends** sections tagged with their source; it never rewrites text
  Kushaan edited.
- **Dashboard:** a graph view (nodes and links, filter by type) and a note viewer/editor.
- **Obsidian:** the vault is plain files, so a "download vault" export and a documented `gcloud storage rsync`
  command let him open it in Obsidian.
- Agents read the graph (and the existing search) for context: past comps in the area, how this buyer behaved.
- The graph is also searchable through the existing retrieval, in a separate workspace-visible collection so
  it can never surface in public chat.

### 5.7 Usage, models and memory
- **Usage ledger:** an insert-only `usage_ledger` table: time, agent, deal, model, input/output/cache tokens, cost. This
  replaces the in-memory counters for history; the dashboard charts spend by day, agent and deal.
- **Models:** a settings file edited in the dashboard: default model, per-agent model, fallback chain,
  daily spend cap. The code's current env defaults remain the fallback.
- **Memory:** Shelby-level notes (existing) and workspace memory (rules, preferences, market notes), both
  viewable and editable in the dashboard.

### 5.8 Dashboard
React + TypeScript + Vite + Tailwind, built in a Node stage of the Dockerfile and served by FastAPI.
Owner-only (existing role guard). Navigation: **Overview · Deals (board) · Tasks · Approvals · Agents ·
Knowledge · Automations · Usage & Models · Memory · Settings**, with an "Ask Shelby" chat drawer on every
page. Logged-out visitors get the current public chat unchanged.

### 5.9 Storage
- **PostgreSQL 16** for deals, tasks, approvals, settings, agent definitions and the usage ledger. Access goes
  through SQLAlchemy 2 (already installed) with `psycopg` 3 as the driver, and **Alembic** migrations that run at
  deploy time. Nested data (numbers, comps, history, checks) is stored as `JSONB` columns; fields we filter or
  sort on (stage, status, assignee, workspace, timestamps) are real columns.
- **Local and tests:** a `docker-compose.yml` Postgres container; tests use a dedicated test database and
  truncate between tests.
- **Production:** Cloud SQL for PostgreSQL, added to Terraform (smallest instance, password in Secret Manager,
  Cloud Run connects through the Cloud SQL connection). The `terraform apply` that creates it costs money and
  needs the owner's explicit go-ahead.
- **Files stay files** for the markdown vault (Obsidian) and the existing Shelby-level JSON stores.

### 5.10 Compliance (designed in now, enforced when the features arrive)
- **Calls/texts (later):** AI-placed calls count as automated calls under US rules. The call tool needs recorded
  consent status, a do-not-call check, a recording-consent rule per state, disclosure text and the approval
  gate, and stays off until those exist.
- **Contracts:** the operating state is **New Jersey**. The Handbook's NJ notes (3-business-day attorney
  review, non-assignable broker forms, CO and municipal rules, realty transfer fee, flood and lead-paint
  disclosures) become checklist items on each deal. Each deal still carries a state field. The contract
  template must be attorney-approved (open item, section 10); Shelby only fills fields, and an attorney reviews
  before anything is signed. Handbook text is operating guidance, not legal advice.
- **Platforms:** listing and messaging automation must follow each platform's terms. Phase 1 drafts text only.

### 5.11 Seed knowledge and house rules (from the KushEstates Handbook)
The Handbook (19 pages, 2025 master edition) is the founding document of the workspace.
- **Ingested first,** through the existing ingest pipeline, as an **owner-only** workspace document. It
  contains Kushaan's phone and email, so it must never be visible to public or viewer search.
- **The Librarian turns it into the first vault notes** under `playbook/`: glossary (PSA, AOC, EMD, ARV, MAO,
  CTC, HUD/CD, POF), clause explanations, buyer-type profiles (cash, hard money, private, DSCR,
  conventional, FHA, VA), the title and closing workflow, negotiation approaches by seller type, red flags,
  and the NJ essentials.
- **Reusable templates** it contains are stored as editable templates: the open-title email, listing line,
  email footer disclosure, proof-of-funds request, deal sheet fields and the pre-closing document checklist.
- **House rules as hard checks** on agent output before it reaches the approval queue:
  1. Marketing output must contain the disclosure that KushEstates holds equitable interest and that the
     property is sold as-is, and must offer the *contract*, not the property.
  2. No full address in outbound marketing until a buyer's proof of funds is verified.
  3. Nothing may state or imply ownership, and no unlicensed-brokerage or Fair Housing violations (protected
     class language).
  4. A figure above MAO, a missing "and/or assigns" clause, or a missing attorney-review step is flagged.
  A failed check blocks the approve button until it is fixed or explicitly overridden with a reason.
- **Known inconsistency in the source:** the Handbook's contract-flow example (seller $200k, buyer $210k,
  ARV $320k, repairs $25k) has the buyer above its own MAO of $199k. The analysis therefore shows the margin
  under the configured percentage, not a pass or fail on the rule alone. Kushaan decides what is right.

### 5.12 Integrations (owner's list: web search, Gmail, Facebook, Instagram, Twilio calls)
Each integration is a **tool** an agent may be given. Reading is allowed to agents; anything that sends,
posts or calls is a separate tool that only *creates an approval item*, and the send happens when the owner
approves. Credentials live in Secret Manager (production) and `.env` (local), never in the database.

| Integration | What agents do with it | Notes and limits |
|---|---|---|
| **Web search** | Read-only research (market stats, county records, buyer names) | Already built (Tavily `web_search`). Added to the estates agents' safe tools in phase 1. |
| **Gmail** | Read replies; draft email; send after approval (open-title email, attorney package, buyer replies) | Gmail API with OAuth for the business mailbox (deals.kushestates@gmail.com). Needs a Google Cloud OAuth client and consent screen; sending scope is added only in phase 6. |
| **Facebook** | Draft and publish Page posts after approval | Graph API for a Facebook **Page**. **Marketplace has no public posting API**: the listing text is drafted and the owner posts it by hand. |
| **Instagram** | Draft and publish posts after approval | Graph API content publishing for an Instagram **professional account** linked to the Page; the Meta app needs review before it can post. |
| **Twilio** | Place calls and send texts after approval, log the result and transcript | Programmable Voice; the call mode (see below) is an owner decision before phase 7. Needs a Twilio account, a number, and registration (SMS needs A2P 10DLC; voice needs caller-ID/SHAKEN-STIR registration). |

**Twilio calls (owner's decision): AI voice.** Shelby speaks to the seller itself, using an **ElevenLabs** voice
(already integrated for the web chat) over a **Twilio** number, with the call audio streamed between Twilio, the
speech-to-text, Claude and ElevenLabs. The owner supplies the **calling list after taking each customer's
consent**. Because an AI-generated voice counts as an artificial voice under the US Telephone Consumer
Protection Act, the call tool enforces the following itself rather than trusting the list:
- A number can only be called if it is on the imported consent list, with the consent date, source and channel
  stored per contact. A number not on the list, or whose consent is withdrawn, is refused.
- Every number is checked against the national and state do-not-call lists before a call is approved.
- The call opens by saying it is an AI assistant calling on behalf of KushEstates, and states that the call may
  be recorded; any request to stop ends the call and marks the contact as opted out.
- Every call is an approval item first (script, number, time), and the transcript, recording link and summary
  are stored on the deal afterwards.
- Calls only during permitted hours for the contact's time zone.

## 6. Phases (each is a separate plan and release)

0. **Foundation:** workspace paths, storage interface, ledger, settings, dashboard shell with login and
   navigation, Dockerfile Node stage.
1. **Deals and Acquisitions:** deal board, tasks, approvals, orchestrator, Acquisitions agent (scripts,
   summaries, analysis), the Handbook ingested as an owner-only workspace document, and the house-rule checks.
2. **Usage, models, memory, automations screens.**
3. **Knowledge graph:** vault, Librarian, graph view, Obsidian export.
4. **Documents agent:** assignment contract fill, attorney package (draft only).
5. **Marketing and Buyers agents** (drafts only).
6. **Outbound:** approval-gated sending to attorneys, then listings.
7. **Calls:** Twilio number plus ElevenLabs AI voice, consent-list import, do-not-call check, approval-gated, logged.

## 7. Testing
Backend: unit tests for the orchestrator transitions, atomic writes and version conflict, workspace isolation
(a viewer or public request can never read KushEstates data or vault notes), the approval gate (no stage moves
or outbound tool runs without approval), margin math, and the ledger. Frontend: component tests for the board
and approvals, plus one end-to-end walk of a deal from found to attorney with the model mocked. Agent quality
goes through the existing eval harness with a small set of real past deals.

## 8. Decisions I made (please check)
- The pipeline follows the Handbook's 12-step workflow, and the margin math follows its formulas (MAO is the
  buyer's maximum; the seller ceiling is MAO minus your fee). The 70% and 80% rates are per-buyer-type settings.
- PostgreSQL (owner's decision) instead of files; Cloud SQL in production, a Docker container locally; Alembic
  for migrations.
- Integrations (5.12) arrive in phases 6 and 7 as approval-gated tools, but the account setup starts now.
- Documents agent also owns the attorney package; Buyers is its own agent (your list gave agent 2 both
  contracts and buyer talks, which I read as one role covering two jobs).
- React/Vite/Tailwind for the dashboard.
- Phase order above.

## 9. Left to the builder
Component library and graph-drawing library choice, exact file layouts and JSON schemas, how the Librarian
chunks and prompts, the export mechanics for Obsidian, and the visual design of each screen.

## 10. Open items for the owner (needed before phase 4, not before phases 0 and 1)
- Do you have attorney-approved PSA and AOC templates, and who is the NJ attorney or title company the
  attorney package goes to?
- Which comps source will you use at first: pasted Zillow screenshots, or a paid tool such as PropStream?
- Are the Handbook's 70% (flips) and 80% (rentals) the rates you want as defaults, and what is your usual
  target assignment fee?
