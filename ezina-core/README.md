# ezina-core – backend APIs and business logic

FastAPI service behind the Ezina console (`../ezina-console`): accounts (create account, email verification, sign
in, Google sign-in, password reset), user roles (admin, operation, buyer), buyer onboarding and buyer verification,
and **the Ops review of the farmers and crops registered on WhatsApp** (moved here from ezina-connect).
It uses **the same database as ezina-connect** (`DATABASE_URL` in the repo-root `.env`).

**Ownership.** ezina-connect owns the WhatsApp flows that create and update farmers and crops. ezina-core owns the
Ops review of them (the API below) and **every database migration** (ezina-core's tables and ezina-connect's: one
history, version table `alembic_version_core`). The farmer/crop models are shared through `../ezina_domain`.

## Run locally

```bash
cd ezina-core
../.venv/bin/pip install -r requirements.txt               # Windows: ..\.venv\Scripts\pip
../.venv/bin/pip install -e ..                              # ezina_domain (shared models), ezina_id_verify
../.venv/bin/python -m alembic upgrade head                # migrates the whole schema in DATABASE_URL
../.venv/bin/python -m app.cli create-admin --email you@ezina.ai --first Your --last Name   # asks for a password
../.venv/bin/python -m uvicorn app.main:app --reload --port 8001
```

Then start the console (`cd ../ezina-console && pnpm install && pnpm dev`) and open http://localhost:3001.
The console proxies `/api/*` to this service; API docs: http://localhost:8001/api/docs.

Without SMTP settings, emails are **not sent**: each one is written to the log with its link
(`SMTP not configured, email NOT sent. To … | link: http://localhost:3001/verify-email?token=…`), so you can follow it.

Tests (temporary SQLite, emails captured, Google mocked; no credentials needed):

```bash
../.venv/bin/python -m pytest -q
```

## Configuration (repo-root `.env`, see `.env.example`)

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Shared with ezina-connect |
| `CONSOLE_URL` | Public URL of the console (default `http://localhost:3001`). Links in emails, the allowed Origin, the Google redirect URI. `https://` turns on `Secure` cookies |
| `CORE_SECRET_KEY` | Long random string; signs the short-lived Google sign-in cookie. Required for Google and when `CONSOLE_URL` is https |
| `ZOHO_SMTP_HOST`, `ZOHO_SMTP_PORT` (465 SSL, or 587 STARTTLS), `ZOHO_SMTP_USER`, `ZOHO_SMTP_APP_PASSWORD`, `CORE_MAIL_FROM` | Email through Zoho (use a Zoho **app password**) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | "Continue with Google"; the button is hidden while empty |
| `CORE_MEDIA_DIR` (default `./core_media`), `CORE_MAX_UPLOAD_MB` (10) | Private storage for buyer documents |
| `MEDIA_STORAGE_BACKEND`, `MEDIA_LOCAL_DIR`, `IDENTITY_LOCAL_DIR`, `S3_BUCKET`, `S3_IDENTITY_BUCKET`, `S3_REGION`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Where ezina-connect stores farmer uploads; ezina-core reads the same storage to serve them to Ops (same values as ezina-connect; relative local paths are resolved from `../ezina-connect`) |
| `ADMIN_FILE_URL_TTL_SECONDS` (3600) | Lifetime of the signed file links in the Ops review (signed with `CORE_SECRET_KEY`; without it, a per-process key) |
| `SESSION_DAYS` (14), `EMAIL_VERIFY_HOURS` (24), `INVITE_HOURS` (72), `PASSWORD_RESET_HOURS` (2), `LOGIN_MAX_FAILURES` (5), `LOGIN_LOCKOUT_MINUTES` (15), `TERMS_VERSION` | Optional tuning |

### Google sign-in setup

Google Cloud console → APIs & Services → Credentials → Create OAuth client ID → *Web application*:
- Authorised JavaScript origin: `http://localhost:3001` (and the production console URL)
- Authorised redirect URI: `http://localhost:3001/api/auth/google/callback` (i.e. `{CONSOLE_URL}/api/auth/google/callback`)
- OAuth consent screen: scopes `openid`, `email`, `profile`.

