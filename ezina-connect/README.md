# ezina-connect – WhatsApp farmer registration

The WhatsApp app (FastAPI, port 8000): webhook, farmer registration, crop registration, ID / selfie checks, the main
menu, and sending WhatsApp messages. Full documentation: the repo-root `README.md`; rules: the repo-root `CLAUDE.md`.

**Ownership after the Ops move**

- ezina-connect creates and updates farmers and crops through the WhatsApp flows, and sends every WhatsApp message.
- The Ops review (queues, details, approve / reject / request info, file previews, handoff release) is
  **ezina-core's** `/api/admin/*`, used in **ezina-console**. ezina-connect has no admin endpoints and no `/ops`
  page any more; `ADMIN_API_KEY` protects only `POST /api/whatsapp/send`.
- **Notifications:** ezina-core writes each decision with a `review_notifications` row (pending). The notifier here
  (`app/services/review_notifier.py`, started with the app) sends it: interactive inside the 24h window, the
  configured template outside it; opted-out or deleted farmers are skipped; failures are retried with exponential
  backoff and marked `failed` after `NOTIFY_MAX_ATTEMPTS` (or at once when no template is configured).
  Settings: `NOTIFY_ENABLED`, `NOTIFY_POLL_SECONDS`, `NOTIFY_MAX_ATTEMPTS`, `NOTIFY_RETRY_BASE_SECONDS`,
  `NOTIFY_RETRY_MAX_SECONDS`, `WHATSAPP_TEMPLATE_*`.
- **Buyer matches:** the same notifier sends `farmer_match_notifications` rows (written by ezina-core when Ops approve
  or connect a match): the offer with Interested / Not interested buttons (`match_yes_<id>` / `match_no_<id>`; template
  `WHATSAPP_TEMPLATE_MATCH_FOUND` outside the 24h window), or the buyer's contact (`WHATSAPP_TEMPLATE_MATCH_CONNECTED`).
  A crop that is no longer buyer-visible is `skipped`. A button tap is relayed to ezina-core's
  `/internal/matches/{id}/farmer-response` (`CORE_INTERNAL_URL`, `CORE_INTERNAL_TOKEN`); the reply text depends on
  ezina-core's answer (closed match, already answered, both interested, ezina-core unreachable: "try again").
- **Models and migrations:** the models are in `../ezina_domain` (re-exported here); migrations are run from
  ezina-core: `cd ../ezina-core && ../.venv/bin/python -m alembic upgrade head`.

```bash
../.venv/bin/python -m uvicorn app.main:app --reload --port 8000
../.venv/bin/python -m pytest -q
```
