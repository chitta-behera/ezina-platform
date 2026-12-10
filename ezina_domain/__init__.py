"""Ezina domain: the shared database models (farmers, organizations, crops, crop registrations, media, identity
documents, review actions, review notifications, WhatsApp messages and conversation sessions), enums, file-type
sniffing and storage adapters.

ONE definition, used by ezina-connect (WhatsApp flows write farmers and crops) and ezina-core (Ops review APIs).
The schema is migrated only by ezina-core (`ezina-core/migrations`)."""