## How it works

- **Roles:** `buyer` (self sign-up), `operation` (created by an admin; gets an email to set a password), `admin`
  (created with `python -m app.cli create-admin`).
- **Create account:** first name, last name, email, password + confirm (≥ 10 characters, letters and numbers, not the
  name/email), and "I agree to the Terms of Use and Privacy Policy" (stored with `TERMS_VERSION` and the time).
  A verification email follows; sign-in is refused until the link is used (the link also signs the user in).
  Sign-up, resend and forgot-password answer the same whether or not the email exists.
- **Continue with Google:** OAuth code flow with PKCE, state and nonce. On the sign-up page the terms box must be
  ticked first. A Google account whose email matches an existing account is linked to it; on the sign-in page an
  unknown Google account is sent to sign-up. Google accounts are email-verified.
- **Sessions:** random token in an httpOnly, SameSite=Lax cookie (only its SHA-256 is stored), 14 days sliding.
  State-changing requests must carry the console's Origin. Five wrong passwords lock the account for 15 minutes.
  Password reset and deactivation sign the user out everywhere. Passwords are hashed with argon2id.
- **Buyer onboarding** (after the first sign-in): screen 1 *Buyer profile* (phone with country code — OTP later,
  buyer type, company / business name, optional for individual traders), screen 2 *Business details* (registration
  number, registered legal name, tax ID, registration certificate, business address, website (optional), years in
  operation, contact person and designation). Individual traders upload identity evidence only.
- **Buyer statuses:** `profile` → `business` (onboarding) → **Submitted** → **Verification pending** →
  **Needs information** / **Verified** / **Rejected**; Verified ↔ **Suspended**. Needs information returns to
  Submitted when the buyer resubmits. Admin and operation users review; only admins suspend / reinstate and manage
  users. Needs information, Rejected and Suspended need a note, which is emailed to the buyer and shown in the console.
  Every change is logged in `buyer_review_actions`.
- **Documents:** JPEG, PNG, WebP or PDF, type read from the bytes, ≤ 10 MB, stored privately; served only to the
  buyer and staff, inline with the real type.

## Ops review of farmers and crops (`/api/admin/*`)

Every route needs a signed-in **admin or operation** user (`ops_reviewer` = the existing `operation` role); POSTs
also need the console's Origin. Errors: `{"detail": {"code", "message", "field"}}`.

| Route | What |
|---|---|
| `GET /api/admin/farmers/counts` | Number of farmers per status, and `all` |
| `GET /api/admin/farmers` | Queue. Filters `status`, `name_match` / `face_match` (`matched`, `partial`, `mismatch`, `error`, `not_checked`), `flagged` (mismatch or partial), `farmer_type`, `country`, `submitted_from` / `submitted_to`, `q` (name, phone digits, address); `sort` (`submitted_at`, `created_at`, `full_name`), `order`, `limit`, `offset` |
| `GET /api/admin/farmers/{id}` | Everything: details, organisation, verification (entered vs extracted name, scores), identity documents and certificate with signed links, crops, review history (with the WhatsApp message state), session, recent messages, `can_review`, `review_fields` |
| `GET /api/admin/farmers/{id}/review-actions` | The audit of review decisions |
| `POST /api/admin/farmers/{id}/review` | `{"action": "approve" \| "reject" \| "request_info", "note", "fields", "expected_updated_at"}` |
| `POST /api/admin/farmers/{id}/handoff/release` | Hand a farmer who asked for a person back to the bot |
| `GET /api/admin/crops/counts`, `GET /api/admin/crops` | Crop queue. Filters `status`, `farmer_id`, `farmer_status`, `crop`, `variety_type`, `country`, `harvest_from` / `harvest_to` (YYYY-MM), `visible_to_buyers`, `include_deleted`, `q`; sort and paging as above. Each item has the farmer's status, `can_approve` and `approve_blocked_reason` |
| `GET /api/admin/crops/{id}` | Details, photos, history, review history, farmer, `changes_since_approval` (diff to the last approved version) |
| `GET /api/admin/crops/{id}/review-actions`, `POST /api/admin/crops/{id}/review` | As for farmers |
| `GET /api/admin/review-fields`, `GET /api/admin/crop-catalog` | Field groups for *request info*; crop and variety names |
| `GET /api/admin/files/{media\|identity}/{id}?exp=&sig=` | The file, inline with the type read from its bytes (images, PDF), else a download. Needs the staff session **and** a valid signature |

