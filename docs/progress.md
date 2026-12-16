# Progress

Last updated: 2026-12-15

## Phases

| Phase | Scope | Status |
|---|---|---|
| 1 (MVP) | Webhook + signatures + dedupe + durable ordered processing; WhatsApp text/buttons/lists; Claude service with structured output; registration state machine through submission; location + photo handling; models + migration; core tests | **Done** |
| 2 | Admin endpoints, verification notifications, human handoff + release, status checks | **Done** |
| 1 (spec update) | Identity verification: ID document + live selfie (`COLLECT_ID_DOCUMENT`, `COLLECT_SELFIE`), private identity storage, `identity_documents`, submission rule | **Done** (Python checks only; see below) |
| 2 | Identity phase 2: admin signed URLs + `identity_access_log`, Claude vision quality check, reminders, retention job, VERIFIED gate | **Pending** |
| 2 (2026-12-07, fixes) | Farmer Registration fixes: no Back/Cancel buttons (Cancel only at review, with confirmation), one address question instead of county/sub-county/village, country from the phone number, upload type from the bytes + signed file previews + `/ops` page, ID size check (PDF render, 500 px, second try accepted, unread name = ERROR), migration `0008` | **Done** (SQLite-tested; PostgreSQL, live WhatsApp and a real browser not yet) |
| 2 (2026-12-07) | Registration split into **Farmer Registration** and **Crop Registration** (Kenya), status routing, Ops review of farmers and crops with WhatsApp notifications, My crops (edit/delete with history), buyer-visibility rule, migration `0007` | **Done** (SQLite-tested; PostgreSQL and live WhatsApp not yet) |
| 2 | `ADD_FARM`, `UPDATE_PROFILE`, single-farm flow | **Replaced** by Crop Registration / My crops and the needs_info update flow (farms are gone) |
| 3 | Harvest availability flow, opportunity notifications | **Pending** (the `harvests` table was dropped in `0007`; crop_registrations carries expected harvest month and quantity) |
| 3 | Prompt-evaluation script (~30 messages, real Claude API, on demand) | **Pending** |
| Console (2026-12-08) | New modules `ezina-core` (FastAPI: accounts, roles, buyer onboarding + verification, own tables / `alembic_version_core`) and `ezina-console` (Next.js + TS): create account + email verification, sign in, Continue with Google, password reset, admin creates operation users, 2 buyer onboarding screens, buyer review | **Built** (SQLite-tested + end-to-end over HTTP; PostgreSQL, real Zoho, real Google and a real browser not yet) |
| Ops move (2026-12-09) | Farmer and crop Ops review moved from ezina-connect to **ezina-core** (`/api/admin/*`, admin / operation sign-in, 409 on concurrent decisions) and **ezina-console** (`/ops/farmers`, `/ops/crops`); shared models in `ezina_domain/`; ezina-core owns all migrations (automatic adoption of the old history); decision messages via the `review_notifications` outbox sent by ezina-connect with retry; ezina-connect's admin API, file links and `/ops` page removed | **Built** (SQLite-tested; PostgreSQL, a real browser and live WhatsApp not yet) |
| Buying requests (2026-12-09) | Verified buyers create / edit / pause / resume / cancel / renew buying requests (ezina-core `app/buying/`, `/api/buyer/buying-requests`); Ops review in `/ops/buying-requests` (409 on stale versions); hourly expiry in the buyer's time zone; email outbox `notification_events`; matching query; migration `core_0003` | **Built** (SQLite-tested; PostgreSQL, real emails and a real browser not yet) |
| Matching + prices (2026-12-10) | Buyer–farmer matching (ezina-core `app/matching/`: one eligibility helper, hard rules + 0–100 score with configurable weights, reasons and flags, threshold, idempotent upsert, invalidation, background jobs with leases and run log); Ops queue / detail / group view / settings in ezina-console; farmer WhatsApp with Interested / Not interested via ezina-connect and ezina-core's internal API; buyer matches section, daily digest, contact sharing on connect; `admin_areas` (KE counties + sub-counties, BW districts + towns, IN states); price intelligence (offers / deals / market CSV, nightly week + month stats, ≥3-buyer publish rule, price hint, Ops dashboard); migrations `core_0004`, `core_0005` | **Built** (SQLite-tested; PostgreSQL, a real browser, live WhatsApp and real emails not yet) |
| Web | Marketing site www.ezina.ai (`ezina-web/`, pnpm workspace: `apps/web` + `packages/ui` + `packages/config`), static export for Cloudflare Pages | **Built, not deployed** (content placeholders open; see below) |

## What is working

- **2026-12-16: Welcome mentions typed BACK / CANCEL.** The consent message adds "You can type BACK at any time to go
  to the previous question, or CANCEL to stop." (`messages.TYPED_NAV_HINT`); questions still show no Back / Cancel
  buttons. CANCEL still asks for confirmation. ezina-connect 430 tests.
- **2026-12-15: ID step per country + layout-free ID name check.** Bug 1 (every non-Zambian farmer was asked for the
  "Kenyan National ID card"): the ID country came from the farmer *wording* fallback (KE) for +91, +267 and unknown
  numbers. Bug 2 (Indian name check broke): the same fallback sent Aadhaar photos to the `kenya_id` reader, which has
  no Aadhaar layout (the Aadhaar sample: found with `aadhaar`, not with `kenya_id`); broken since the farmer/crop split
  (0188c3a pinned `id_country = "KE"`), kept by the Zambia change. Fix: the ID country is the number's own country;
  the accepted IDs per country live in `ezina_domain/config/countries.yaml` (`id_documents`, plus a generic photo ID
  for countries without a list; `app/config/id_documents.yaml` removed); a country with several IDs asks "which ID will
  you send?" first, then for that ID's photo only, with only its tips (Aadhaar masking only for the Aadhaar); Kenya
  (one ID) goes straight to the photo (`messages.ID_TEXTS`). Name check: one DetectText call; Layer 1 matches the farmer's
  name tokens over all the OCR text (any order, 1 OCR error for 5+ letters); Layer 2 reads the printed name with the
  country's `name_labels`, then the package reader; new `identity_documents.name_match_detail` (migration
  `core_0007`, shown in the Ops farmer API); one masked log line per upload; a name change re-reads the stored ID.
  ezina-connect now hands `ezina_id_verify` the repo-root `.env` too (it only read `.env` in the working directory).
  Drafts saved with the Kenyan ID for another country are corrected while no ID photo is accepted. Tests: connect
  429 (43 new in `test_id_countries.py`), core 257.
- **2026-12-10: Matching and price intelligence.** ezina-core 211 tests (55 new: rules and score tiers, flags, weights
  from settings, place resolution, eligibility on both sides incl. buyer suspended / deactivated, idempotent re-runs,
  invalidation and revival, edits sending approved matches back to review, threshold, Ops queue filters / detail /
  group view / review / 409 / bulk approve with re-check, auto-approve, settings validation and audit, farmer message
  privacy, daily limit, stale match not sent, internal API token and wa_id checks, both interested → connected with
  contacts, buyer digest once a day, job lock and failure log, nightly schedule; prices: units, percentiles, offer live
  periods, ≥3-buyer rule, groups, currencies, CSV import errors, combined excludes unpublished, internal prices;
  migrations `core_0004` / `core_0005` with downgrade refusals). ezina-connect 384 tests (15 new: match message,
  template with button payloads, skip when not eligible / opted out, button relay and replies, outages, connected
  message). ezina-console 36 tests, lint, typecheck and build pass.
- **2026-12-10: Clearer job names in /ops/settings/matching.** The "Background jobs" section lists each job with a
  plain name, a one-line description (what it does, how often it runs) and a "Run now" button (admins); the run
  history uses the same names under "Recent runs". Names: Match new approvals (`match_triggers`), Send approved
  matches to farmers (`match_sweep`), Full re-match (`match_nightly`), Email buyers their new matches
  (`buyer_digest`, formerly "Buyer daily email", which read as if it covered farmers too), Update price figures
  (`price_aggregation`), Expire old buying requests (`expiry`). Wording only; the jobs are unchanged. ezina-console
  36 tests, lint, typecheck and build pass.
- **2026-12-15: Zambia (ZM), the first pilot country, everywhere.** Single source of country facts:
  `ezina_domain/config/countries.yaml` (+ `ezina_domain/countries.py`): ZM first and the default (ZMW `K`,
  Africa/Lusaka, en; provinces / districts; buyer TPIN 10 digits; PACRA). ezina-core: `countries.sort_order`,
  migration `core_0006` (countries synced from the file; 10 provinces + 116 districts with points, source OCHA COD-AB
  "Zambia - Subnational Administrative Boundaries", DMMU Zambia, reviewed 30 Oct 2025; province ids ISO 3166-2:ZM),
  sync at every start, `/api/reference/countries`, request views carry `timezone`, buyer API carries `country`, phone
  check (+260 + 9 digits), TPIN check for Zambian business buyers, nightly jobs default Africa/Lusaka, CSV import
  error lists the countries; place search: "Central" inside an address no longer means the province, "Lusaka" inside
  "Lusaka Province" no longer means the district. ezina-connect: drafts carry the farmer's country (from the phone);
  Zambia gets its address example ("Chongwe, Lusaka Province"), "district", one organisation list (Cooperative
  society, Registered company (PACRA), Farmer group / association, Other), "Cooperative", the PACRA hint, a 50 kg bag
  button, ID types NRC / passport / driving licence (NRC name reading: ezina_id_verify's `generic_id`, untested on real
  NRCs); NRC numbers typed in messages are redacted; crops cotton and rape added. Other countries unchanged (Kenyan
  ID and wording as fallback). ezina-console: country dropdowns from the API (Zambia first; prices start on it), money
  as `K10.50/kg`, request expiry in the country's time zone, onboarding placeholder +260 and TPIN / PACRA labels.
  Tests: core 256, connect 390, console 41, all pass. Open: legal text for Zambia's Data Protection Act 2021 (no
  text names another country's law); NRC name reading on real cards; ZICTA prefixes (only the length is checked);
  local crop names; website wording (not changed).
