"""Application settings, loaded from environment / .env via pydantic-settings."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent  # .../ezina-connect


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BASE_DIR.parent / ".env", BASE_DIR / ".env"),
        extra="ignore",
        case_sensitive=False,
    )

    # --- Anthropic ---
    anthropic_api_key: SecretStr = SecretStr("")
    claude_model: str = "claude-sonnet-5-5"
    claude_max_tokens: int = 1024
    claude_max_retries: int = 4  # SDK retries 429/5xx/overloaded with exponential backoff
    claude_timeout_seconds: float = 30.0

    # --- WhatsApp / Meta ---
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_phone_number_id: str = ""
    whatsapp_business_account_id: str = ""
    whatsapp_verify_token: SecretStr = SecretStr("")
    meta_app_secret: SecretStr = SecretStr("")
    whatsapp_graph_api_version: str = "v21.0"
    whatsapp_max_retries: int = 4
    whatsapp_retry_base_delay: float = 1.0
    # Approved templates for Ops-decision notifications outside the 24h window (optional; empty = no fallback, the
    # notification is then only delivered inside the window). Body parameters and quick-reply buttons: see README.
    whatsapp_template_language: str = "en"
    whatsapp_template_farmer_approved: str = ""  # no params; quick reply "Register a crop"
    whatsapp_template_farmer_rejected: str = ""  # {{1}} reason
    whatsapp_template_farmer_needs_info: str = ""  # {{1}} note; quick reply "Update details"
    whatsapp_template_crop_approved: str = ""  # {{1}} crop name
    whatsapp_template_crop_rejected: str = ""  # {{1}} crop name, {{2}} reason
    whatsapp_template_crop_needs_info: str = ""  # {{1}} crop name, {{2}} note; quick reply "Edit crop" (dynamic payload)
    # buyer matches (outbox `farmer_match_notifications`, written by ezina-core)
    whatsapp_template_match_found: str = ""  # {{1}} crop, {{2}} buyer, {{3}} quantity, {{4}} price, {{5}} delivery,
    #                                          {{6}} buyer's district; quick replies "Interested" / "Not interested"
    whatsapp_template_match_connected: str = ""  # {{1}} crop, {{2}} buyer name, {{3}} company, {{4}} phone

    # --- ezina-core internal API (farmers' answers to buyer matches) ---
    core_internal_url: str = "http://localhost:8001"
    core_internal_token: SecretStr = SecretStr("")  # the same value as ezina-core's CORE_INTERNAL_TOKEN

    # --- Database ---
    database_url: str = "sqlite+aiosqlite:///./ezina_dev.db"

    # --- Admin ---
    admin_api_key: SecretStr = SecretStr("")
    ops_webhook_url: str = ""  # optional: POSTed on human handoff

    # --- Media ---
    # WhatsApp notifications for Ops review decisions (outbox `review_notifications`, written by ezina-core)
    notify_enabled: bool = True
    notify_poll_seconds: float = 5.0
    notify_max_attempts: int = 6
    notify_retry_base_seconds: int = 30  # 30 s, 1, 2, 4, 8 min ... capped by notify_retry_max_seconds
    notify_retry_max_seconds: int = 1800
    notify_claim_seconds: int = 120  # lease while one instance sends a claimed row

    media_storage_backend: str = "local"  # local | s3
    media_local_dir: str = "./media_store"
    s3_bucket: str = ""
    s3_region: str = ""  # e.g. af-south-1; empty: AWS_REGION / AWS_DEFAULT_REGION or the AWS config
    s3_endpoint_url: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: SecretStr = SecretStr("")
    # Identity images (ID photo, selfie) live in a separate private, encrypted bucket; never public URLs.
    s3_identity_bucket: str = ""
    identity_local_dir: str = ""  # local backend only; default: "<MEDIA_LOCAL_DIR>_identity"
    max_media_bytes: int = 8 * 1024 * 1024
    allowed_image_mime: tuple[str, ...] = ("image/jpeg", "image/png", "image/webp")

    # --- Identity verification (ID document + selfie) ---
    identity_max_attempts: int = 3  # failed uploads per image before NEEDS_HELP
    # shorter side below this is too small to read: refused once with a tip, accepted on the second try
    identity_min_image_px: int = 500
    identity_max_bytes: int = 10 * 1024 * 1024
    # an ID sent as a document message: image or PDF (a PDF is stored as a PNG of its first page)
    certificate_mime: tuple[str, ...] = ("image/jpeg", "image/png", "image/webp", "application/pdf")
    selfie_challenge_ttl_minutes: int = 10
    # crop photos sent together arrive as separate messages: after one, wait this long for the next before replying
    photo_batch_wait_seconds: float = 3.0

    # --- ID document name check (ezina_id_verify / AWS Rekognition, called in-process; advisory only) ---
    doc_extract_enabled: bool = False
    name_match_threshold: float = 90  # score >= this: MATCHED
    name_partial_threshold: float = 75  # score >= this: PARTIAL, below: MISMATCH
    name_check_max_attempts: int = 3  # failed name comparisons (name changes + new IDs) before NEEDS_HELP

    # --- Selfie face check (ezina_id_verify / AWS Rekognition, called in-process; advisory only) ---
    face_verify_enabled: bool = False
    face_verify_max_attempts: int = 3  # failed face checks (new selfies + new IDs) before NEEDS_HELP

    # --- Workflow tuning ---
    history_limit: int = 10
    rate_limit_per_minute: int = 20
    resume_greeting_after_hours: int = 6
    max_processing_attempts: int = 3

    # --- Logging / env ---
    log_level: str = "INFO"
    app_env: str = "development"  # development | production

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
