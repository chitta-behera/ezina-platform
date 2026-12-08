# Ezina Connect

WhatsApp farmer registration and engagement for Ezina, a buyer-led agricultural sourcing and farmer verification
platform. FastAPI backend, Meta WhatsApp Cloud API for messaging, Anthropic Claude for language understanding,
PostgreSQL (Neon/Supabase, async SQLAlchemy) for all state. The app lives in `ezina-connect/`.

**Always follow `docs/ezina-spec.md`. Read it before making changes.**

The marketing website (www.ezina.ai) is a separate pnpm/Next.js workspace in `ezina-web/`, with its own rules in
`ezina-web/CLAUDE.md` and its spec in `ezina-web/docs/website-spec.md`. The backend rules below don't apply to it.
Current status, known issues, pending work and decisions are in `docs/progress.md`.

## Architecture rules (do not break)

- **Python owns the workflow.** Routing by farmer status (`app/workflows/routing.py`) and the step order of the two
  flows (`farmer_flow.py`, `crop_flow.py`) are deterministic Python. The current step is derived from the answers.
- **Claude is used only for free text at the main menu** of an approved farmer: it returns an intent and a short
  answer. It never writes to the database, never changes state, and never decides that anything is approved or
  verified. One tool (`record_interpretation`), used only to get structured output. The registration flows never call
  Claude.
- **Python validates every answer** (`workflows/validators.py`, `units.py`) and checks every Claude reply
  (`workflows/reply_guard.py`) before sending; on failure use a templated message (`workflows/messages.py`).
- **Never auto-approve.** Only the admin review endpoints (`ADMIN_API_KEY`) approve, reject or request info, for
  farmers and for crops.
- **Crop registration only for approved farmers**, checked on the server for every crop action
  (`routing.can_register_crops`, `crop_service.submit_new`).
- **Buyers see only approved, not deleted crops of approved farmers**: always read them through
  `crop_service.buyer_visible_crops()`, never with a hand-written query.
- **No personal data is stored before consent.** The farmer record is created on consent; answers live in
  `conversation_sessions.answers` until Submit.
- **No LangChain / LangGraph / agent frameworks, no message brokers or extra microservices.**
- Farmer status (`in_progress`, `pending_review`, `needs_info`, `approved`, `rejected`) and crop status are fields on
  the records, not conversation steps.
- Farmer Registration asks for the farmer's **address** (one typed question, or a WhatsApp location pin), never where
  they farm. A crop field's location comes only from the WhatsApp location pin in Crop Registration. Never ask farmers
  to type GPS coordinates.
- Language `en` is set, never asked. `farmers.country` is derived from the phone number's calling code
  (`workflows/phone_country.py`), never asked. The ID step asks for the Kenyan National ID only.
- Upload types are read from the file's bytes (`services/file_types.py`), never from WhatsApp's mime_type or the file
  name. Ops see files through the signed links of the admin API (`api/files.py`); `/ops` is the minimal review page.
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
# migrations
../.venv/Scripts/python -m alembic upgrade head            # Linux/WSL: ../.venv/bin/python
../.venv/Scripts/python -m alembic revision --autogenerate -m "describe change"   # run against PostgreSQL
../.venv/Scripts/python -m alembic downgrade -1
```

Remote testing: `ngrok http 8000`, set the Meta webhook to `https://<tunnel>/webhook` (see `README.md`).
Beware shell variables `ANTHROPIC_BASE_URL` / `ANTHROPIC_API_KEY`: environment variables override `.env`.

## Conventions

- Layout: `app/api` (routers, auth deps) · `app/services` (I/O and orchestration) · `app/workflows` (pure,
  deterministic logic) · `app/models` (SQLAlchemy) · `app/schemas` (Pydantic) · `app/prompts` · `migrations/` · `tests/`.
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
  work but are not advertised in the questions. Unexpected input asks the current question again; never skip a step.
- Migrations: 0001 builds the baseline with `create_all` from the current models, so every later migration must check
  before it changes anything (inspector-guarded) and must run safely on a database that already has rows.

## After every task

**After completing any task, update `docs/progress.md`** (phases, what works, known issues, pending tasks, decisions).