- **2026-12-15: `sslrootcert` in `DATABASE_URL` (for AWS RDS).** SSL to Postgres was already always verified against
  the system's CAs, which don't include Amazon's RDS CA, so RDS failed with CERTIFICATE_VERIFY_FAILED. The URL can now
  name a CA bundle: `?sslmode=verify-full&sslrootcert=/path/global-bundle.pem` (verification stays on). Same change in
  `ezina_domain/database.py` (ezina-connect) and `ezina-core/app/database.py` (ezina-core, Alembic). Tests in
  `ezina-core/tests/test_database_url.py`.
- **2026-12-15: `S3_REGION` setting.** With `MEDIA_STORAGE_BACKEND=s3`, both buckets (media and identity) use the
  region from `S3_REGION` in `.env` (read by ezina-connect and ezina-core, passed to the S3 client in
  `ezina_domain/storage.py`). Empty keeps AWS's own lookup (`AWS_REGION` / AWS config). Documented in `.env.example`,
  the core README and the spec. ezina-core 219 tests (2 new), ezina-connect 384, all pass.
- **2026-12-12: ezina-web: Frank Deya removed from "Meet the founders"** (owner request). Card, photos
  (`founder-frank.webp/.jpg`) and LinkedIn link removed; two founders remain, unchanged and in order. Grid is two
  columns from tablet up (max 880px), one on mobile. Intro now "A team based in Botswana and India, combining experience
  in agriculture, trade and technology." Open for the owner: Nairobi in the contact page's "Where we work", Kenya as an
  expansion market in the FAQ. Lint, typecheck, build pass.
- **2026-12-10: `delete-farmer` command (testing only).** `cd ezina-core && ../.venv/bin/python -m app.cli
  delete-farmer --phone +2547…` removes a farmer and everything about them (rows and stored files: crops, uploads, ID
  photos, decisions, matches, conversation, messages) so one test phone can register again; asks for the phone number
  to confirm (`--yes` skips). Off unless `CORE_ALLOW_FARMER_DELETE=true`. Command line only: on request, there is no
  console button or API for it. ezina-core 217 tests (4 new).
- **2026-12-10: Buyers find their matches from the email and the dashboard.** The match email linked to `/buyer`,
  but matches are shown only on the request page ("Matched farmers"), so buyers saw nothing. Now: the email groups the
  matches by request, each with an "Open it" link to `/buyer/requests/{id}#matches`; the button opens that request when
  all matches are for one request (the dashboard otherwise); the "connected" email also opens `#matches`. The buyer's
  request list API returns `matches: {count, awaiting_you}` per request, and the dashboard shows "N new farmer
  matches: say if you're interested" (or "N matched farmers") linking to the section, which scrolls into view. HTML
  emails now keep single line breaks (`<br>`), which they dropped before in every email. ezina-core 213 tests (2 new),
  ezina-console 37 tests (1 new), lint, typecheck and build pass. Found while checking: emails of 9 Dec were queued
  but never sent because ezina-core ran with `CORE_JOBS_ENABLED=false` (the email sender runs with the jobs); sent
  after the restart with `true` on 10 Dec.

- **2026-12-09: Buying requests.** ezina-core 156 tests (79 new: validation and unit normalisation, catalog checks,
  permissions (unverified / suspended / other buyer / roles), every transition and refused ones, edit active → back to
  review, renew, 409 on stale versions and two reviewers at once, Ops note rules and audit, approve blocked for
  unverified buyers / expired requests, queue filters and diff, expiry job for date / window / recurring and KE vs IN
  time zones, expiring-soon once without a version bump, matching query, email outbox send / retry / give up / skip;
  2 new migration tests for `core_0003`). ezina-console 26 component tests, lint, typecheck and build pass.
  ezina-connect 369 tests pass (`phone_country` moved to `ezina_domain`, re-exported).

- **2026-12-09: Ops review moved to ezina-core / ezina-console.** ezina-core 75 tests (incl. 24 Ops review: permissions,
  queues and filters, detail, transitions, crop needs an approved farmer, required reason / note / fields, two
  reviewers at once → one 200 and one 409, stale page → 409, audit, outbox row, diff since approval, file links,
  happy path; 10 migration tests: fresh database, adoption of ezina-connect's `alembic_version`, unknown revision,
  0007 / 0008 refusals). ezina-connect 369 tests (flows unchanged; notifier: sent in window, template outside it,
  opted-out skip, retry with backoff, give up, no template; field groups equal the shared ones). ezina-console 16
  component tests (Vitest + RTL), lint, typecheck and build pass.

- **2026-12-08: ezina-core + ezina-console.** ezina-core: 41 tests pass; console: lint, typecheck and build pass;
  ezina-connect still 381 tests. Checked end to end over HTTP through the console proxy (SQLite): sign up →
  logged email link → verify → profile → identity upload (type from the bytes, inline preview) → submit; admin
  (CLI) → start verification → verify; create operation user → invite email; cross-site POST refused (403); Google
  start returns 503 while unconfigured (button hidden). Both modules' migrations applied to one database:
  ezina-connect's autogenerate leaves the 7 ezina-core tables alone (without the new filter it would have
  proposed dropping them).
  - Create account (first/last name, email, password + confirm, terms checkbox, stored with `TERMS_VERSION`), email
    verification (24 h link, resend, sign-in blocked until verified), sign in / out, forgot / reset password, lockout
    after 5 failures, argon2id, httpOnly session cookie (hash stored), Origin check on every state change.
  - Continue with Google (PKCE + state + nonce; terms box required on sign-up; links to an existing account by email;
    unknown account on sign-in → sign-up).
  - Roles admin / operation / buyer; `python -m app.cli create-admin`; admin creates operation users (set-password
    email), resends invites, deactivates / reactivates (signs out at once).
  - Buyer onboarding: screen 1 buyer profile (phone E.164, type, company name — optional for individual traders);
    screen 2 business details + registration certificate (save for later / submit); individual traders: identity
    evidence only. Buyer status page with the team's note.
  - Buyer review (admin + operation): list by status with counts and search, detail with document previews, actions
    with required notes (needs information / reject / suspend), history, email to the buyer on every change;
    suspend / reinstate admin only.

- **2026-12-07: Farmer Registration fixes (ezina-connect).** 379 automated tests pass.
  - No Back / Cancel buttons on any question in either flow; each question shows only its own options (+ Skip on
    optional steps). Cancel is a button only on the Review step: "Cancel this registration? Your answers will be
    deleted." [Yes, cancel] [No, go back]; Yes deletes the answers and uploads and says to send *Hi* to start again.
    Typed *back*, *cancel* and *menu* still work and are not advertised.
  - One address question ("What is your address? … Kiamba Village, Njoro, Nakuru"; ≥ 5 characters) or a location pin
    (lat/lng + its place name/address). `farmers.address_text/address_lat/address_lng`; edit group and needs_info
    field `address`. `farmers.country` comes from the phone's calling code (`workflows/phone_country.py`).
  - Uploads: type read from the bytes (`services/file_types.py`) for certificate, ID, selfie and crop photos (crop
    photos may now arrive as a Document). Admin detail rows carry signed, expiring file links with a preview kind;
    `GET /api/admin/files/...` serves images/PDFs inline with the real Content-Type. New `/ops` review page.
  - ID size: the PDF→PNG conversion now renders ≥ 1200 px on the shorter side; minimum 500 px; a too-small image is
    refused once with a tip and accepted on the second try; a name that can't be read is recorded as `ERROR` and the
    flow continues (no more "clearer photo" retries). Each ID upload logs width, height, bytes and types.
  - Crop photos sent together (two webhook messages a moment apart) get one reply, the summary: after a photo the
    bot stays silent while another image/document from the farmer is waiting or arrives within
    `PHOTO_BATCH_WAIT_SECONDS` (default 3). A single photo gets "Photo 1 of 2 received 📷. Please send 1 more photo".
    381 tests pass.
  - Migration `0008` (farmers address columns; refuses while any farmer has a county/sub-county/village). Tested on
    SQLite: fresh DB and the pre-change DB both match the models; refusal with data; downgrade and re-upgrade.

