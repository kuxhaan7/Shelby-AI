# Shelby: Project Status and Engineering Log

A living record of what Shelby is, how it was built, and the problems solved along the way.

Last updated: 2026-11-28.

Shelby is a production AI agent built on the Claude API It runs as one deployed service that exposes a web chat interface, backed by tool use, voice, and incoming webhooks. The package is about 1908 lines of Python.

## The story

Shelby did not begin as an AI project. It started as an empty configuration repository: a pile of runtime files and scaffolding with no product inside. The goal was fixed early and never changed, to build a real agent with tool use, a FastAPI backend, and LangChain evaluations, ready to pitch for an FDE role.

It grew in deliberate phases, and each phase had to earn its place by making Shelby more useful on a real task rather than adding features for their own sake.

1. Foundation. Strip the old runtime and build a working Python agent with Claude tool use and a FastAPI server.
2. Proof. Add a LangChain LLM-as-judge evaluation suite and iterate until the scores held.
3. Reach. Add voice input and output with ElevenLabs to the web chat.
4. Autonomy. Add live web search, self-writing memory, and a skill system Shelby can extend at runtime.
5. Reliability. Add a model fallback chain and a heartbeat scheduler.
6. Showcase. Ship a public web interface so anyone can try Shelby live, and keep this document as the single source of truth.

## Milestones

| Area | Milestone | Outcome |
|------|-----------|---------|
| Foundation | Empty repo becomes a real Python agent | Old runtime removed, agent loop running |
| Foundation | Tool use and FastAPI shipped | Core stack working end to end |
| Proof | LangChain evaluations pass | LLM-as-judge harness green |
| Reach | Deployed to Railway | Public service running |
| Reach | Voice input and output | Replies match the input format |
| Reach | Vision | Paste, drop, or upload an image in the web chat and Shelby sees it |
| Autonomy | Web search through Tavily | Answers use live data |
| Autonomy | Self-writing memory and dynamic skills | Shelby learns and remembers |
| Reliability | Model fallback chain | Survives rate limits and outages |
| Reliability | Heartbeat | A background heartbeat in the log |
| Showcase | Public web chat interface | Anyone can try it live |
| File delivery | File sending to the web UI | Delivers generated files safely |
| Evaluation | LangSmith experiment | Faithfulness 1.00, relevance 1.00, conciseness 0.91 |
| Automation | Incoming webhooks | External events (a file landing, a GitHub push) trigger a saved skill automatically |
| Interface | Minimalist redesign | Clean light and dark themes, mobile responsive |
| Interface | Admin panel | One view of memory, skills, and webhooks |

## Engineering problems solved

The real work was in the debugging. Each of these was hit and fixed.

| Problem | Cause | Fix |
|---------|-------|-----|
| `langchain.evaluation` not found | LangChain 1.x removed the module | Rewrote the evaluators using LCEL (`prompt \| model \| parser`) |
| Eval schema read `{score}` as a variable | Single braces are template placeholders | Escaped them to `{{...}}` in the schema string |
| Chunk-size assertion failed | The final chunk is shorter than a full chunk | Assert the tail is at most the chunk size, not exactly equal |
| Railway build failed | No Dockerfile or Procfile present | Added a multi-stage Dockerfile |
| Image grew to 3.1 GB | A heavy dependency pulled in PyTorch | Removed it and used a slim multi-stage build |
| ElevenLabs returned payment required | The default voice needs a paid plan | Switched to a free-tier voice |
| Shelby kept asking for API keys | The prompt did not know its own environment | Told the prompt which keys are already configured |
| The start command broke on Railway | Railway does not expand `$PORT` in the raw command | Wrapped it in a shell so the variable expands |
| Fabricated results on real files | The data skills silently ran a synthetic demo and narrated fake findings for a real file | Built a real single-table loop, made every skill take the actual file path, and added a rule that forbids passing synthetic output off as real |
| Evaluations: answers ignored the context | The aggressive prompt made Shelby answer from its own knowledge instead of the provided context | Added a context-grounding rule so a provided context block becomes the single source of truth |
| Evaluations: relevance judge was context-blind | The judge only saw the question and answer, so it second-guessed correct answers | Made the relevance judge context-aware, scoring completeness only against what the context supports |

## Tech stack

| Layer | Technology |
|-------|------------|
| Model | Claude (Anthropic SDK), with a fallback chain |
| Agent | Custom tool-use loop with function calling |
| API | FastAPI and uvicorn, with server-sent event streaming |
| Validation | Pydantic v2 |
| Evaluation | LangChain LCEL judges and LangSmith experiments |
| Deployment | Railway, multi-stage Docker |
| Voice | ElevenLabs for speech to text and text to speech |
| Search | Tavily |
| Memory | JSON key-value store for structured facts |
| Skills | Dynamic Python skill registry |
| Scheduling | APScheduler for the heartbeat |
| Web UI | Vanilla HTML, CSS, and JavaScript, light and dark themes |

## Architecture

```
FastAPI service (uvicorn)
  Web chat UI        GET /
  REST API           /chat, /chat/stream, /webhooks, /health
  Scheduler          heartbeat

  ShelbyAgent (core loop)
    Model fallback chain
    Tool-use loop (Claude function calling)
    9 tools: web search, memory, skills,
              calculator, clock, and file delivery
```

## Features

