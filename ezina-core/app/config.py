"""Settings for ezina-core (pydantic-settings). Read from ../.env (shared with ezina-connect) and ./.env.

DATABASE_URL is the same database ezina-connect uses; ezina-core keeps its own tables and its own Alembic history
(version table `alembic_version_core`).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BASE_DIR.parent / ".env", BASE_DIR / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "sqlite+aiosqlite:///./ezina_core.db"
    log_level: str = "INFO"

    # the console (ezina-console) origin: links in emails, Google redirect, CSRF origin check, cookie security
    console_url: str = "http://localhost:3001"
    # signs short-lived values (Google sign-in state). Required outside development.
    core_secret_key: SecretStr = SecretStr("")

    session_days: int = 14
    email_verify_hours: int = 24
    invite_hours: int = 72
    password_reset_hours: int = 2
    terms_version: str = "2026-12-v1"
    login_max_failures: int = 5  # per email within login_lockout_minutes
    login_lockout_minutes: int = 15

    # Zoho SMTP (same mailbox family as the website contact form). Unset host/password: emails are logged instead.
    zoho_smtp_host: str = ""
    zoho_smtp_port: int = 465  # 465 = SSL, 587 = STARTTLS
    zoho_smtp_user: str = ""
    zoho_smtp_app_password: SecretStr = SecretStr("")
    core_mail_from: str = "Ezina <noreply@ezina.ai>"

    # Google sign-in (OAuth 2.0 / OpenID Connect). Redirect URI: {console_url}/api/auth/google/callback
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")

    # buyer documents (registration certificate, identity evidence): private storage
    core_media_dir: str = "./core_media"
    core_max_upload_mb: int = 10

    # Farmer / crop files written by ezina-connect (same variables as ezina-connect). Relative local paths are
    # resolved against ../ezina-connect, where ezina-connect writes them.
    media_storage_backend: str = "local"  # local | s3
    media_local_dir: str = "./media_store"
    identity_local_dir: str = ""  # default: "<MEDIA_LOCAL_DIR>_identity"
    s3_bucket: str = ""
    s3_identity_bucket: str = ""
    s3_region: str = ""  # e.g. af-south-1; empty: AWS_REGION / AWS_DEFAULT_REGION or the AWS config
    s3_endpoint_url: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: SecretStr = SecretStr("")
    admin_file_url_ttl_seconds: int = 3600  # lifetime of the signed file links in the Ops review API

    # background jobs (started with the app): buying-request expiry (hourly) and the email outbox
    core_jobs_enabled: bool = True
    core_expiry_job_seconds: int = 3600
    core_email_poll_seconds: float = 15.0
    core_email_max_attempts: int = 6
    core_email_retry_base_seconds: int = 60  # 1, 2, 4, 8 ... minutes, capped below
    core_email_retry_max_seconds: int = 3600
    core_email_claim_seconds: int = 120  # lease while one instance sends a claimed event
    # matching and prices
    core_match_trigger_seconds: int = 30  # how often queued "match this record" triggers are processed
    core_match_sweep_seconds: int = 300  # invalidation sweep, auto-approve, farmer notifications
    core_nightly_hour: int = 2  # local hour of the nightly jobs (re-check matches, buyer digest, price aggregation)
    core_nightly_timezone: str = "Africa/Lusaka"  # Zambia, the pilot country
    core_price_days: int = 35  # the nightly price aggregation recomputes this many days back
    # service token for ezina-connect's calls to /internal/* (empty = the internal API is off)
    core_internal_token: SecretStr = SecretStr("")
    # Testing only: lets `python -m app.cli delete-farmer` delete a farmer and everything about them, so a phone number
    # can register again. Never turn on with real farmers.
    core_allow_farmer_delete: bool = False

    def connect_path(self, value: str) -> str:
        p = Path(value)
        return str(p if p.is_absolute() else (BASE_DIR.parent / "ezina-connect" / p).resolve())

    @property
    def media_settings(self) -> "Settings":
        """A copy with the local media paths made absolute, for ezina_domain.storage."""
        media = self.connect_path(self.media_local_dir)
        ident = self.connect_path(self.identity_local_dir) if self.identity_local_dir else media + "_identity"
        return self.model_copy(update={"media_local_dir": media, "identity_local_dir": ident})

    @property
    def is_https(self) -> bool:
        return self.console_url.startswith("https://")

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret.get_secret_value())

    @property
    def google_redirect_uri(self) -> str:
        return self.console_url.rstrip("/") + "/api/auth/google/callback"


@lru_cache
def get_settings() -> Settings:
    return Settings()
