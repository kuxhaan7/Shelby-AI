# KushEstates: seller calling list (design)

Date: 2026-11-30 · Status: approved by the owner ("implement it now"), built 2026-11-30 · Owner: Kushaan

## Intent
Finding a property starts with a seller who agrees to be in KushEstates. The owner wants a **Sellers** page: a
calling list of consenting sellers, with two ways to reach each one, so outreach starts before any deal exists.
The owner said every seller who agrees to be listed also agrees to be called by an AI voice.

## Goals
1. A Sellers page in the dashboard: property address, seller phone, date of last contact, and two buttons per row.
2. **I'll call** works now: it opens the device's dialer, then lets the owner log how the call went.
3. **Shelby calls** is visible but disabled until the Twilio, ElevenLabs and compliance pieces exist (spec phase 7).
4. Consent is recorded per seller, so a later calling tool can enforce it rather than trust the list.
5. The chat model chain becomes Sonnet 5.5, then Sonnet 4.6, then Haiku 5.5, then Haiku 4.5.

## Non-goals
- Placing any AI call, Twilio setup, speech loop, do-not-call lookups. Those are phase 7.
- Deleting data on opt-out (the seller stays on the list, marked opted out, so they are never called again).

## Anti-goals
- Any call (human or AI) to a seller who opted out or has no consent date.
- Consent that can be set silently: every seller needs a date and a source, and who recorded it.

## Approaches
A) separate `sellers` table, linked to a deal when one is created (chosen).
B) view over lead-stage deals with consent fields on the deal: sellers vanish past lead and consent belongs to a person, not a deal.
C) build the full AI calling automation now: largest piece, blocked on Twilio registration anyway.

## Design
**Data.** A `sellers` table in Postgres, one row per seller and property, the same way deals are stored:
id, workspace, version, `data` JSONB, created and updated times. Fields: `address`, `phone`, `name`,
`consent` (`given_at` date, `source` text, `ai_calls_ok` bool, `recorded_by`), `opted_out_at` (nullable),
`last_contact_at` (nullable), `contacts[]` (time, channel `human`/`ai`, outcome, note), `deal_id` (nullable).
A new Alembic migration adds the table. Version-checked updates, as for deals.

**Rules.** Creating a seller requires a consent date and source. A phone number is stored in E.164 form
(US numbers; invalid numbers are rejected). A seller who opted out cannot be given a new contact entry via the
"Shelby calls" path, and the page shows "Opted out" in place of both buttons.

**API** (owner-only, under `/estates`, same guard as deals): `GET /sellers`, `POST /sellers`,
`PATCH /sellers/{id}`, `POST /sellers/{id}/contacts` (log a call), `POST /sellers/{id}/opt-out`,
`POST /sellers/{id}/to-deal` (creates a lead deal from the seller's address, name and phone, and links it).
No route in this change places a call.

**Page.** New nav item **Sellers** (first in the list). Columns: Property address, Seller number, Last
contact (date, or "never"), and Reach out. The Reach out cell holds **Shelby calls** (disabled, tooltip "Needs
the calling setup", and later gated on consent and opt-out) and **I'll call** (a `tel:` link; after tapping it, a
small prompt logs outcome and note). An Add seller form takes the fields above, with the address box using the
existing address autocomplete. Row actions: Add to pipeline, Opt out.

**Model chain.** `shelby/agent.py` sets the primary default to `claude-sonnet-5-5` and the chain to
`claude-sonnet-5-5`, `claude-sonnet-4-6`, `claude-haiku-5-5`, `claude-haiku-4-5-20251001`. `SHELBY_MODEL` still
overrides the primary. Each id must be in `shelby/llm.py`'s price list; a test asserts every model in the chain is
priced, so spend never records as $0.

## Testing
Store: create, version conflict, opt-out, phone normalisation, consent required. Routes: owner-only (the route
audit test), 422s, to-deal link. Page: renders rows, "I'll call" builds the `tel:` link and logs, disabled
button, opted-out row. Chain test as above.

## Left to the builder
Exact page styling (it reuses the glass theme), the log-a-call prompt layout, phone display format.

## My calls (please check)
- One row per seller and property, not per person.
- Opt-out keeps the row rather than deleting it.
- Shelby calls is shown disabled now, not hidden.
- Sellers is the first nav item.
- Haiku 4.5 is `claude-haiku-4-5` (the id Anthropic lists); the dated `claude-haiku-4-5-20251001` is priced too, in case the API reports it back. Sonnet 4.6 ($3/$15) and Haiku 4.5 ($1/$5) were missing from the price list, so a fallback to either used to record $0.

## Calls made while building
- Call outcomes are a fixed list: reached, no answer, voicemail, call back, not interested, wrong number, and
  "asked not to be called", which also opts the seller out.
- The log-a-call route only records calls the owner placed (`channel` is always `human`); the store accepts `ai`
  for phase 7, and refuses it when the seller has not agreed to AI calls.
- Opt out needs a second click to confirm. An opted-out seller can still be added to the pipeline.
- Consent date cannot be in the future; consent cannot be changed after the seller is added (PATCH refuses it).

## Consent gate and the agent's check tool (2026-12-02)

- The default agent is renamed from "acquisitions" to "dodo". Migration `0007_dodo` renames its row,
  its usage-ledger history, each approval's agent and the owner's per-agent model choice.
- `shelby/KushEstates/outreach.py` is the one place that decides whether a seller may be contacted.
  It refuses for any of: opted out, number reported wrong, an AI call without AI consent, outside
  8am to 9pm Eastern, or two contacts already in the last 24 hours. It reports every reason.
- Calls my judgment made: the Eastern time zone (all KushEstates sellers are in New Jersey) and the
  limit of two contacts per 24 hours. Both are constants at the top of the module.
- It cannot check a do-not-call registry. That stays the owner's job.
- `SellerStore.require_contact` is what a Twilio caller must call immediately before dialing.
- Dodo's one new tool, `check_seller_contact`, is read-only and returns only allowed or the reasons.
  It sends nothing and gives the agent no phone number or name.
