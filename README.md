# Shelby

Shelby is a production AI agent built on the Claude API. It runs as a single deployed service that exposes a web chat interface, backed by tool use, persistent memory, and a LangChain evaluation suite, deployed on Google Cloud Platform.

Live demo: https://shelby-default-xa3v4wt7na-uc.a.run.app
Author: [Kushaan Kaushik](https://github.com/kuxhaan7) ([LinkedIn](https://linkedin.com/in/kushaankaushik))

## What it does

Shelby holds a conversation, searches the live web, remembers facts across sessions, writes and runs its own Python skills, speaks and listens, sees images you paste or upload, and can be triggered by incoming webhooks so an outside event runs one of its skills automatically.

## Evaluation results

Quality is measured, not assumed. A LangChain LLM-as-judge suite scores Shelby's answers on faithfulness (no claims beyond the given context), relevance, and conciseness. Runs are traced and scored as a LangSmith experiment.

| Question | Faithfulness | Relevance | Conciseness |
|----------|:------------:|:---------:|:-----------:|
| What is Shelby? | 1.00 | 1.00 | 0.85 |
| How does Shelby remember things across sessions? | 1.00 | 1.00 | 0.90 |
| What tools can Shelby use? | 1.00 | 1.00 | 1.00 |
| What API does Shelby expose? | 1.00 | 1.00 | 0.90 |

Every example passes the gate (faithfulness and relevance at 1.00, conciseness averaging 0.91), and the results stay stable across repeated runs. The raw LangSmith export and a summary live in `evals_results/` and `docs/EVAL_RESULTS.md`.

## Features

| Capability | Detail |
|-----------|--------|
| Tool use | 19 tools driven by Claude function calling, each gated by role |
| Data-quality loop | Upload a CSV and Shelby inspects, repairs and scores it. A LangGraph pipeline quarantines rows it would otherwise have to invent values for, so the score is earned. The built-in demo (a broken CRM export and ERP export that must join) goes from 76 to 100 with 29 orphaned orders quarantined |
| Schema drift | Flags added, removed or retyped columns on a file that arrives repeatedly |
| Persistent memory | Structured facts about the user, kept across sessions |
| Web search | Live results through Tavily |
| Dynamic skills | Shelby writes and runs new Python skills at runtime |
| Scheduled jobs | Run a saved skill on a cron schedule (UTC) through APScheduler; jobs survive restarts and results go to the owner on Telegram |
| Voice | Speech to text and text to speech with ElevenLabs |
| Vision | Upload, paste, or drop an image and Shelby looks at it, in the web chat |
| Webhooks | External events (a new file, a GitHub push) trigger a saved skill automatically |
| Admin panel | One view of memory, skills, and webhooks |
| Model fallback | Falls back across models on rate limits and outages |
| Interface | Public web chat (no tools, no memory) and a REST API in one process |
| Telegram | The owner's private bot with the full agent: tools, memory, skills, voice notes, photos, files |

## Quick start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Set your Claude API key (a .env file in this folder is read automatically)
echo "ANTHROPIC_API_KEY=sk-ant-..." >> .env

# 3. Run the server, then open http://localhost:8000
uvicorn shelby.api.main:app --reload

# 4. Run the tests, and the evaluations (needs LANGSMITH_API_KEY)
python -m pytest
python -m shelby.evals.langsmith_run
```

### Telegram (owner only)

1. Create a bot with [@BotFather](https://t.me/BotFather) and put the token in `.env` as `TELEGRAM_BOT_TOKEN`.
2. Run `python -m shelby.telegram_bot`, message your bot `/id`, and put the number it returns in `.env` as `TELEGRAM_OWNER_ID`.
3. Restart the bot. It now answers only that user ID and ignores everyone else.

Optional keys: `TAVILY_API_KEY` (web search), `ELEVENLABS_API_KEY` (voice), `SHELBY_MODEL` (primary model), `SHELBY_DATA_DIR` (where memory and skills are saved).

Safety and operations settings (all optional):

| Setting | Default | What it does |
|---|---|---|
| `SHELBY_RATE_LIMIT_PER_MIN` | 10 | Chat requests per visitor per minute (the owner is exempt; 0 turns it off) |
| `SHELBY_DAILY_SPEND_CAP_USD` | 5 | Chat stops for the day once model spend reaches this (0 turns it off) |
| `SHELBY_ROUTING` | off | `on` sends short, clearly-found questions to `SHELBY_SMALL_MODEL` (measure with the eval first) |
| `SHELBY_RETRIEVAL_CACHE` | 256 | How many recent searches to remember (0 turns it off) |
| `SHELBY_MCP` | off | `on` connects the owner agent to the MCP servers in `shelby/mcp_servers/servers.json` (read-only HR policies and Jira tickets, sample data). Each tool needs the permission named there |
| `SHELBY_TASKS_FILE`, `SHELBY_SCHEMA_BASELINES_FILE`, `SHELBY_OUTBOX_DIR`, `SHELBY_UPLOADS_DIR` | under `SHELBY_DATA_DIR` | Where scheduled jobs, drift baselines, produced files and uploads are kept |
| `SHELBY_LOG_FORMAT` | text | `json` writes one JSON object per log line; every line carries the request ID |

Limits and counters are kept in memory, so a restart resets them. The owner sees live numbers at `GET /admin/metrics`.

## API

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Server health and registered webhook count |
| POST | `/chat` | Chat with tool use, returns download links for any files Shelby produced |
| POST | `/files` | Owner only: upload a CSV (up to 25 MB) for the data-quality tools |
| GET | `/files/{name}` | Owner only: download a file Shelby produced |
| POST | `/chat/stream` | Streaming chat over server-sent events |
| GET/POST | `/webhooks` | List or register incoming webhooks bound to a skill |
| POST | `/webhooks/{name}` | Trigger a webhook, runs its bound skill in the background |
| DELETE | `/webhooks/{name}` | Remove a webhook |
| GET | `/admin/overview` | Memory, skills, webhooks |

Example chat request:

```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "What time is it, and what is 17 * 23?"}]}'
```

## KushEstates

KushEstates is a company workspace inside Shelby for property wholesaling. It is owner-only: the viewer and anonymous callers are refused on every `/estates/*` route. Every agent output waits in an approval queue for the owner's decision. Phase 1 prepares call scripts, call summaries, deal analysis and offers, and sends nothing: there are no outbound actions yet.

Run it:

```bash
docker compose up -d postgres
export SHELBY_DATABASE_URL=postgresql+psycopg://shelby:shelby@127.0.0.1:5432/shelby
uvicorn shelby.api.main:app
```

Without `SHELBY_DATABASE_URL` the rest of Shelby runs as before and the `/estates` routes answer 503. For the dashboard in development, run `cd web && npm install && npm run dev` (it proxies to localhost:8000). Put the owner token in `web/.env.local` as `VITE_OWNER_TOKEN=...`; it is read in development only and is never bundled into a production build.

Tests: with Postgres up, `pytest tests/KushEstates`; the dashboard tests are `cd web && npm test`.

To ingest the Handbook, put the PDF in `data/docs/owner/` and run `python -m shelby.rag.ingest data/docs`. Files under `owner/` stay owner-only in search. Note: the search index in `data/qdrant` is copied into the Docker image, so the Handbook's owner-only chunks are baked into the image at ingest time; only people who can pull the image can read them, but keep that in mind before ingesting.

## Deployment

Shelby runs on Railway from a multi-stage Dockerfile. The FastAPI service serves the web UI and the API. All writable state (memory, learned skills, webhooks) lives under `SHELBY_DATA_DIR`, so mounting a Railway volume there keeps it across redeploys.

Secrets are set as Railway environment variables and never committed: `ANTHROPIC_API_KEY`, `ELEVENLABS_API_KEY`, `TAVILY_API_KEY`, and optionally the `LANGSMITH_*` variables. See `docs/WEBHOOKS.md` for incoming webhooks.

## Tech

Python, Claude API (tool use), FastAPI, LangChain and LangSmith, Tavily, ElevenLabs, APScheduler, Docker, Railway.

## Screenshots

<img width="1183" height="783" alt="Shelby web interface" src="https://github.com/user-attachments/assets/b653ea86-974a-4eac-8a80-dbd7f1464e6f" />

---

Built by [Kushaan Kaushik](https://github.com/kuxhaan7). [Portfolio](https://kuxhaan7.github.io) · [LinkedIn](https://linkedin.com/in/kushaankaushik)
