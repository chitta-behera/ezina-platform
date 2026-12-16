# Ezina Connect

WhatsApp farmer registration and engagement for Ezina, a buyer-led agricultural sourcing and farmer verification
platform. FastAPI backend, Meta WhatsApp Cloud API for messaging, Anthropic Claude for language understanding,
PostgreSQL (Neon/Supabase, async SQLAlchemy) for all state. The app lives in `ezina-connect/`.

**Always follow `docs/ezina-spec.md`. Read it before making changes.**

The marketing website (www.ezina.ai) is a separate pnpm/Next.js workspace in `ezina-web/`, with its own rules in
`ezina-web/CLAUDE.md` and its spec in `ezina-web/docs/website-spec.md`. The backend rules below don't apply to it.
Current status, known issues, pending work and decisions are in `docs/progress.md`.

Two more modules share the repo and **the same database**: `ezina-core/` (FastAPI: accounts, roles admin / operation /
buyer, buyer onboarding and verification, **the Ops review API for farmers and crops** (`/api/admin/*`), **buyer buying
requests** with their Ops review, expiry job and email outbox, **buyer–farmer matching and price intelligence**
(background jobs, `/internal/*` service API for ezina-connect), port 8001)
and `ezina-console/` (Next.js + TypeScript admin / operations / buyer frontend incl. the Ops review pages
`/ops/farmers`, `/ops/crops`, `/ops/buying-requests` and the buyer's `/buyer/requests`, port 3001, proxies `/api` to ezina-core). Each has its own `CLAUDE.md` and `README.md`;
the ezina-connect rules below don't apply to them.

**Shared models and migrations.** The SQLAlchemy models, enums, storage backends, file-type sniffing and review field
groups of the farmer/crop domain live in `ezina_domain/` (repo root, installed with `pip install -e .`); ezina-connect
re-exports them (`app/models`, `app/enums`, `app/database`, `services/storage_service`, `services/file_types`), so
import paths inside ezina-connect are unchanged. **ezina-core owns every migration** (`ezina-core/migrations/`,
version table `alembic_version_core`), ezina-connect's tables included; ezina-connect has no Alembic setup. A schema
change to a farmer/crop table: change the model in `ezina_domain/models/`, then add an inspector-guarded migration in
ezina-core.

## Architecture rules (do not break)

- **Python owns the workflow.** Routing by farmer status (`app/workflows/routing.py`) and the step order of the two
  flows (`farmer_flow.py`, `crop_flow.py`) are deterministic Python. The current step is derived from the answers.
- **Claude is used only for free text at the main menu** of an approved farmer: it returns an intent and a short
  answer. It never writes to the database, never changes state, and never decides that anything is approved or
  verified. One tool (`record_interpretation`), used only to get structured output. The registration flows never call
  Claude.
- **Python validates every answer** (`workflows/validators.py`, `units.py`) and checks every Claude reply
  (`workflows/reply_guard.py`) before sending; on failure use a templated message (`workflows/messages.py`).
- **Never auto-approve.** Only Ops users (roles admin / operation, signed in to ezina-console) approve, reject or
  request info, for farmers and for crops, through ezina-core's `/api/admin/.../review`. ezina-connect has no review
  endpoint. The decision's WhatsApp message is sent by ezina-connect's `services/review_notifier.py` from the
  `review_notifications` outbox table that ezina-core writes in the decision's transaction; never send it any other
  way. Message texts, buttons and templates for decisions live in that notifier. The same notifier sends buyer-match
  messages from `farmer_match_notifications` (re-checking the crop first); the farmer's Interested / Not interested
  button is relayed to ezina-core's internal API (`services/core_client.py`, `CORE_INTERNAL_TOKEN`), which owns the
  match state. ezina-connect never decides a match.
- **Crop registration only for approved farmers**, checked on the server for every crop action
  (`routing.can_register_crops`, `crop_service.submit_new`).
- **Buyers see only approved, not deleted crops of approved farmers**: always read them through
  `ezina_domain.queries.buyer_visible_crops()` (re-exported as `crop_service.buyer_visible_crops()`), never with a
  hand-written query.
- **No personal data is stored before consent.** The farmer record is created on consent; answers live in
  `conversation_sessions.answers` until Submit.
- **No LangChain / LangGraph / agent frameworks, no message brokers or extra microservices.**
- Farmer status (`in_progress`, `pending_review`, `needs_info`, `approved`, `rejected`) and crop status are fields on
  the records, not conversation steps.
- Farmer Registration asks for the farmer's **address** (one typed question, or a WhatsApp location pin), never where
  they farm. A crop field's location comes only from the WhatsApp location pin in Crop Registration. Never ask farmers
  to type GPS coordinates.
- Language `en` is set, never asked. `farmers.country` is derived from the phone number's calling code
  (`workflows/phone_country.py`), never asked. **Country facts live only in `ezina_domain/config/countries.yaml`**
  (read through `ezina_domain.countries`): currency, time zone, phone, buyer tax ID, and the farmer registration
  settings (address example, organisation options, bag size) and **the farmer IDs each country accepts**
  (`id_documents`: display name, reader, name labels; several → the farmer chooses first, one → asked directly). Zambia (`ZM`, +260) is the pilot
  and the default. The ID asked for is always that of the number's own country (+260 NRC, +254 National ID, +267
  Omang, +91 Aadhaar); a country without `id_documents` gets the generic photo ID and a log warning. Numbers from
  countries without farmer settings keep the Kenyan *wording* (`farmer_fallback: KE`), never the Kenyan ID. ID
  messages are built from `messages.ID_TEXTS` keys + those names. Never hard-code a country or an ID name.
