# ezina_domain – shared farmer / crop domain

Python package (installed from the repo root: `pip install -e .`) with what ezina-connect and ezina-core both use for
the WhatsApp farmer and crop records in the shared database:

| Module | What |
|---|---|
| `models/` | SQLAlchemy models: farmers, organisations, identity documents, crops and history, media, messages, sessions, `review_actions`, `review_notifications` (the Ops decision outbox), … |
| `database.py` | `Base`, mixins, `Database` (async engine, PgBouncer-safe), `advisory_xact_lock` |
| `enums.py` | Statuses and other enums |
| `storage.py`, `file_types.py` | Local / S3 storage backends (media and private identity storage); type sniffing from bytes |
| `review_fields.py` | The field groups Ops can ask a farmer to update (request info) |
| `queries.py` | `buyer_visible_crops()`: approved, not deleted crops of approved farmers |

ezina-connect re-exports these under its old import paths (`app.models`, `app.enums`, …). **Migrations for these
tables live in ezina-core** (`ezina-core/migrations/`): change a model here, then add an inspector-guarded migration
there. Tests run in the two apps (`ezina-connect/tests`, `ezina-core/tests`).
