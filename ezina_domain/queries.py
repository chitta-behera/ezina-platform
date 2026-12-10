"""Queries whose rules must be the same everywhere (ezina-connect and ezina-core)."""
from __future__ import annotations

from sqlalchemy import Select, select

from ezina_domain.enums import CropStatus, FarmerStatus
from ezina_domain.models import CropRegistration, Farmer


def buyer_visible_crops() -> Select:
    """Crops that buyers may see or that may be used for matching: crop approved, farmer approved, neither deleted.

    Every buyer-facing or matching query must start from this statement.
    """
    return (
        select(CropRegistration)
        .join(Farmer, Farmer.id == CropRegistration.farmer_id)
        .where(
            CropRegistration.status == CropStatus.APPROVED.value,
            CropRegistration.deleted_at.is_(None),
            Farmer.status == FarmerStatus.APPROVED.value,
            Farmer.deleted_at.is_(None),
        )
    )