- **2026-12-07: Farmer Registration + Crop Registration (ezina-connect).** 338 automated tests pass.
  - Routing by farmer status (`workflows/routing.py`): no record → consent; `in_progress` → carry on (Continue /
    Start over after a pause); `pending_review` → under review; `needs_info` → Ops note + [Update details] (only the
    requested field groups); `rejected` → reason + [Re-apply]; `approved` → menu (Register a crop / My crops / Help).
  - Farmer Registration (`workflows/farmer_flow.py`): consent (version + time stored; No stores nothing), name, farmer
    type (+ "Other" description), address (typed or a pin; was county / sub-county / village until the fixes above), organization details for non-individuals
    (name, legal structure filtered by type, optional registration number, members, role, optional certificate photo
    or PDF in `media`), optional Kenyan National ID (photo or PDF → PNG), optional selfie, review with Submit / Edit /
    Cancel → `pending_review`. Skip on optional steps (Back / Cancel buttons were removed in the fixes above); unexpected input re-asks.
    The identity handling, name check and face check are reused unchanged (Kenya has one ID type, picked
    automatically). Cancel deletes the farmer and their uploads.
  - Crop Registration (`workflows/crop_flow.py`, approved farmers only, checked server-side for every crop action and
    in `crop_service.submit_new`): crop from `app/config/crops.yaml` (30 Kenyan crops, synced into `crops` at
    startup; exact name/alias or up to 3 fuzzy matches), optional field pin, area > 0 in acres/hectares
    (+ `area_hectares`), variety / Don't know / Skip, planting month (≤ 12 months ahead, confirm if > 24 months ago),
    harvest month (≥ planting), expected quantity in kg / bags (+ kg per bag) / tonnes (+ `expected_qty_kg`),
    quantity for sale ≤ expected (+ kg), exactly 2 photos, review → `pending_review`, version 1, history snapshot.
  - My crops: paged list (area, harvest month, status) → details → Edit (field groups, same checks; approved /
    rejected / needs_info go back to `pending_review`; version + 1; history; replaced photos soft-deleted) or Delete
    (confirm; soft delete with history; photos soft-deleted). Locked-crop hook `crop_service.is_locked` (always False
    until orders exist).
  - Ops review API: `POST /api/admin/farmers/{id}/review` and `/crops/{id}/review` (approve / reject with note /
    request_info with field groups), `review_actions` rows, WhatsApp notification (interactive inside 24h, else the
    template; crop needs_info template quick reply `cropedit_<id>` opens the crop for editing). Lists and detail views
    for farmers and crops; `GET /api/admin/crops?visible_to_buyers=true`.
  - Buyer visibility: `crop_service.buyer_visible_crops()` (approved, not deleted crop of an approved, not deleted
    farmer) is the one shared query.
  - Claude now only interprets free text at the main menu (intent + guarded short answer).
  - Migration `0007` (hand-written, inspector-guarded): renames conversations → conversation_sessions, verifications →
    review_actions, farm_documents → media, farmer_crops → crop_registrations; reshapes farmers; drops farms and
    harvests; creates farmer_organizations, crops, crop_varieties, crop_registration_history. No data is migrated: it
    refuses (changing nothing) when the affected tables have rows. Tested on SQLite: fresh DB, the pre-change DB
    (schema identical to the models afterwards), downgrade + re-upgrade, refusal with rows.

- Verified on a real setup (Meta test number + ngrok): webhook verification, inbound messages reaching the app,
  replies from Claude flowing back to the phone.
- 193 automated tests pass (SQLite + mocked Meta/Anthropic), covering all 20 areas in the spec's original testing
  list, the five workflow variations (multi-answer, review correction, resume next day, typed address, cancel) and the
  identity-verification behaviour (`tests/test_identity.py`) and the farm-address behaviour (`tests/test_address.py`).
- Registration flow end to end: Hi -> consent -> language (skipped when clearly detected) -> name -> country ->
  full address -> crops -> area -> location (optional) -> ID document -> selfie -> farm photo (optional) ->
  crop photo (optional) -> summary -> confirm -> `SUBMITTED`; `PENDING` + `verifications` row **only when both the ID
  document and the selfie were received**, otherwise `NOT_SUBMITTED`.
- Identity verification: ID types per country from `app/config/id_documents.yaml` (India, Botswana) shown as a list
  plus "I don't have any of these" (-> `NEEDS_HELP`) and "Send later" (-> `DEFERRED`); front photo only (the back side is not requested; `back:` flags in the YAML are all false); Aadhaar
  masking reminder; ID accepted as an image or as a WhatsApp document (image/PDF, only at `COLLECT_ID_DOCUMENT`);
  random 1-5 finger selfie challenge with `SELFIE_CHALLENGE_TTL_MINUTES` expiry and a new challenge on every retry;
  `IDENTITY_MAX_ATTEMPTS` failures -> `NEEDS_HELP` and the flow continues. Python checks only: MIME, size, minimum
  resolution (`IDENTITY_MIN_IMAGE_PX`), SHA-256 never seen before (unique index, across all farmers).
- Identity images go to a separate private store (`S3_IDENTITY_BUCKET` with server-side encryption, or
  `<MEDIA_LOCAL_DIR>_identity` locally), are never public, never captioned, never sent to Claude. Typed ID numbers
  (8+ digits, or a PAN pattern) are redacted at ingest, before the messages table, draft, logs or prompt.
- Later upload (`SUBMIT_IDENTITY_DOCUMENTS`, or the "Send now" button after submission) collects only what is missing and
  sets `PENDING` + a `verifications` row once both are received.
- Farm address: one question ("What is the full address of your farm?") with an instruction and an example for the
  farmer's country from `app/config/address_formats.yaml` (IN, BW, KE, default); stored as ONE text
  (`farms.full_address_text`, migration `0003`; `village`, `district`, `address` were dropped). Claude reports
  `address_missing_parts` (advisory, never stored); Python keeps only the country's expected parts, asks only for those
  (max 2 follow-ups, then accepts the address as given), and joins the answers into one text. A landmark is valid;
  minimum 10 characters. A correction at review (Claude returns the whole corrected address) replaces
  `full_address_text` only after the farmer answers Yes. `farm_flow.next_farm_stage` carries the same rule for ADD_FARM.
- Admin API (list/view farmers, verify with WhatsApp notification, release handoff), `/api/whatsapp/send`,
  anonymisation helper, startup recovery of unprocessed messages, outbox delivery with retry/backoff and 24h-window
  template fallback.

- Marketing site (`ezina-web/`, 2026-11-27): `pnpm build` exports `/`, `/privacy`, `/terms`, `sitemap.xml`,
  `robots.txt`, icons and OG image to `apps/web/out`; lint and typecheck pass; axe (WCAG 2 A/AA) shows no violations
  on the home and privacy pages at 390px and 1280px. All copy and flags are in `ezina-web/apps/web/content/site.ts`.
- Marketing site update (2026-11-27, second pass): official logo (www.ezina.ai/logo.png, margin trimmed only) in
  header, footer, favicon, chat avatar and OG image; new light hero (headline + animated WhatsApp phone + count-up
  stats 1K+ / 10+ / 24/7 / 3+); WhatsApp-style chat mockups (tails, ticks, typing indicator, wallpaper; carousel on
  phones); "Request early access" form removed; every Get Started is a disabled "Coming soon" button while
  `getStartedUrl` is null. lint, typecheck and build pass; axe clean, no horizontal overflow at 375px and 1440px;
  reduced motion shows the final content at once.
- Third pass (2026-11-27): phone mockup removed from the hero (centred text-led hero over a sunrise/fields backdrop
  with the stats card); WhatsApp demo restyled to the owner's reference images (green header, "online", larger
  bubbles, "Type a message" + green mic) on a sky-to-field backdrop. lint, typecheck, build and axe pass at 375/1440.
- Fourth pass (2026-11-27): hero rebuilt as a full-bleed photo hero (cornfield at sunset, Pexels 33443252) in the
  style of eiziba.com: green overlay, white headline, glass pill, Coming-soon Get Started, inline count-up stats, three
  glass feature cards. Reference images moved to `ezina-web/docs/refs/` (not deployed). Build, typecheck, lint and axe
  pass at 375/1440. The WhatsApp section is still to be redone.
- Fifth pass (2026-11-27): WhatsApp demo redesigned as one large tilted phone + 3 auto-advancing, clickable steps,
  floating cards, a blob + dot-grid backdrop and a topographic chat wallpaper (CSS/SVG). Tested at 375/768/1440: autoplay,
  click, arrow keys, hover pause, reduced motion (final state, no autoplay), no horizontal scroll, axe clean, build
  passes. Example figures (P9.50–P11.00/kg) are owner-provided and labelled "example figures".