- The ID name check never depends on a card layout: Layer 1 matches the farmer's name tokens against all the OCR
  text (`name_match.token_match`); Layer 2 reads the printed name (countries.yaml `name_labels`, then the
  ezina_id_verify reader) when it can. OCR text lives only in memory for the turn: never stored or logged.
- Upload types are read from the file's bytes (`services/file_types.py`), never from WhatsApp's mime_type or the file
  name. Ops see files through the signed links of ezina-core's admin API, in ezina-console (the old `/ops` page and
  `api/admin.py` / `api/files.py` were removed from ezina-connect).
- The request-info field groups (`farmer_flow.GROUPS`, `crop_flow.GROUPS`) must keep the same keys as
  `ezina_domain/review_fields.py` (a test checks it): ezina-core validates requests against those labels.
- Replies are written to the outbox (`messages.status = queued`) in the same transaction as the state change and
  sent after commit. Do not send WhatsApp messages from inside business logic directly.

## Commands (run from `ezina-connect/`, venv at `../.venv`)

```bash
# setup
python -m venv ../.venv && ../.venv/Scripts/pip install -r ../requirements.txt   # Windows venv path
# run
../.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
# tests (mocked Meta + Claude, temp SQLite; no credentials needed)
../.venv/Scripts/python -m pytest -q
# migrations: run from ezina-core/ (it owns them all)
cd ../ezina-core && ../.venv/bin/python -m alembic upgrade head
```

Remote testing: `ngrok http 8000`, set the Meta webhook to `https://<tunnel>/webhook` (see `README.md`).
Beware shell variables `ANTHROPIC_BASE_URL` / `ANTHROPIC_API_KEY`: environment variables override `.env`.

## Conventions

- Layout: `app/api` (routers, auth deps) · `app/services` (I/O and orchestration) · `app/workflows` (pure,
  deterministic logic) · `app/models` (re-exports `ezina_domain.models`) · `app/schemas` (Pydantic) · `app/prompts` ·
  `tests/`.
- Everything is `async` (SQLAlchemy 2.x async, httpx, Anthropic async client). Python 3.12, type hints, Pydantic v2.
- Logging: stdlib `logging` with `logging.getLogger("ezina.<area>")`, structured fields via `extra=`.
  Mask phone numbers with `mask_phone()`; never log tokens, keys or message bodies containing personal data.
- No secrets in code or git. All config via `app/config.py` (pydantic-settings); document new variables in
  `.env.example` with placeholders only.
- Use `Edit`-style small changes; keep new workflow logic in `app/workflows` and cover it with tests.
- Tests: pytest + pytest-asyncio, scripted `FakeClaude` and `httpx.MockTransport` (see `tests/conftest.py`).
  Add or update tests with every behaviour change; the full suite must pass.
- Questions show only their own answer options; optional steps (registration number, certificate, ID, selfie, field
  location, variety) add Skip. No Back / Cancel buttons on questions: Cancel is a button only on the Review step
  (Submit / Edit / Cancel, then a Yes, cancel / No, go back confirmation). Typed *back*, *cancel* and *menu* still
  work; they are mentioned once, in the welcome (`messages.TYPED_NAV_HINT`), never in the questions. Unexpected input asks the current question again; never skip a step.
- Migrations (in ezina-core): 0001 builds the baseline with `create_all` from the models, so every later migration must
  check before it changes anything (inspector-guarded) and must run safely on a database that already has rows.
- Tests that need an Ops decision use `env.decide(entity, id, action, ...)` in `tests/conftest.py`: it writes what
  ezina-core writes (status, `review_actions`, `review_notifications`) and runs one notifier pass.

## After every task

**After completing any task, update `docs/progress.md`** (phases, what works, known issues, pending tasks, decisions).
