"""Routing of an inbound message by farmer status (pure; the conversation service carries out the route).

| farmer status   | route                                                                     |
|-----------------|---------------------------------------------------------------------------|
| no record       | START_REGISTRATION (consent first)                                        |
| in_progress     | CONTINUE_REGISTRATION (after a pause: "Continue" / "Start over")         |
| pending_review  | UNDER_REVIEW: no crop registration yet                                    |
| needs_info      | NEEDS_INFO: show the Ops note, update only the requested fields           |
| rejected        | REJECTED: show the reason, offer to re-apply                              |
| approved        | MAIN_MENU: Register a crop / My crops / Help                              |

Crop registration is allowed only for approved farmers: `can_register_crops` is the one server-side check, applied
to every crop action (menu buttons, typed text, quick replies from notifications and flows already in progress).
"""
from __future__ import annotations

from enum import StrEnum

from app.enums import FarmerStatus, Flow


class Route(StrEnum):
    START_REGISTRATION = "START_REGISTRATION"
    CONTINUE_REGISTRATION = "CONTINUE_REGISTRATION"
    UNDER_REVIEW = "UNDER_REVIEW"
    NEEDS_INFO = "NEEDS_INFO"
    REJECTED = "REJECTED"
    MAIN_MENU = "MAIN_MENU"


def route_for(status: str | None) -> Route:
    if status is None:
        return Route.START_REGISTRATION
    return {
        FarmerStatus.IN_PROGRESS: Route.CONTINUE_REGISTRATION,
        FarmerStatus.PENDING_REVIEW: Route.UNDER_REVIEW,
        FarmerStatus.NEEDS_INFO: Route.NEEDS_INFO,
        FarmerStatus.REJECTED: Route.REJECTED,
        FarmerStatus.APPROVED: Route.MAIN_MENU,
    }[FarmerStatus(status)]


def can_register_crops(status: str | None) -> bool:
    return status == FarmerStatus.APPROVED


def flow_allowed(flow: str | None, status: str | None) -> bool:
    """Whether an open flow may continue for a farmer in this status (a stale flow is dropped otherwise)."""
    if flow is None:
        return True
    if flow == Flow.FARMER_REGISTRATION:
        return status in (None, FarmerStatus.IN_PROGRESS)
    if flow == Flow.FARMER_UPDATE:
        return status in (FarmerStatus.NEEDS_INFO, FarmerStatus.REJECTED)
    if flow in (Flow.CROP_REGISTRATION, Flow.CROP_EDIT):
        return can_register_crops(status)
    return False