- Sixth pass (2026-11-27): demo extended to 4 steps (quick-reply buttons with a tap highlight, then the farmer's
  choice and Ezina's confirmation) plus a "Matching buyers" card; the phone tilt was removed. Checked at 375/768/1440:
  full 4-step autoplay loop, clicks, keys, hover pause, reduced motion, no horizontal scroll, axe clean, build passes.
- Seventh pass (2026-11-27): the WhatsApp demo fits one screen. The phone is sized by viewport height (max 560px,
  9:18), the chat scrolls inside the phone (per-step scenes), the step list is compact and the duplicate step-3
  question was removed. At 1440×900, 1366×768, 1280×720, 768×1024 and 375×667 the heading, full phone, first message
  and step controls are all visible with no page scroll; the page never moves during autoplay; axe clean; build
  passes. The floating mobile WhatsApp button hides while the demo is on screen.
- 2026-11-27: "How Ezina works" intro and the first FAQ answer now say "Ezina uses AI and verified evidence…".
  "Who it's for" became "What is Ezina for?" with 4 equal-height cards (farmers with a Free badge, buyers,
  institutions, export partners), wording from the original site, and no Get Started. Checked at 375/768/1280/1440;
  axe clean; build passes.
- 2026-11-27: "What buyers receive" redesigned as a one-screen stepper (card left, steps right; 3 steps: report,
  opportunity, evidence & uncertainty) sharing the new `StepTabs` component with the WhatsApp demo. Progress-bar
  auto-advance, staggered item animations, floating note per step. Tested at 1440×900, 1366×768, 1280×720,
  768×1024 and 375×667: everything fits one screen, auto-advance 1→2→3→1, hover pause, click and keys, reduced motion
  (no auto-advance, final states), no page scroll, axe clean. The WhatsApp demo was re-tested after the refactor and
  still passes. Build passes.
- 2026-11-27: Validation story rebuilt as the third stepper (card on the right) with an owner-provided, labelled
  illustrative scenario (maize, Kenya, example figures) replacing the `[TODO]` placeholders, plus the real
  "Early validation: 24 farmers" line. Stepper logic is shared in `useStepper`. Tested at 1440×900, 1366×768,
  1280×720, 768×1024 and 375×667: one screen, auto-advance 1→2→3→1, hover pause, keys, reduced motion, no page scroll,
  axe clean; the buyers stepper was re-tested after the refactor. Build passes. Removed from the page: the 20/20
  questionnaire findings and "what we're proving next".
- 2026-11-27: added "Why choose Ezina" (5 items, original titles) and rebuilt "How Ezina earns" as pricing-style
  cards without prices (`#pricing`, a "Pricing" nav link), using the original site's wording and an on-scroll
  `Reveal`. Tested at 375/768/1024/1440: Why choose fits one screen, cards are equal height with CTAs aligned, no
  prices or Get Started, axe clean, no horizontal scroll; reduced motion shows everything. Build passes.
- 2026-11-27: new /contact ("Talk to us") page, frontend only: a pill-style form with plain-TS validation, a
  honeypot, no CAPTCHA, and the success, error and sending states. Submission goes through `lib/contact.ts`
  (`NEXT_PUBLIC_CONTACT_MODE` mock|api, `NEXT_PUBLIC_CONTACT_API_URL`); the API contract is in the README. Every
  "Talk to us" now links to /contact; it is in the sitemap. Tested at 375/768/1440:
  - validation (empty, bad email, short message, bad phone), mock success, reset and honeypot (no submit);
  - an api-mode test build against a local endpoint: 200 success, 400 field error with focus, 500 error with input
    kept, exact payload checked;
  - axe clean, build passes (mock mode).

  **Pending (backend):** an endpoint implementing the contract; then set mode=api and the URL, and rebuild.
  **Pending (owner):** confirm the "Where we work" cities.
- 2026-11-27: "What is Ezina for?" Institutions and Export partners links now go to `#pricing` and highlight the
  Institutions or Buyers pricing card (pulse once; a static ring under reduced motion). Tested from the top of the
  page at 1440 and 375: lands just below the header (73px) and the right card rings. Build passes.
- 2026-11-27: header main action is now a primary orange "Talk to us" button (to /contact) instead of Get Started /
  Coming soon, also at the bottom of the mobile menu. Get Started stays elsewhere (hero, closing) and getStartedUrl is
  kept in site.ts. Checked at 375/768/1440: one Talk to us in the bar, menu button works, axe clean. Build passes.
- 2026-11-27: WhatsApp demo phone made about 10% taller (version B, chosen from a temporary A/B/C preview page that has
  since been deleted, along with its screenshots). Max 616px; still one screen at 1440×900, 1366×768, 1280×720,
  768×1024 and 375×667, with internal chat scroll and auto-scroll intact; axe clean; build passes.
- 2026-11-27: WhatsApp phone a further 10% taller (max 678px; tablets have their own cap). Fits one screen at
  1440×900 (678), 1366×768 (600), 1280×720 (552), 1024×768 (600), 768×1024 (638), 390×844 (590) and 375×667 (413).
  Axe clean; build passes.
- 2026-11-30: hero and closing "Get Started / Coming soon" replaced by a working primary "Explore Ezina" button that
  smooth-scrolls to "How Ezina works" (lands just under the sticky header). Hero sub-heading updated; the three hero
  cards are now title-only: Verified sellers & suppliers, Crop & land validation, Market prices with sources.
  `getStartedUrl` / `appUrl` kept for the app launch. Hero fits one screen at 1440×900 and 1366×768; checked at 375.
  Lint, typecheck and build pass.
- 2026-11-30: each hero card now has a one-line description under its title (`hero.points` in `site.ts`). One line
  at 1440×900, 1366×768 and 1280×720; hero still one screen at 1440×900 and 1366×768; 2 lines per card at 375, no
  horizontal scroll. Lint, typecheck and build pass.
- 2026-11-30: "How Ezina works" redesigned as buyer/farmer journeys: segmented toggle, 4-step timeline with a line that
  fills on scroll-in and on tab change, a vertical timeline on phones and 2×2 on tablets. Deep link
  `/#how-it-works?tab=farmers`. Tested at 1440×900 and 1366×768 (section 559px, one screen), 768 and 375: Explore Ezina,
  the nav link and both deep-link forms land on the section; tab click and arrow keys; reduced motion shows the final
  state; no-JS HTML has both journeys; axe clean; no horizontal scroll. Lint, typecheck and build pass.
- 2026-11-30: "How Ezina works" eyebrow fixed (the component didn't pass `eyebrow` and forced `center`); header now
  left-aligned (eyebrow → "Smarter information. Better decisions." → intro → toggle). New shared `SectionHeader`
  used by every home section (old `SectionHeading` removed; the three stepper sections use `size="compact"`); only the
  closing CTA stays centred. Checked at 1440×900, 1366×768, 768, 375×812 and 375×667: identical eyebrow styles,
  How it works 621px (fits), stepper sections still one screen, axe clean, no horizontal scroll. Build passes.
- 2026-11-30: all external links (WhatsApp, LinkedIn, X: header, hero, audience card, How it works note, pricing
  card, closing, footer, floating button, contact page) now open in a new tab via a shared `ExternalLink` with a
  screen-reader "(opens in a new tab)". Checked on / and /contact: every external link has target=_blank and
  rel="noopener noreferrer", no internal link does, clicking "Chat on WhatsApp →" opens a new tab; axe clean; build passes.
- 2026-11-30: "Validation story" removed from the home page and its content from `site.ts` (code kept unused, with a
  "Not in use" comment and a README note; it now takes content as a prop). No links pointed to it. Backgrounds
  alternate cleanly; checked at 375 and 1440; axe clean; build passes. The real "Early validation: 24 farmers" line
  was only shown there, so it is no longer on the site.
- 2026-11-30: "What buyers receive" stepper replaced by a static "Verification" section (`#verification`): example
  opportunity + example verification report cards (wording from the live www.ezina.ai cards), a drawn "Evidence →"
  connector on desktop and a "See verification report" link on phones. Fits one screen at 1440×900 and 1366×768
  (673px); checked at 768 and 375; links from the buyers card and How it works land on it; reduced motion shows the
  final state; axe clean; build passes.
- 2026-11-30: WhatsApp demo: new header and step titles, per-step floating cards beside (never over) the phone, a
  buyers line, faster chat on a `chatTiming` config with a single timer registry (cleared on step change, click and
  scroll-out), countdown after the last message, 10 s hold after a click. Timelines measured in the browser (first
  message ~100 ms after a step starts; step 1 → Ezina's reply ~3.8 s instead of ~6.3 s). Fits one screen at 1440×900,
  1366×768, 1280×800, 768×1024, 375×812 and 375×667; reduced motion and keyboard checked; axe clean; build passes.
- 2026-11-30: header nav is now How it works · Verification · Pricing · FAQ · About (footer and mobile menu follow),
  with a scroll-spy highlight. Every link lands 73px below the top (under the sticky header), also from /contact;
  nothing is highlighted over the hero; mobile menu closes after a tap; axe clean; build passes.
- 2026-11-30: About section: mission header + "Meet the founders" sub-section; founders' LinkedIn URLs added (3
  `[TODO]` placeholders closed). Checked at 375 and 1440: nav/menu "About" lands on it and is highlighted, heading
  order H2 → H3 → H4, links open in a new tab with labels; axe clean; build passes.
- 2026-11-30: /contact restyled from dark navy to the light home-page style (cream page, white cards, navy text,
  orange primary button). Checked at 375 and 1440 in idle, error and success states; axe clean (incl. contrast);
  build passes.
- 2026-12-05: the /contact form now sends email: Cloudflare Pages Function `ezina-web/functions/api/contact.ts`
  (POST /api/contact) re-validates with the rules shared with the form (`apps/web/lib/contact-rules.ts`) and sends via
  Zoho SMTP (`worker-mailer`). `pnpm cf:deploy` builds in api mode, creates the Pages project `ezina-web` if needed,
  uploads the six contact settings from `ezina-web/.env` (moved out of the repo-root `.env`) as secrets and deploys with Wrangler. Tested the function
  in Node with a stub mailer (200, 400 field errors, 403 other origin, 405, 415, bad JSON, honeypot, 500 missing
  config, 502 SMTP failure, header-injection stripped); lint, typecheck (incl. functions) and build pass.

## Known issues / not verified
- **Ops move (2026-12-09):** not run on Supabase PostgreSQL yet: the first `cd ezina-core && alembic upgrade head`
  adopts the existing `alembic_version` (expected `0008`) into `alembic_version_core`, drops it, and creates
  `review_notifications` (`core_0002`). The concurrency paths use Postgres features (advisory locks, `FOR UPDATE SKIP
  LOCKED`) that SQLite ignores, so the 409 test proves the compare-and-swap, not the locks. Not clicked through in a
  browser; no live WhatsApp send of a decision. With the local media backend ezina-core must run on the same
  machine as ezina-connect (it reads the same folders); use S3 in production. Old `review_actions` rows carry the
  free-text `ops_user` (e.g. "ops1") as `ops_user_id`; new ones carry the console user's id (the history shows the
  name when it is a user id). Decisions made before the move have no `review_notifications` row (their messages
  were sent at the time). The Docker image no longer runs migrations: run ezina-core's before deploying.
- **ezina-core / ezina-console (2026-12-08):** not yet run against Supabase PostgreSQL (run
  `cd ezina-core && ../.venv/bin/python -m alembic upgrade head`), not with real Zoho SMTP or a real Google OAuth
  client, and the pages have not been clicked through in a real browser (built and served; API flows tested with
  curl). The Zoho account is in the India data centre: `ZOHO_SMTP_HOST` must be `smtp.zoho.in` (with `smtp.zoho.com` Zoho
  answers 535 Authentication Failed; checked 2026-12-08: login and sender accepted on `.in`). Failed sends are logged
  as `email NOT sent: … <error>`. Phone OTP is not built (`phone_verified_at` stays empty). Buyer documents are
  stored on local disk (`CORE_MEDIA_DIR`): use a private bucket before production. Sign-in lockout is per account
  (no IP rate limit yet). Terms / Privacy links point at www.ezina.ai (drafts pending legal review).
- **Farmer Registration fixes (2026-12-07):** migration `0008` is tested on SQLite only; it stops while any farmer
  still has a county / sub-county / village (delete those test rows first). The owner's `.env` sets
  `IDENTITY_MIN_IMAGE_PX=600`, overriding the new default 500: change it to 500. The `/ops` page and the previews are
  tested over HTTP, not yet in a real browser. Files uploaded before the fix may have a generic stored type: they are
  served with the type of their bytes, but listed with preview "download". If the second of two photos sent together
  arrives more than `PHOTO_BATCH_WAIT_SECONDS` later, the farmer still sees the short "1 of 2" message first; the
  wait holds the farmer's processing lock (fine at this scale). A selfie sent as a Document is still
  refused (it must be a live camera photo). Shared calling codes resolve to one country (+1 → US, +7 → RU).
- **Farmer/Crop Registration (2026-12-07):** migration `0007` and the new flows are tested on SQLite only, not yet on
  PostgreSQL or on real WhatsApp. The six notification templates must be created and approved in Meta Business
  Manager and their names set in `.env` (until then, decisions outside the 24h window fail visibly; `.env.example`
  and `README.md` list them). The legal-structure lists follow the brief (India-style terms such as SHG, FPO, Section 8 company) and
  should be reviewed for Kenya. A registration number of 8+ digits is removed at ingest (ID-number redaction), so the
  farmer is told to Skip it. WhatsApp location messages carry no accuracy (`location_accuracy` stays null).
  Templated messages are English only. The old `farms` / `harvests` data model and the single-flow tests were removed.
- Contact email not yet tested end to end: `pnpm cf:dev` cannot run on the owner's PC because Windows Smart App
  Control blocks Cloudflare's `workerd.exe`; the real Zoho send is first exercised on the deployed site. No rate
  limit on `/api/contact` until a Cloudflare WAF rule is added.
- /contact (pre-existing, found 2026-11-30): when a field shows its error on blur, the "Send message" button moves
  down ~42px. A click on Send that also blurs that field can land on empty space, so the first click does nothing.

- **Not yet verified live:** PostgreSQL (Neon/Supabase) behaviour incl. `pg_advisory_xact_lock` and PgBouncer; the S3
  storage backend; template messages outside the 24h window (test number only offers `hello_world`); the full
  registration run on real WhatsApp (in progress by the product owner).
- The configured model (`claude-sonnet-5-5`) rejects a forced `tool_choice`; the service falls back to `auto` and logs
  one warning per process start. Cosmetic; could skip the forced attempt for this model.
- Templated messages (consent, summary, fallbacks, buttons) are English-only.
- Rate limiting is in-process (not shared across replicas).
- The Claude call runs inside the farmer's DB transaction (holds the per-farmer lock and a pooled connection).
- Initial Alembic revision is `create_all` from the models; later revisions must be autogenerated against PostgreSQL.
- WhatsApp temporary access token expires about every 24h (symptom: `token rejected` CRITICAL log).

- **Identity phase 2 is not built, so ops cannot yet look at the images:** no signed-URL endpoint or
  `identity_access_log`; the admin farmer view lists identity metadata and statuses only (no storage keys). `VERIFIED`
  is not yet blocked when an accepted ID/selfie is missing. No reminders (`IDENTITY_REMINDER_HOURS`), no retention job
  (`IDENTITY_MEDIA_RETENTION_DAYS`); only cancellation and `anonymize_farmer(..., identity=...)` delete images.
- **Python cannot see the picture:** whether the selfie shows the requested number of fingers, whether the photo is
  blurry/cropped/a screenshot, and whether an ID is the right type are NOT checked until the Claude vision
  `ImageQualityService` (phase 2) exists. Today only expiry, MIME, size, resolution and image reuse are enforced; the
  challenge number is stored on the selfie row so ops can compare. A wrong kind of image (e.g. a selfie sent as the ID)
  is saved as sent. Known limitation (spec): WhatsApp strips metadata and cannot force camera capture.
- `LivenessProvider` (`LIVENESS_PROVIDER`), `IMAGE_QUALITY_CHECK_ENABLED`, `IDENTITY_URL_TTL_SECONDS` are not implemented
  and are deliberately absent from `.env.example`. ID type names exist in English only (YAML supports per-language names).
- Alembic `0002` is written by hand and guarded (checks before adding) because `0001` runs `create_all` from the
  current models; tested on SQLite (fresh DB, pre-feature DB, downgrade) but **not yet run against PostgreSQL**.
- The ID-number redactor is a heuristic (8+ digits, PAN pattern): short alphanumeric passport numbers are not caught.

- **Marketing site:** not yet deployed to Cloudflare Pages; the only form is /contact (early access removed;
  "Get Started" is "Coming soon" until `getStartedUrl` is set); `[TODO` placeholders remain in `content/site.ts`
  (price examples, validation story, main crops list, founder LinkedIn URLs, legal entity/address/law/retention);
  legal pages are drafts pending legal review. The official logo file is a JPEG named `.png` with an opaque cream
  background; a transparent or SVG version would look cleaner on dark sections. Turbopack fails on Windows+pnpm (lightningcss native module), so `dev`/`build` use `--webpack`.

## Pending tasks

- ID name check go-live: `cd ezina-core && alembic upgrade head` (core_0007) on RDS, deploy ezina-connect + ezina_domain
  to EC2, then upload one test ID per country and read the `id name check` log line (`journalctl` / the app log):
  `error` names any AWS problem (AccessDeniedException = the instance role lacks rekognition:DetectText,
  NoCredentialsError = no role attached, storage_* = S3 read failed). Confirm the `name_labels` in countries.yaml
  against real ZM NRC, KE (old + Maisha) and BW Omang cards; the ZM labels are unconfirmed starting values.
- Matching + prices go-live: run `cd ezina-core && alembic upgrade head` on Supabase (`core_0004` seeds 402 areas and
  resolves existing request locations; `core_0005`); review the area list (`ezina-core/app/geo/data/admin_areas.csv`:
  sub-counties have no own centroid, the county's is used); set the same random `CORE_INTERNAL_TOKEN` for ezina-core
  and ezina-connect and `CORE_INTERNAL_URL` for ezina-connect; create the Meta templates `ezina_match_found` (6 body
  params, two quick replies "Interested" / "Not interested") and `ezina_match_connected` (4 params) and set
  `WHATSAPP_TEMPLATE_MATCH_*`; approve one match end to end on a test phone; check the digest and connected emails.
  Deals as a price source are an interface only (no deals table yet).

- Buying requests go-live: run `cd ezina-core && alembic upgrade head` on Supabase (`core_0003`), check the seeded
  countries / grades, run exactly one ezina-core instance with `CORE_JOBS_ENABLED=true` (or several: the jobs are
  safe to run concurrently), create and approve a request in the browser, and check the emails arrive. Matching
  itself (using `active_buying_requests()`) is not built yet.
- Ops move go-live: deploy ezina-core and ezina-connect together (ezina-connect without the notifier would leave
  decisions unsent; they are sent when it starts), run `cd ezina-core && alembic upgrade head` on Supabase, give Ops
  users the `operation` role, click through `/ops/farmers` and `/ops/crops`, and make one decision of each kind on
  a test phone.
0. Console go-live: `alembic upgrade head` for ezina-core on Supabase, create the first admin, add the Zoho and
   Google settings to `.env`, register the Google redirect URI, click through every page in a browser; then phone
   OTP, a private bucket for buyer documents, and an IP rate limit on the auth endpoints.
1. Finish live testing of the full registration flow on WhatsApp and fix anything found.
2. Verify against Neon/Supabase PostgreSQL (run `alembic upgrade head`, process messages, check advisory locks).
3. Farmer/Crop Registration go-live: delete the test rows, run `alembic upgrade head` on PostgreSQL, create the six
   Meta templates (see `docs/ezina-spec.md` G), set `WHATSAPP_TEMPLATE_*` in `.env`, run both flows on
   WhatsApp; review the legal-structure lists and the crop list for Kenya.
4. Harvest availability / orders (then make `crop_service.is_locked` real) + opportunity notifications.
5. Prompt-evaluation script.
6. Translate templated messages for launch languages (at least the consent text).
7. Production: System User token, real business number, own approved templates, S3 buckets (farm media and the
   separate encrypted identity bucket).
8. Identity phase 2 (see Known issues): signed URLs + access log, vision quality check, reminders, retention, VERIFIED
   gate. Confirm retention periods with legal before production.
9. Marketing site: fill the `[TODO` placeholders, legal review of /privacy and /terms, set `getStartedUrl` when the
   app is ready, deploy with `pnpm cf:deploy` (after `npx wrangler login`), send a test enquiry on the live site,
   point www.ezina.ai at the project, redirect the apex, and add a WAF rate-limiting rule for `/api/contact`.

## Decisions (with reasons)

### Matching and prices (2026-12-10)

- **`admin_areas` table (option 1A)** seeded from a CSV, free text kept as fallback: location scoring needs real places;
  a field's pin is mapped to the nearest county centroid (≤120 km).
- **Pairs below the threshold are not stored;** an open match that falls below is `invalidated` ("score below
  threshold"), so the Ops queue only holds real candidates and nothing is lost (it comes back if it rises again).
- **One match per WhatsApp message, at most one per farmer per day, best score first:** farmers are not flooded;
  the rest wait in `ops_approved`.
- **Contacts are shared automatically on `connected`** (farmer: WhatsApp template; buyer: email), only after both
  said yes and Ops connected them.
- **Farmer answers go through ezina-core's internal API** (service token), so ezina-core alone owns match state;
  ezina-connect only relays the tap and words the reply.
- **Job leases in a `job_locks` table** instead of advisory locks: Supabase's PgBouncer makes session locks unreliable.
- **Offer prices: the per-kg midpoint, one observation per live week and area, published only with ≥3 buyers;**
  percentiles by the midpoint method; currencies never mixed.

### Buying requests (2026-12-09)
- "Approved buyer" = the existing `verified` buyer status; suspended buyers keep read access only.
- Sourcing locations are free text (`buying_request_locations.location_text`), no admin-area table yet.
- Buyer country from the phone's calling code (`buyers.country`, shared `ezina_domain/phone_country.py`); currency and
  time zone from the `countries` table. Expiry = end of the last day in that time zone.
- Emails only, through a new `notification_events` outbox in ezina-core (same pattern as `review_notifications`), so
  a failed email never undoes a state change and other channels can be added later.
- Renew is allowed for active, paused and expired requests at any time; the dashboard highlights it within 7 days of
  expiry. Drafts never expire (their dates are checked on submit).
- Locking by `version` (`expected_version`), not `updated_at`; the expiry warning flag is written without bumping it so
  a buyer's open page stays valid.

### Ops review move (2026-12-09)
- **Shared package `ezina_domain/`** for the farmer/crop models (both apps use the package name `app`, so neither can
  import the other); ezina-connect re-exports them under the old paths, so its flows did not change.
- **ezina-core owns all migrations** (one history, `alembic_version_core`; ezina-connect's `0001`–`0008` moved over
  unchanged, `core_0002` merges). Existing databases are adopted automatically on the first upgrade instead of a
  manual `alembic stamp` (less to get wrong on deploy).
- **Notifications through a shared-database outbox** (`review_notifications`), written in the decision's transaction
  and sent by ezina-connect (the only module that talks to WhatsApp): no extra service or broker, nothing lost if a
  send fails or ezina-connect is down, retried with backoff, state visible to Ops.
- `ops_reviewer` = the existing `operation` role; admin can do everything. Request info needs a note **and** at least
  one field group (the farmer is sent back to exactly those steps).
- Concurrency: advisory lock + compare-and-swap + `expected_updated_at` from the page → 409 `conflict`; the console
  shows "This record was just updated by someone else. Reload to see the latest."
- Console tests: Vitest + React Testing Library (no browser e2e setup exists; the happy path is an API test in
  ezina-core).

### ezina-core / ezina-console (2026-12-08)
- Same database as ezina-connect (owner's request) but separate tables, a separate Alembic history
  (`alembic_version_core`) and `include_object` filters on both sides, so neither module's migrations touch the other.
- The console proxies `/api/*` to ezina-core: one origin, first-party httpOnly cookie, no CORS; server-side sessions
  (revocable) instead of JWTs. Google sign-in is done server-side with httpx (no auth library): PKCE + state + nonce,
  ID token taken directly from Google's token endpoint over TLS.
- Email through Zoho SMTP (owner's choice), same variable names as the website. With no SMTP settings, emails are
  logged with their link so local development works.
- Console scope: buyers + users; farmer / crop review stays on ezina-connect's `/ops` (owner's choice; superseded on
  2026-12-09: the Ops review moved to ezina-core / ezina-console). Buyer review by
  admin and operation; suspend / reinstate and user management admin only (owner's choice).
- Onboarding states `profile` and `business` precede the requested statuses so the console knows which screen to
  show; "Needs information" lets the buyer edit and resubmit (→ Submitted). Rejected is final.
- Company name is required for every buyer type except individual trader; website is the only optional business
  field.

### Farmer Registration fixes (2026-12-07)
- Questions carry only their own options; Cancel is a button only on the review (owner's request). Typed back /
  cancel / menu still work so nobody gets stuck. In crop flows "menu" asks to confirm the cancel (answers would be lost).
- Address, not farm location, in Farmer Registration; country from the phone number, not asked (owner's request). The
  ID step stays Kenyan National ID only whatever the phone's country (Draft.id_country = "KE").
- No Ops dashboard existed, so a minimal static `/ops` page was added inside ezina-connect, built on the admin API.
  File links are HMAC-signed with ADMIN_API_KEY and expire (default 1 hour) so <img>/<iframe> can load them without
  the header; identity images get the same links (the storage key is never exposed; views are logged).
- An unreadable name is advisory `ERROR`, never a reason to ask for another photo (owner's request); a too-small image
  is refused once, then accepted because the ID is optional and Ops review it.
- Migration `0008` follows the 0007 rule: no data migration, nothing deleted; it refuses rather than drop values.

### Farmer Registration / Crop Registration split (2026-12-07)
- Kenya only: country `KE` and language `en` are stored, never asked; no per-country language config (owner's call).
- Org certificate: stored in `media` for a manual Ops check; no automated check (owner: 1a).
- ID and selfie stay in `identity_documents` unchanged; `media` holds only crop photos and certificates (owner: 2a).
- Claude removed from both flows; used only for free text at the main menu (owner: 3a). Everything in the flows is
  buttons/lists plus Python-checked typed answers.
- Starter crop list (30 Kenyan crops, English, Swahili aliases, no varieties) in `app/config/crops.yaml` (owner: 4a).
- The current step is derived from the answers (first step not done), so Back = clear the previous answer; Edit from
  the review keeps a snapshot that Back restores.
- The farmer record is created at consent (needed for identity uploads); answers stay in the session until Submit;
  Cancel during registration deletes the farmer and their uploads.
- needs_info asks only the requested field groups; re-apply after rejection shows the earlier answers at the review.
- Migration `0007` renames/reshapes instead of creating parallel tables, and refuses to run on non-empty tables
  (the owner deletes the test data by hand; no data migration, nothing deleted by the migration).

- **Marketing site is a separate pnpm workspace in `ezina-web/` (2026-11-27).** Own lockfile, build and deploy; no
  dependency on the Python backend. Static export (`output: "export"`) so it runs on Cloudflare Pages with no server,
  and all content (tables, FAQ, chats) is in the HTML. Brand tokens are from the original ezina.ai stylesheet; button
  orange is darkened to `#d4370c` so white text meets WCAG AA. `ezina.ai` is the only domain (LinkedIn page URL
  `linkedin.com/company/ezina-tech` kept). The original site's illustrative "Agricultural Indices" table, long roadmap
  and "Why choose Ezina" list were dropped. Future `apps/app` (app.ezina.ai) reuses `@ezina/ui`.
- **Marketing site second pass (2026-11-27, owner request).** Official logo used as-is apart from trimming its empty
  margin (owner approved; untrimmed it was unreadable at header size). Hero stats 1K+ farmers, 10+ crops, 24/7, 3+
  countries confirmed by the owner for publishing; validation copy reworded ("pre-product" removed, the 24 farmers
  described as the structured research record) so it doesn't contradict them. Early-access form and `appLive`
  removed; `getStartedUrl: null` renders a disabled "Coming soon" button everywhere.

- **Farm address is one text, parts are never stored.** Follow-up questions are templated (English) so the wording and
  the example are exactly what Python picked for the country; Claude's own wording for the address question is used only
  if it contains that example verbatim. Claude's `address_missing_parts` is advisory: Python filters it to the country's
  expected parts and owns the follow-up count. The "default" example in `address_formats.yaml` was written by us (the
  brief gave none); the instruction texts are English only. Migration `0003` has been tested on SQLite only (fresh,
  pre-change with data, downgrade), not on PostgreSQL.

- **No LangChain/LangGraph.** The spec lists them in the stack but also says no unnecessary agent frameworks; a small
  deterministic state machine + one SDK call is simpler and easier to test. The project owner confirmed this rule.
- **Claude gets exactly one tool and no write access.** Structured output via tool use; Python validates and decides.
- **Stage is derived from the draft** (`resolve_stage`) instead of hand-written transitions, so corrections, multi-
  answer messages and resume-after-pause need no special cases.
- **Draft in `conversations.draft`, farm rows created on confirmation.** Guarantees nothing personal is stored before
  consent and lets a cancel discard everything cleanly.
- **Outbox for replies** (queued rows committed with the state change, sent after commit): no lost or duplicated
  replies across crashes. Outbound timestamps are strictly increasing so replies are never reordered.
- **Per-farmer ordering** via in-process lock + `pg_advisory_xact_lock` (xact variant works behind PgBouncer
  transaction pooling used by Neon/Supabase pooled URLs).
- **Stale (out-of-order) messages are persisted but not applied**, using WhatsApp timestamps.
- **No fuzzy country matching.** A typo must never silently become another country; low confidence triggers a
  yes/no confirmation instead.
- **Claude calls use SDK retries** (exponential backoff on 429/5xx/overloaded); invalid output retried once, then a
  templated fallback.
- **Admin surface fails closed:** `/api/admin/*` and `/api/whatsapp/send` return 503 while `ADMIN_API_KEY` is empty.
- **Optional steps share one pattern** (📎 instruction + single "Skip for now" button). The crop-photo "Send photo"
  button from the spec example was removed because it only prompted the same action as the attach button.
- **ID/selfie prompts are templated, not worded by Claude:** the ID list is interactive and the liveness challenge
  must be exact, so both stages are in `TEMPLATE_ONLY`. Claude still interprets free text there and only ever sees the
  status words RECEIVED / DEFERRED / NEEDS_HELP / NOT_PROVIDED.
- **Identity is part of the registration stage order only** (`next_farm_stage(..., with_identity=True)`), so the
  reusable farm sub-flow for ADD_FARM does not ask for it again.
- **Failed images are not stored** (Python rejections leave nothing behind), so a retaken photo is never confused with a
  reused one. (Since 2026-12-07 an ID whose name could not be read is kept as ACCEPTED with name check `ERROR`.)
- **A selfie that arrives after its challenge expired is not counted as a failed attempt**; it just gets a new challenge.
- **`anonymize_farmer` refuses to run without the identity service** when the farmer has identity images, so images
  can never be left behind by a forgotten argument.
- **Environment variables beat `.env`** (pydantic-settings default). A stray system `ANTHROPIC_BASE_URL` /
  `ANTHROPIC_API_KEY` caused connection-refused errors during live testing.
- **Review edits are text-only.** At `REVIEW_REGISTRATION` an image is refused (no farm photo is added, no ID or selfie is stored). A country correction that would invalidate the chosen ID type is refused, because it would silently wipe the ID. Text details (name, country, farm name, address, crops, land, language) stay editable. Covered by 2 tests in `tests/test_identity.py` (195 tests pass).
- **"No" / "not now" to the welcome question ends the prompt.** An unregistered farmer with no active flow who declines (intent DENY, or the plain words no / not now / no thanks) now gets the "No problem! Message us whenever you are ready" reply (`Action.DECLINE`). Before, DENY fell through to the general handler, which re-sent "Would you like to register your farm?" every time. Covered by 3 parametrised tests in `tests/test_registration_flow.py`.
- **ID name check is advisory and never verifies.** *(The external HTTP extraction API described here was replaced by `ezina_id_verify`; see "Rekognition integration" at the end of this section.)* After an ID front is stored, an external extraction API
  (`doc_extract_service.py`) returns the name on it; `name_match.py` (rapidfuzz, tolerant of order, initials, titles,
  accents, typos) compares it with the farmer's name: MATCHED / PARTIAL / MISMATCH / NOT_FOUND / ERROR / SKIPPED. Which ID
  types are sent and which fields hold the name is config (`extraction:` in `id_documents.yaml`, validated at startup).
  Only PASSPORT, PAN and VOTER_ID are configured; the rest are SKIPPED. Mismatch: two buttons ([Change my name] re-compares
  without a new API call, [Upload another ID] supersedes and re-checks); free text is read by Claude; after
  `NAME_CHECK_MAX_ATTEMPTS` the ID becomes NEEDS_HELP for the operations team and the flow continues. API failure (ERROR)
  never blocks the farmer. `extracted_name` is stored only on the identity row (migration `0004`) and returned only by the
  admin farmer-detail endpoint; it is never logged, never in the draft, never in a Claude prompt. Off by default
  (`DOC_EXTRACT_ENABLED=false`). Tests: `tests/test_name_check.py` (88).
  The live API wraps fields as `{"fields": {"name": {"value": ...}}}`, so `name_fields` are `fields.name.value` etc.; the
  first live run read nothing (NOT_FOUND) because the config expected a flat `name`. Only VOTER_ID was confirmed against a real
  response; PASSPORT and PAN paths are assumed to follow the same envelope.
- **The "Checking your ID..." holding message is sent directly, not through the outbox**, because the outbox only flushes
  after the turn's commit. It carries no state; the real reply still goes through the outbox.
- **Not done:** the background re-run of ERROR checks ("may re-run later"); a real run against the live extraction API
  (only mocked so far); PAN and Voter ID are covered by unit tests only (the end-to-end tests use a Botswana passport).
- **Run `alembic upgrade head`** for migration `0004` before deploying (Postgres too).
- **Selfie face check is advisory and never verifies.** *(The external HTTP face API described here was replaced by `ezina_id_verify`; see "Rekognition integration" at the end of this section.)* After a selfie is stored, an external face-verification API
  (`face_verify_service.py`) compares it with the accepted ID front (a PDF ID is rendered to a PNG with pypdfium2 first).
  Python reads the result in a fixed order (error, no face in the ID, no face in the selfie, liveness, verified):
  MATCHED / MISMATCH / NO_FACE_ID / NO_FACE_SELFIE / LIVENESS_FAILED / ERROR, plus SKIPPED (off, or PDF could not be
  converted) and PENDING_ID (no accepted ID yet; it runs automatically when one is accepted, including from the later
  identity flow, and again when a new ID replaces the old one). Mismatch: [Take a new selfie] / [Upload another ID]
  (free text is read by Claude through the new `identity_choice` field); the farmer never sees a score. After
  `FACE_VERIFY_MAX_ATTEMPTS` failed checks `selfie_status` becomes NEEDS_HELP for the operations team and the flow
  continues. The attempt total is a running count on the SELFIE rows. Results live on the selfie's `identity_documents`
  row (migration `0005`, no new tables; a check constraint keeps `face_*` to SELFIE rows) and are returned by the admin
  farmer-detail endpoint. Off by default (`FACE_VERIFY_ENABLED=false`). Tests: `tests/test_face_check.py` (62).
- **The reply guard now allows "the selfie does not match" only for the Python-supplied face result**
  (`face_result_supplied`); in every other reply it is still blocked, and calling an ID fake is always blocked.
- **Not done (face check):** the background re-run of ERROR checks ("may re-run later"); a real run against the live face
  API (only mocked so far, so its response shape and the ~15 s latency are untested end to end).
- **Run `alembic upgrade head`** for migration `0005` before deploying (Postgres too; tested on SQLite only), and
  `pip install -r requirements.txt` for `pypdfium2`.
- **The face API answers "no face found" with HTTP 422 and a normal result body** (found with a synthetic probe after the
  first live run logged `status=422`). The client now reads a 4xx whose body is a result as a result, and an explicit
  `face_found_*: false` wins over the `error` text, so NO_FACE_ID / NO_FACE_SELFIE can happen. This refines the written
  order (error first), which would otherwise have turned every no-face answer into a silent ERROR. A real validation 4xx
  (`detail`) now fails with the field names in the logged reason. Tests: `tests/test_face_check.py` (68).
- **The face API has its own image-quality gate, and WhatsApp-compressed photos fail it.** Replaying the stored ID and selfie of a live test returned `422 {"error": "image quality check failed", "issues": ["ID photo is too blurry (sharpness 18.5 < 25.0)", "selfie is too blurry (sharpness 18.4 < 60.0)"]}` (the same photos pass in Postman as originals). The client now keeps the `issues` text in `face_error_message` for operations; the result stays ERROR, so the farmer is not blocked and is told nothing. The fix for a real run belongs on the API side (its sharpness thresholds, or a way to skip the gate for WhatsApp images). Tests: `tests/test_face_check.py` (70).
- **Face check ERROR now tells the farmer it is pending** (a live run returned `http_401` and the farmer saw only "selfie received"): "We couldn't finish the automatic photo check right now. Your selfie is saved, and the Ezina team will complete the check." No reason or code is shown. SKIPPED and PENDING_ID still say nothing. A live 401 means the API key is not being sent (`FACE_VERIFY_API_KEY` / `FACE_VERIFY_API_KEY_HEADER`).
- **Face check: sharpen-and-retry for "too blurry" rejections (`FACE_VERIFY_SHARPEN_RETRY`, default true).** The face API's own quality gate rejected every WhatsApp photo ("selfie is too blurry (sharpness 15 < 60)"), so the automatic check never ran. An experiment on a stored live pair: unsharp mask r=2 / 250% passed the gate and matched; r=3 / 400% failed the API's liveness check; a 2x upscale still failed. The client now retries ONCE with a mildly sharpened JPEG copy of only the photo(s) the API names as blurry; stored images are unchanged; a second failure is ERROR (farmer told it is pending). Validated on ONE real pair only: watch the MATCHED / LIVENESS_FAILED / MISMATCH mix on real farmers. The proper fix is still to relax the sharpness thresholds on the API side (then set FACE_VERIFY_SHARPEN_RETRY=false). Tests: `tests/test_face_check.py` (76).
- **ID and selfie upload instructions now use the farm-photo style (wording only).** The ID prompt says "...of the *front* of your <ID>: tap 📎 (Attach) → Camera or Gallery." The selfie prompt says "please send a *new selfie*: tap 📎 (Attach) → Camera and take it now with your front camera..." (Camera only, no Gallery, because a selfie must be a live photo and a file or gallery image is refused). No logic changed; no existing test asserted the old wording. Added `test_id_and_selfie_prompts_use_the_attach_wording_of_the_farm_photo_step`. Spec sample conversation updated. The retry messages (FACE_NEW_SELFIE, FACE_ID_UNCLEAR, NAME_NOT_FOUND) keep their own wording.
- **Masked Aadhaar is now name-checked.** A live test showed `name_check_status = SKIPPED` for an `AADHAAR_MASKED` upload because the `extraction:` section of `id_documents.yaml` only listed PASSPORT, PAN and VOTER_ID (so the check silently did not run, by configuration, not a fault). Added `AADHAAR_MASKED: doc_type "aadhaar", name_fields ["fields.name.value"]`, confirmed against the live extraction API (it returns `fields.name.value` for `aadhaar`). Still without a name check: DRIVING_LICENCE, OMANG, KCC (no `doc_type` configured; the API also lists `za_id` for South Africa, not wired). Tests: `tests/test_name_check.py`.

### Rekognition integration (2026-11-23): the two external HTTP APIs are replaced by the `ezina_id_verify` package

- **What changed.** `doc_extract_service.py` now calls `ezina_id_verify.extract_name(doc_type, id_bytes)` and `face_verify_service.py` calls
  `ezina_id_verify.match_face(id_bytes, selfie_bytes)` in-process (AWS Rekognition; the package lives in `ezina_id_verify/` at the repo root and is
  installed with `pip install -e .`, which `requirements.txt` now does with `-e .`). The two classes keep their names, `available`, `aclose` and (for
  the face service) `verify(...)`; `DocExtractService.extract_name` now takes `id_document_type=` and `data=` and returns a `NameExtraction` (status, name,
  method, confidence, reason) instead of a bare string, because a string cannot say SKIPPED / unsupported file / ERROR. Every package exception is
  caught in the services: `UnsupportedDocType` -> SKIPPED, `UnsupportedFile` -> ask for a JPEG/PNG photo (an attempt), `RekognitionServiceError` (or any
  other failure) -> ERROR (the farmer is never blocked). Nothing is retried around the calls (the package retries AWS errors).
- **Config.** `id_documents.yaml` `extraction:` now maps an ID type to `verify_doc_type` (PASSPORT passport, AADHAAR_MASKED aadhaar, PAN pan, VOTER_ID
  voter_id, DRIVING_LICENCE driving_licence, OMANG botswana_omang); KCC has none, so its name check is SKIPPED without a call. Removed settings:
  `DOC_EXTRACT_API_URL/_KEY/_KEY_HEADER/_TIMEOUT_SECONDS/_MAX_RETRIES/_RETRY_BASE_DELAY`, `FACE_VERIFY_API_URL/_KEY/_KEY_HEADER/_TIMEOUT_SECONDS/
  _MAX_RETRIES/_RETRY_BASE_DELAY` and `FACE_VERIFY_SHARPEN_RETRY` (the Rekognition path has no quality gate to work around); an old `.env` that still sets
  them is simply ignored. The on/off switches, attempt limits and name thresholds stay. AWS credentials come from the standard AWS chain (not from `.env`);
  the package's own settings (`AWS_REGION`, `FACE_MATCH_THRESHOLD`, ...) are in `.env.example`.
- **Face result mapping** (`classify`): error -> ERROR, no face in the ID -> NO_FACE_ID, no face in the selfie -> NO_FACE_SELFIE, verified -> MATCHED, else
  MISMATCH (so `possible_match` is a MISMATCH). `liveness_passed` is always None from Rekognition and is never read, so LIVENESS_FAILED is never set (the enum
  value stays for existing rows; the finger challenge is still the liveness check). **This changes the earlier rule** "an explicit no-face flag wins over `error`":
  a package result that carries both (a photo Rekognition rejected outright, `error="selfie_image_rejected"`) is now ERROR, as specified. Quality warnings
  (`eyes_closed`, `selfie_blurry`, `selfie_dark`, `sunglasses`, `multiple_faces_selfie`) never override MATCHED; for MISMATCH and NO_FACE_SELFIE one specific tip is
  added to the retry message (`messages.face_tip`).
- **Database (migration `0006`, inspector-guarded, tested on SQLite both ways).** New nullable columns on `identity_documents`: `name_extract_method`,
  `name_extract_confidence`, `face_similarity` (0-100), `face_selfie_quality_ok`; the check constraint `ck_identity_documents_face_only_selfie` is extended so the
  last two can only be set on SELFIE rows. `face_distance` and `face_detector` stay (nullable, no longer written). The admin farmer-detail endpoint returns
  `face_similarity`, threshold, band, `face_selfie_quality_ok`, warnings and the name method/confidence instead of the distance. **Run `alembic upgrade head`.**
- **JPEG and PNG only for identity images.** `IDENTITY_ALLOWED_MIME` / `IDENTITY_DOCUMENT_MIME` no longer include WebP or PDF. A PDF (or any non-JPEG/PNG) at
  `COLLECT_ID_DOCUMENT`, as a photo or as a document message, is refused with "Please send a photo of your ID: tap 📎 (Attach) -> Camera or Gallery." and counts
  as an attempt. An ID front stored as a PDF before this change is still converted to a PNG for the face check.
- **Files touched outside `ezina-connect/`** (they had to change): `requirements.txt` (`-e .`), the root `Dockerfile` (the ezina-connect image installs the
  package non-editable), `.env.example`, `docs/ezina-spec.md`. Files touched in `ezina-connect/` beyond the two services: `workflows/identity_flow.py` (the YAML loader
  now reads `verify_doc_type`), `services/identity_service.py` (the caller: new result, new columns, the PDF message), `services/conversation_service.py` and
  `workflows/messages.py` (the "send a photo" message and the retry tip), `api/admin.py`, `models/identity_document.py`, `config.py`.
- **Known limit (observed on real photos): old, grainy, black-and-white ID photos do not match.** A Voter ID card's printed photo scored about 10 against a clear
  selfie of the same person (the passport, PAN and driving licence of that person scored 95-99; Aadhaar 75). Such an ID ends as MISMATCH and then NEEDS_HELP for
  the operations team, who see the similarity in the admin detail. No threshold change is recommended: a score of 10 is the level of an unrelated face.
- **Not verified:** the whole integration is tested with the package mocked; no real run through WhatsApp -> AWS yet. The Docker image build is untested.
- **Passport label fix (2026-11-23).** A real Indian passport photo returned NOT_FOUND: the MRZ line 1 was cut (no closing `<<`, correctly refused) and the label reader failed twice: a number from the next column (passport no.) sat between "Surname" and its value, and the label read as `film - / Given Name(s)` (noise before the `/`). `name/labels.py` now matches a bilingual label by its part after `/` and skips a digit-only line while looking for the value below a label. Regression test added in `ezina_id_verify/tests/test_name_extract.py` (package suite: 218).
- **Passport: the MRZ is the primary source, also for a lone cut line (2026-11-23).** A first MRZ line whose name field is not closed by `<<` (cut by the image edge or the OCR) is no longer ignored: `mrz.py` returns it flagged `mrz_incomplete` + `mrz_name_unclosed`, and `name_extract.py` accepts it (method `mrz`, warning `mrz_confirmed_by_label`) only when the printed Surname / Given Name(s) start the same way, returning the complete printed spelling; a contradicting or missing printed name means no result (a truncated name is never returned). Package tests: 221.
- **An ID whose name could not be read is deleted, so the farmer can re-send it (2026-11-23).** A farmer who sent the same photo again after a NOT_FOUND got "That photo has already been used" (the SHA-256 is unique and the rejected row kept it). Now, when the name check is NOT_FOUND or the file was not a usable JPEG/PNG, `IdentityService.discard` deletes the stored image and the `identity_documents` row (no unusable personal data is kept; the attempt count lives in the draft, so `IDENTITY_MAX_ATTEMPTS` still applies) and the hash is free again. This replaces the earlier "REJECTED row is kept" behaviour for name-not-found; a NO_FACE_SELFIE selfie is still kept as REJECTED. Photos already used by an ACCEPTED/SUPERSEDED row or by another farmer are still refused. Tests in `tests/test_name_check.py`.
- **Leftover REJECTED rows no longer block a re-send (2026-11-23).** After the delete-on-NOT_FOUND change a farmer still got "That photo has already been used": rows rejected *before* it (status REJECTED, name NOT_FOUND) still held their hash in the database. `IdentityService.ingest` now also discards the farmer's own REJECTED ID row of the same photo and kind, so old data needs no manual cleanup. A selfie, another farmer's photo and the farmer's ACCEPTED/SUPERSEDED photos are still refused. The earlier "same photo" test used the helper's random images and never reused bytes; the tests now pass fixed bytes (`make_image()`), and the leftover test was checked to fail with the fix disabled.
- **A match is never announced to the farmer (2026-11-23, decision).** Name MATCHED and selfie MATCHED only get the plain receipt ("Thank you, your ID/selfie has been received ✅."); the farmer is told only when something does not match or needs redoing (name PARTIAL/MISMATCH, selfie MISMATCH / no face). No "our team will review" line either. A tried "name matches" line was removed again. Test in `tests/test_name_check.py`.
- **A farmer's own replaced ID photo can be used again (2026-11-23).** Duplicate detection (SHA-256) now ignores the farmer's own earlier ID_FRONT photo when it is REJECTED (deleted, as above) or SUPERSEDED (it gives up its hash and keeps its audit data), e.g. after [Upload another ID]. Still refused as "already been used": another farmer's photo, any selfie reuse, and the farmer's current ACCEPTED ID. Tests in `tests/test_name_check.py` (`_old_id_row` helper).
- **Duplicate-photo message diagnostics (2026-11-23).** A farmer uploading a *different* ID still got "That photo has already been used". `IdentityService.ingest` now logs why (`identity image refused: photo already used` with kind, same farmer and the earlier row's kind/status; no personal data) and an integrity error on insert is no longer reported as a reused photo unless the hash really exists (otherwise "couldn't save that photo", logged as `identity image not saved: integrity error` with the database's constraint text). Root cause not yet confirmed: waiting for the log line from the failing upload.
- **A new ID deletes the old one; a retaken selfie can reuse its photo (2026-11-23).** `IdentityService.supersede` now deletes all of the farmer's ID_FRONT / ID_BACK rows and stored images when a new ID is uploaded or a replacement is asked for (before: kept as SUPERSEDED). Selfies keep their rows (the face-check attempt total is read from them) and image, but a SUPERSEDED / REJECTED selfie gives up its hash (`release_hash`), so sending the same selfie again after a mismatch or "no face" is not blocked as "already used" (it will get the same result and count as an attempt). Another farmer's photo and the farmer's current ACCEPTED photo are still refused. Trade-off: deleted IDs no longer take part in cross-farmer duplicate detection. Tests updated/added in `test_identity.py`, `test_name_check.py`, `test_face_check.py`.
- **The ID check now shows the same "checking" message as the selfie (2026-11-23).** Before the name check runs the farmer gets "Thank you! Checking your ID, this takes a few seconds…" immediately (not only after 5 s), then the receipt or the name message. Not sent when no check runs (switched off or an ID type with no `verify_doc_type`). `DOC_EXTRACT_HOLD_SECONDS` is removed (setting, `.env.example`, spec). Tests in `tests/test_name_check.py`.