**Rules** (`app/review.py`): only `pending_review` can be decided (else 409 `invalid_status`); a crop can be approved
only when its farmer is approved (409 `farmer_not_approved`); reject needs a note; request info needs a note and at
least one field group (422). A decision is safe under concurrency: it takes the farmer's advisory lock (the same one
ezina-connect's flows take), updates with a compare-and-swap on the status (and the crop version), and checks
`expected_updated_at` from the page; a lost race or a stale page gets **409 `conflict`** ("This record was just
updated by someone else. Reload to see the latest."). Sending the same decision twice changes nothing the second time.

**Audit and notification.** In the decision's transaction ezina-core writes a `review_actions` row (`ops_user_id` =
the user's id) and a `review_notifications` row (`pending`). ezina-core never calls WhatsApp: ezina-connect's notifier
sends the message after commit, retries failures with backoff and records `sent` / `skipped` / `failed` on that row
(shown in the history). The review is saved whatever happens to the message.

## Buying requests

Verified buyers (`buyers.status = verified`) describe what they want to buy; Ops approve each request before it is
used for matching. Code: `app/buying/` (`models.py`, `rules.py` pure validation / units / expiry, `service.py` every
state change, `queries.py` the matching query, `views.py` response shapes), `app/api/buying_requests.py` (buyer),
`app/api/admin_buying.py` (Ops), `app/api/reference.py`.

| Route | What |
|---|---|
| `GET /api/reference/crops`, `/crops/{id}/varieties`, `/grades?crop_id=` | Active crops, their varieties, grades (any signed-in user) |
| `GET /api/buyer/buying-requests/form-defaults` | `can_create` (+ `reason`), country, currency and symbol, time zone, the business address |
| `GET /api/buyer/buying-requests?status=` | The buyer's own requests, with `counts` per status |
| `POST /api/buyer/buying-requests` | Create (`submit: false` = draft, needs only the crop; `true` = complete, → `pending_review`) |
| `GET` / `PUT /api/buyer/buying-requests/{id}` | Detail (history as You / Ezina team, renewals) / edit (`expected_version`; editing an active or paused request sends it back to `pending_review`) |
| `POST …/{id}/submit`, `/pause`, `/resume`, `/cancel` | `{expected_version}` (+ `reason` for cancel) |
| `POST …/{id}/renew` | A new request (all fields, new dates) linked by `renewed_from_id`, straight to `pending_review`; the original is unchanged |
| `GET /api/admin/buying-requests/counts`, `GET /api/admin/buying-requests` | Ops queue. Filters `status`, `crop`, `country`, `location`, `frequency`, `delivery_from` / `delivery_to` (overlap), `buyer_id`, `q` (buyer, company, email, crop); sort and paging |
| `GET /api/admin/buying-requests/{id}` | Request, buyer and verification status, history, review history, `changes_since_approval`, `can_approve` |
| `POST /api/admin/buying-requests/{id}/review` | `{action: approve \| reject \| request_info, note, expected_version}` |

**Rules.** Statuses `draft`, `pending_review`, `needs_info`, `active`, `paused`, `rejected`, `cancelled`,
`expired`. Only verified buyers act (403 `not_verified`; a suspended buyer sees but can't change anything); a buyer
gets 404 for another buyer's request. The country (currency, time zone) comes from the phone's calling code
(`buyers.country`; 422 `country_not_supported` outside the `countries` table). Quantities and prices are stored as
entered and normalised to kg and per-kg (`kg_per_pack` for bags / crates). Dates are checked in the buyer's local
time zone; `expires_at` is the end of the last day (single date, window end, or recurring end date) there, stored in
UTC and recalculated when the dates change. Approve needs a verified buyer and an unexpired request (409
`buyer_not_verified` / `expired`); reject and request info need a note. Every change writes a
`buying_request_history` snapshot (Ops decisions also a `review_actions` row, `entity_type = buying_request`) and
checks the version (stale → 409 `conflict`).

**Matching.** Always read requests for matching through `app.buying.queries.active_buying_requests()`: active, not
past `expires_at`, buyer verified, account active (the job may not have run yet).

**Jobs and emails** (`app/jobs.py`, started with the app; `CORE_JOBS_ENABLED=false` turns them off on an instance).
Hourly: expire due requests (`active`, `paused`, `pending_review`, `needs_info`), then announce those ending within 3
days once. Every state change writes a `notification_events` row in its transaction (submitted, approved, rejected,
needs_info, expiring_soon, expired; unique `dedupe_key`). The email dispatcher (`app/notify/`) claims due rows (FOR
UPDATE SKIP LOCKED + lease), renders the email (`emails.py`, with a link to the request or to Renew) and sends it
through `Mailer`; failures retry with backoff (`CORE_EMAIL_*`) and end as `failed`; deactivated accounts are
`skipped`. The request is never undone by a failed email.

## Matching (`app/matching/`)

- **Eligibility** (`eligibility.py`): the one helper for both sides: crops from `buyer_visible_crops()`, requests from
  `active_buying_requests()` (verified, active buyer; active, unexpired request).
- **Rules and score** (`rules.py`, pure): hard rules skip a pair (other crop / country, named variety differs, nothing
  for sale, harvest outside the delivery period ± `timing_tolerance_days`). Score = Σ weight × fraction, scaled to 100:
  location (same area 1.0, same county or within `distance_limit_km` 0.6, else 0.1), timing (overlap 1.0, within
  tolerance 0.5), quantity (share of the minimum), variety, grade (to confirm: 0.5). Reasons and flags
  (`partial_quantity`, `exceeds_max`, `variety_unconfirmed`, `grade_to_confirm`, `location_unconfirmed`) are stored.
  Places come from `admin_areas` (Zambian provinces / districts, Kenya counties / sub-counties, Botswana districts / towns, Indian states; seeded from
  `app/geo/data/admin_areas.csv`); the farm's area is the crop pin's nearest county, else the address text.
- **Engine** (`engine.py`): upsert one row per (crop, request); below the threshold nothing is stored and an open match
  is closed; an edited crop or request sends an approved match back to `suggested`; final statuses are never touched.
  `invalidate_for(...)` is called in the same transaction by review, buying requests and buyer status changes; crop
  edits in ezina-connect are caught by the 5-minute sweep and by the re-check before notify, respond and connect.
- **Statuses:** suggested → ops_approved → notified → farmer_interested / buyer_interested → both_interested →
  connected; or ops_rejected, declined, invalidated, expired. `version` (optimistic lock, 409 `conflict`).
- **Jobs** (`app/jobs.py`, in-process, a `job_locks` lease so only one instance runs each, every run in `job_runs`):
  `match_triggers` (30 s), `match_sweep` (5 min: re-check, auto-approve if on, queue farmer messages), nightly at
  `CORE_NIGHTLY_HOUR` in `CORE_NIGHTLY_TIMEZONE`: `match_nightly`, `buyer_digest`, `price_aggregation`. Admins can run
  any job from /ops/settings/matching (`POST /api/admin/jobs/{name}/run`, the price job with a date range).
- **APIs:** Ops `/api/admin/matches` (+ `/counts`, `/{id}`, `/by-request/{id}`, `/{id}/review`, `/bulk-approve`),
  `/api/admin/matching-config` (PUT: admin), `/api/admin/jobs`; buyer `/api/buyer/matches` (+ `/respond`, signed
  `/photos/{media_id}`), `/api/buyer/matching-preferences`; internal `/internal/matches/{id}/farmer-response`
  (`Authorization: Bearer $CORE_INTERNAL_TOKEN`; 404 while the token is empty).
- **Messages:** farmer WhatsApp via the `farmer_match_notifications` outbox (sent by ezina-connect); buyer emails
  `match.digest` (daily) and `match.connected` via `notification_events`.

## Prices (`app/prices/`)

- Observations (`price_observations`): `offers` (approved buying requests, the per-kg midpoint, one per live week and
  area), `deals` (pluggable, none yet, weighted ×`price_deal_weight`), `market` (CSV import, `/api/admin/market-data/imports`).
- `price_aggregation` rebuilds the last `CORE_PRICE_DAYS` days (or a given range): per country, crop, grade (and
  `any`), area (country `*`, county, sub-county), week and month, per source and `combined`: median, p25, p75 (midpoint
  method), min, max, counts, distinct buyers, source split, change vs the previous period. **Offer figures are
  published only with ≥ `price_min_buyers` (3) buyers**; unpublished ones stay out of `combined` and out of every buyer
  view. Currencies are never mixed (one country, one currency).
- APIs: `/api/admin/price-stats`, `/api/admin/price-areas`, `/api/buyer/price-insights`, `/internal/prices`.

## Testing: delete a farmer to register the same number again

```bash
../.venv/bin/python -m app.cli delete-farmer --phone +254712345678
```

Shows what will go and asks you to type the phone number. Deletes the farmer, organisation, crops and history,
uploads and ID photos / selfies (rows **and** stored files), Ops decisions and their WhatsApp notifications, buyer
matches with their history and notifications, pending matching work, the conversation and all WhatsApp messages of
the number. A number that only started registering (no farmer yet) is cleared too. The buyer side (requests,
accounts) is untouched. Refuses unless `CORE_ALLOW_FARMER_DELETE=true` (restart not needed for the command; it reads
`.env` itself). **Never turn it on with real farmers.** Command line only, no console button.

## Migrations

```bash
../.venv/bin/python -m alembic upgrade head      # fresh database, or an existing one
../.venv/bin/python -m alembic revision --autogenerate -m "..."   # run against PostgreSQL
```

- `0001`–`0008`: ezina-connect's former history (farmers, crops, identity, …); `core_0001`: accounts and buyers;
  `core_0002`: `review_notifications` and the merge of the two lines; `core_0003`: buying requests (`countries` and
  `grades` with seed rows KE / IN / BW, `buyers.country` filled from the phone, `buying_requests`,
  `buying_request_locations`, `buying_request_history`, `notification_events`, `review_actions.entity_type` widened).
  Its downgrade refuses while buying requests exist. `core_0004`: matching (`admin_areas` seeded from the CSV,
  `matches`, `match_events`, `matching_config`, `config_changes`, `match_triggers`, `job_runs`, `job_locks`,
  `farmer_match_notifications`, `buyers.show_company_to_farmers`, `buying_request_locations.admin_area_id` filled for
  existing rows); downgrade refuses while matches exist. `core_0005`: `price_observations`, `price_stats`,
  `market_data_imports`; downgrade refuses while imports exist.
- **Existing database:** the first run finds ezina-connect's old `alembic_version` table, copies its revision into
  `alembic_version_core`, drops the old table and continues (an unknown revision stops it, changing nothing). No
  manual `stamp` needed.
- Every migration is inspector-guarded and safe on a database with rows. To go below the merge, downgrade to `0008`
  first.

## Layout

```
app/  main.py config.py database.py models.py security.py accounts.py deps.py container.py
      mailer.py google.py storage.py file_types.py cli.py
      review.py (Ops decisions) ops_views.py (Ops response shapes, signed links) jobs.py (background loops)
      buying/  models.py rules.py service.py queries.py views.py (buying requests)
      notify/  dispatcher.py emails.py (email outbox: notification_events)
      api/  auth.py (account) buyer.py (/api/me, onboarding) staff.py (users, buyer review) files.py
            admin_farmers.py admin_crops.py admin_files.py (Ops review)
            buying_requests.py admin_buying.py reference.py (buying requests)
migrations/  the Alembic history of the whole database (version table alembic_version_core)
tests/       pytest
```