| # | Capability | Location |
|---|-----------|----------|
| 1 | Tool use, 9 tools through Claude function calling | `shelby/tools/` |
| 3 | FastAPI server, REST and streaming | `shelby/api/main.py` |
| 4 | LangChain and LangSmith evaluations | `shelby/evals/` |
| 5 | Web chat interface | `shelby/api/static/index.html` |
| 7 | Voice output with ElevenLabs | `shelby/tools/voice.py` |
| 8 | Voice input with ElevenLabs | `shelby/tools/voice.py` |
| 8b | Vision, images in the web chat | `shelby/api/static/index.html` |
| 9 | Persistent structured memory | `shelby/memory/notes.py` |
| 10 | Dynamic skills at runtime | `shelby/skills/registry.py` |
| 11 | Live web search with Tavily | `shelby/tools/web.py` |
| 12 | Model fallback on transient errors | `shelby/agent.py` |
| 14 | Heartbeat | `shelby/scheduler.py` |
| 18 | Persistent state for volumes | `shelby/paths.py` |
| 20 | Incoming webhooks, external events trigger a saved skill | `shelby/webhooks/` |
| 22 | Admin panel | `/admin/overview` in `shelby/api/main.py` |

## Evaluation results

Shelby's answers are scored by a LangChain LCEL judge on faithfulness (no claims beyond the context), relevance (answers the question given the context), and conciseness. The suite runs against real Claude calls and is traced as a LangSmith experiment (`shelby-qa-a12b89b9`).

| Question | Faithfulness | Relevance | Conciseness |
|----------|:------------:|:---------:|:-----------:|
| What is Shelby? | 1.00 | 1.00 | 0.85 |
| How does Shelby remember things across sessions? | 1.00 | 1.00 | 0.90 |
| What tools can Shelby use? | 1.00 | 1.00 | 1.00 |
| What API does Shelby expose? | 1.00 | 1.00 | 0.90 |

Every example passes the gate (faithfulness and relevance at 1.00, conciseness averaging 0.91), and the results hold across repeated runs. The structural tests stay green. The raw export and a summary are committed under `evals_results/` and `docs/EVAL_RESULTS.md`.

Run it as a LangSmith experiment (needs network access to `api.smith.langchain.com`):

```bash
export LANGSMITH_TRACING=true LANGSMITH_API_KEY=... LANGSMITH_PROJECT=Shelby
export ANTHROPIC_API_KEY=...
python -m shelby.evals.langsmith_run
```

## Admin panel

The web UI's Admin button opens a single view of everything Shelby has persisted: structured memory, learned skills, and webhooks. It reads from the same stores covered above, nothing new to maintain, just one place to see all of it instead of asking Shelby piece by piece.

## Deployment

Shelby runs on Railway from a pinned multi-stage Dockerfile. The FastAPI service serves the web interface and the API.

All writable state (memory, learned skills, and webhooks) lives under `SHELBY_DATA_DIR`. Mounting a Railway volume there keeps it across redeploys. Without a volume, state lasts for the life of the container.

Secrets are set as Railway environment variables and never committed:

| Variable | Purpose |
|----------|---------|
| `ANTHROPIC_API_KEY` | Claude API |
| `ELEVENLABS_API_KEY` | Voice input and output |
| `TAVILY_API_KEY` | Web search |
| `SHELBY_DATA_DIR` | Base directory for persistent state, set to the volume mount |
| `LANGSMITH_*` | LangSmith tracing and experiments (optional) |

## Repository layout

```
shelby/
  agent.py         the agent loop and model fallback
  prompts.py       the system prompt
  history.py       keeps long conversations inside the token budget
  tools/           9 model tools (one module per group), the dispatcher, and voice.py (ElevenLabs STT/TTS for the web UI)
  scheduler.py     heartbeat
  api/             FastAPI: main.py, models.py, static/index.html
  memory/          structured key-value store
  skills/          dynamic skill registry
  webhooks/        incoming webhook registry
  evals/           LangChain and LangSmith evaluations
evals_results/     saved evaluation runs
tests/             tool and eval tests
```

## KushEstates, phases 0 and 1 (2026-11-28)

Shipped: a real-estate wholesaling workspace inside Shelby. It is optional (needs `SHELBY_DATABASE_URL`; without it the `/estates` routes answer 503 and every pre-existing test passes with no database).

- Postgres with Alembic migrations; deals, tasks, approvals, a cost ledger and settings.
- Deal analysis (ARV from comps, repairs, MAO, seller ceiling, stress test) and the Handbook house rules, run as checks on every agent draft.
- An Acquisitions agent behind an approval-gated orchestrator. Drafts (`call_script`, `call_summary`, `deal_analysis`, `offer`) wait as pending approvals; only an approval moves a deal's stage, a failed check blocks approval unless the owner gives an override reason, and every move is recorded in the deal history.
- An owner-only `/estates/*` API (deals, tasks, approvals, overview, agents, settings) and a React dashboard in `web/`, built in the Docker image and served at `/` to the owner only. The Handbook is not ingested yet; once ingested it is an owner-only document (see the README).
- An end-to-end test walks a deal from lead to contract over HTTP.

Deliberately not there: no outbound actions of any kind. Nothing is sent, and there is no Gmail, Facebook, Instagram or Twilio integration yet. The production database is the optional Cloud SQL Terraform task; until it is applied, KushEstates runs against a local Postgres.

## Follow-ups

- Add the LangSmith evaluation screenshot to the README.
- Rotate any API keys or tokens that were shared in plaintext during development.
- When the Handbook is ingested, its owner-only chunks land in `data/qdrant`, which ships in the Docker image (owner-only in search, but readable by anyone who can pull the image).
