from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ezina_domain.database import Base, TimestampMixin, UUIDPk


class FarmerOrganization(UUIDPk, TimestampMixin, Base):
    """Organisation details of a non-individual farmer (group, cooperative / FPO, commercial, other). 1:1 with farmers.

    The registration certificate, if sent, is a `media` row (owner_type farmer, purpose org_certificate), checked by
    the Ops team by hand.
    """

    __tablename__ = "farmer_organizations"

    farmer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("farmers.id", ondelete="CASCADE"), unique=True, index=True
    )
    org_name: Mapped[str] = mapped_column(String(200))
    legal_structure: Mapped[str | None] = mapped_column(String(60))
    registration_number: Mapped[str | None] = mapped_column(String(100))
    member_count: Mapped[int | None] = mapped_column(Integer)
    applicant_role: Mapped[str | None] = mapped_column(String(100))
