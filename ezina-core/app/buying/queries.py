"""The one query for matching buying requests with farmers' crops. Never hand-write this filter elsewhere."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Select, select

from app.buying.models import BuyingRequest, RequestStatus
from app.database import utcnow
from app.models import Buyer, BuyerStatus, User


def active_buying_requests(now: datetime | None = None) -> Select:
    """Requests that may be matched: status active, not expired, from a verified buyer whose account is active."""
    now = now or utcnow()
    return (
        select(BuyingRequest)
        .join(Buyer, Buyer.user_id == BuyingRequest.buyer_id)
        .join(User, User.id == BuyingRequest.buyer_id)
        .where(BuyingRequest.status == RequestStatus.ACTIVE.value, BuyingRequest.expires_at > now,
               Buyer.status == BuyerStatus.VERIFIED.value, User.is_active.is_(True))
    )
