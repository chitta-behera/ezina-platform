# ezina-core

Backend for the Ezina console: accounts, roles (admin / operation / buyer), buyer onboarding and verification, and the
Ops review of WhatsApp farmers and crops (`/api/admin/*`).
FastAPI + async SQLAlchemy 2.x + Alembic, Python 3.12, venv at `../.venv`. See `README.md`.

## Rules (do not break)

- **Shared database with ezina-connect; ezina-core owns every migration.** One Alembic history in `migrations/`
  (version table `alembic_version_core`) for ezina-core's tables (`app/models.py`) and the farmer/crop tables
  (`ezina_domain.models`, also used by ezina-connect). `env.py` compares only tables in `KNOWN_TABLES` (both
  metadatas), and on first run adopts ezina-connect's old `alembic_version` (moves the revision over, drops the old
  table). Revisions `0001`–`0008` are ezina-connect's history; `core_0002` merges the two lines. Add new tables to the
  right metadata; never reuse a table name.
- **Ops review rules** (`app/review.py`): only `pending_review` can be decided; a crop only when its farmer is
  approved; reject needs a note, request_info a note and at least one field group (`ezina_domain/review_fields.py`).
  Each decision takes the `farmer:{wa_id}` advisory lock (the one ezina-connect's flows take), updates with a
  compare-and-swap on status (and version for crops), honours `expected_updated_at` (409 `conflict`), and writes a
  `review_actions` row (`ops_user_id` = the signed-in user's id) **and** a `review_notifications` row in the same
  transaction. Never send WhatsApp messages from ezina-core: ezina-connect's notifier sends them from that table.
- **Buying requests** (`app/buying/`): every state change goes through `service.py` (checks the buyer is verified,
  the status sets in `rules.py`, `expected_version` → 409 `conflict`; writes `buying_request_history`, Ops decisions
  also `review_actions`, and a `notification_events` row in the same transaction). Validation, unit normalisation and
  expiry stay in the pure `rules.py`. Matching reads only through `queries.active_buying_requests()`, never a
  hand-written query. Buyer emails go only through the `notification_events` outbox (`app/notify/`), never sent
  directly from a request handler; ezina-core formats only emails.
- **Matching** (`app/matching/`): eligibility only through `eligibility.py` (built on `buyer_visible_crops()` and
  `active_buying_requests()`); matching runs only in the jobs (`app/jobs.py`), never in a request handler; code that
  makes a pair ineligible calls `engine.invalidate_for(...)` in the same transaction; every status change writes a
  `match_events` row and honours `expected_version`. Farmers' WhatsApp messages only via the
  `farmer_match_notifications` outbox (ezina-connect sends them); privacy filtering lives in `views.py` (no contact
  details before `connected`). Settings only through `config.update` (validated, logged in `config_changes`).
- **Countries** come from `ezina_domain/config/countries.yaml` (Zambia first, the default). `app/countries.py` copies
  them into the `countries` table at every start (and migration `core_0006`); only `active` is kept in the database.
  The console reads `/api/reference/countries`, never a hard-coded list. Areas: `app/geo/data/admin_areas.csv`
  (Zambia: 10 provinces, 116 districts, OCHA COD-AB / DMMU); Zambian provinces are named "… Province".
- **Prices** (`app/prices/`): never show an offer figure with fewer than `price_min_buyers` distinct buyers, never one
  buyer's offer, never mix currencies. `/internal/*` needs `CORE_INTERNAL_TOKEN`.
- Files for Ops (`api/admin_files.py`) need a signed-in admin / operation user **and** a valid, unexpired signature;
  never return identity storage keys; the name read from an ID appears only in the farmer detail.
- Migrations must be inspector-guarded (check before creating / altering) and safe on a database with rows.
- Every role check is on the server (`deps.require_roles`; the Ops review: admin or operation); the console only hides
  buttons. Buyer status changes go
  through `api/staff.py` `TRANSITIONS` (suspend / reinstate: admin only) and are logged in `buyer_review_actions`.
- State-changing routes depend on `same_origin` (CSRF). Session and email-link tokens are stored only as SHA-256.
  Never log tokens, passwords or document contents (the dev-only "email NOT sent" log line is the one exception,
  and only while SMTP is not configured).
- Account endpoints never reveal whether an email has an account (sign-up, resend, forgot password).
- Upload types are read from the bytes (`file_types.py`), never from the browser or the file name.
- Emails go through `Mailer.send` (never raises). Config only via `app/config.py`; document new variables in the
  repo-root `.env.example` with placeholders only.

## Commands (from `ezina-core/`)

```bash
../.venv/bin/python -m uvicorn app.main:app --reload --port 8001
../.venv/bin/python -m pytest -q
../.venv/bin/python -m alembic upgrade head
../.venv/bin/python -m alembic revision --autogenerate -m "..."    # run against PostgreSQL
../.venv/bin/python -m app.cli create-admin --email … --first … --last …
```

Add or update tests with every behaviour change; the full suite must pass. After a task, update `../docs/progress.md`.
