"""Partial answers kept in conversation_sessions.answers, and outbound reply descriptions."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field


class FlowState(BaseModel):
    """What every flow keeps besides its answers."""

    # awaiting a yes/no or a choice: {"type": "cancel"} | {"type": "resume"} | {"type": "confirm_planting", ...}
    pending: dict[str, Any] | None = None
    # editing from the review summary: the field group being changed and the answers before the change (Back restores)
    editing: str | None = None
    edit_snapshot: dict[str, Any] | None = None
    # field groups the farmer may change (needs_info: only the ones Ops asked for). None means all of them.
    allowed_groups: list[str] | None = None
    # whose registration settings apply (ezina_domain countries.yaml): the phone's country when it has farmer
    # settings (Zambia, Kenya), else the fallback (Kenya). Set when the draft is created; never asked.
    country: str = ""


class Draft(FlowState):
    """Farmer registration answers. Python-owned; written to the farmer record only on Submit."""

    full_name: str | None = None
    farmer_type: str | None = None
    farmer_type_other: str | None = None
    id_country: str = ""  # the number's own country, whose IDs are asked for (countries.yaml id_documents); never asked
    preferred_language: str = "en"  # the only launch language; never asked
    # the farmer's address (not where they farm): typed text, or a WhatsApp location pin (+ its name/address if any)
    address_text: str | None = None
    address_lat: float | None = None
    address_lng: float | None = None

    org_name: str | None = None
    legal_structure: str | None = None
    registration_number: str | None = None
    registration_number_skipped: bool = False
    member_count: int | None = None
    applicant_role: str | None = None
    org_certificate_media: str | None = None  # Media UUID
    org_certificate_skipped: bool = False

    # Identity verification. Only references (identity_documents ids), flags and counters: never an ID number,
    # never image data.
    id_type: str | None = None  # an id_documents code from ezina_domain/config/countries.yaml
    id_back_required: bool = False
    id_front_doc: str | None = None  # IdentityDocument UUID
    id_back_doc: str | None = None
    id_attempts: int = 0  # failed uploads since the last accepted image
    id_too_small: int = 0  # ID images refused as too small to read; the next one is accepted anyway
    id_deferred: bool = False  # skipped
    id_needs_help: bool = False  # too many failures / no usable ID -> operations follow-up
    selfie_doc: str | None = None
    selfie_attempts: int = 0
    selfie_too_small: int = 0
    selfie_deferred: bool = False
    selfie_needs_help: bool = False
    selfie_challenge: int | None = None  # fingers to hold up (1-5)
    selfie_challenge_at: datetime | None = None

    # ID name check. References and flags only: the name read from the ID lives on identity_documents.extracted_name.
    name_check_attempts: int = 0
    name_check_doc: str | None = None
    name_choice_pending: bool = False  # [Change my name] / [Upload another ID] has been offered
    name_awaiting: bool = False  # the farmer chose "Change my name": the next text is the new name

    # Selfie face check. References and flags only; the scores live on the selfie's identity_documents row.
    face_check_attempts: int = 0
    face_check_doc: str | None = None
    face_choice_pending: bool = False  # [Take a new selfie] / [Upload another ID] has been offered

    @property
    def has_address(self) -> bool:
        return bool(self.address_text) or (self.address_lat is not None and self.address_lng is not None)

    @property
    def id_received(self) -> bool:
        return bool(self.id_front_doc) and (bool(self.id_back_doc) or not self.id_back_required)

    @property
    def selfie_received(self) -> bool:
        return bool(self.selfie_doc)


class CropDraft(FlowState):
    """Crop registration (or edit) answers. Written to crop_registrations only on Submit."""

    crop_id: str | None = None
    crop_candidates: list[str] = Field(default_factory=list)  # best matches offered as buttons

    latitude: float | None = None
    longitude: float | None = None
    location_accuracy: float | None = None
    location_skipped: bool = False

    area_value: float | None = None
    area_unit: str | None = None  # acre | hectare

    variety_text: str | None = None
    variety_id: str | None = None
    variety_type: str | None = None
    variety_unknown: bool = False
    variety_skipped: bool = False

    planting_month: date | None = None
    harvest_month: date | None = None

    qty_value: float | None = None
    qty_unit: str | None = None  # kg | bag | tonne
    kg_per_bag: float | None = None
    sale_value: float | None = None

    photo_ids: list[str] = Field(default_factory=list)  # Media UUIDs of the new photos
    replaced_photo_ids: list[str] = Field(default_factory=list)  # edit: the photos the new ones replace

    @property
    def has_location(self) -> bool:
        return self.latitude is not None and self.longitude is not None


@dataclass
class Button:
    id: str
    title: str  # <= 20 chars (WhatsApp limit)


@dataclass
class ListRow:
    id: str
    title: str  # <= 24 chars
    description: str | None = None


@dataclass
class Reply:
    """A channel-agnostic outbound message; converted to a Graph API payload by whatsapp_service."""

    body: str
    buttons: list[Button] = field(default_factory=list)
    list_rows: list[ListRow] = field(default_factory=list)
    list_button_label: str = "Choose"
