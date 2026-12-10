"""Event → email. The only place that words buying-request notifications."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.mailer import Email


def _when(iso: str | None, tz: str | None) -> str:
    if not iso:
        return ""
    d = datetime.fromisoformat(iso)
    if tz:
        d = d.astimezone(ZoneInfo(tz))
    return d.strftime("%d %b %Y, %H:%M")


def render(event_type: str, payload: dict, to: str, first_name: str, console_url: str, tz: str | None) -> Email | None:
    """None: an event with no email (it is marked skipped)."""
    crop = payload.get("crop") or "your crop"
    rid = payload.get("request_id")
    link = f"{console_url}/buyer/requests/{rid}"
    hi = f"Hi {first_name},\n\n"
    note = payload.get("note")
    note_text = f"\n\nNote from the Ezina team: {note}" if note else ""
    if event_type == "buying_request.submitted":
        lead = "Your renewed" if payload.get("renewed") else ("Your updated" if payload.get("after_edit") else "Your")
        return Email(to, f"Buying request for {crop} received",
                     f"{hi}{lead} buying request for {crop} was submitted. The Ezina team will review it and email "
                     "you when it's done." + (" It isn't used for matching until it is approved again."
                                               if payload.get("after_edit") else ""), link, "View request")
    if event_type == "buying_request.approved":
        return Email(to, f"Buying request for {crop} approved",
                     f"{hi}Good news: your buying request for {crop} is approved and active. We'll use it to find "
                     "farmers' crops that match.", link, "View request")
    if event_type == "buying_request.rejected":
        return Email(to, f"Buying request for {crop} not approved",
                     f"{hi}Sorry, your buying request for {crop} wasn't approved.{note_text}", link, "View request")
    if event_type == "buying_request.needs_info":
        return Email(to, f"Buying request for {crop}: changes needed",
                     f"{hi}The Ezina team needs you to change your buying request for {crop} before it can be "
                     f"approved.{note_text}", f"{link}/edit", "Edit request")
    if event_type == "buying_request.expiring_soon":
        return Email(to, f"Buying request for {crop} expires soon",
                     f"{hi}Your buying request for {crop} expires on {_when(payload.get('expires_at'), tz)}. Renew it "
                     "with new dates to keep buying.", f"{console_url}/buyer/requests/new?renew={rid}", "Renew request")
    if event_type == "buying_request.expired":
        return Email(to, f"Buying request for {crop} expired",
                     f"{hi}Your buying request for {crop} has expired and is no longer used for matching. You can "
                     "renew it with new dates.", f"{console_url}/buyer/requests/new?renew={rid}", "Renew request")
    if event_type == "match.digest":
        items = payload.get("items") or []
        n = payload.get("count") or len(items)
        groups: dict[str, list[dict]] = {}
        for i in items:
            groups.setdefault(str(i.get("request_id")), []).append(i)
        parts = []
        for rid_, group in groups.items():
            lines = "\n".join(f"- {i.get('quantity')} in {i.get('district')}, harvest {i.get('harvest')}" for i in group[:10])
            more = f"\n…and {len(group) - 10} more." if len(group) > 10 else ""
            parts.append(f"Your {group[0].get('crop')} request:\n{lines}{more}\n"
                         f"Open it: {console_url}/buyer/requests/{rid_}#matches")
        only = next(iter(groups)) if len(groups) == 1 else None
        return Email(to, f"{n} new farmer match{'es' if n != 1 else ''} for your buying requests",
                     f"{hi}Ezina found farmers whose crops match your buying requests.\n\n" + "\n\n".join(parts) +
                     "\n\nOpen the request and say whether you are interested in each farmer (under \"Matched "
                     "farmers\"). Contact details are shared once you and the farmer are both interested and the "
                     "Ezina team connects you.",
                     f"{console_url}/buyer/requests/{only}#matches" if only else f"{console_url}/buyer",
                     "View matches")
    if event_type == "match.connected":
        return Email(to, f"You're connected with a farmer for {crop}",
                     f"{hi}You and the farmer are both interested, so the Ezina team has connected you.\n\n"
                     f"Farmer: {payload.get('farmer_name')}\nPhone (WhatsApp): {payload.get('phone')}\n"
                     f"Crop: {crop}, {payload.get('quantity')}, harvest {payload.get('harvest')}\n\n"
                     "Please agree the details directly with the farmer.",
                     f"{console_url}/buyer/requests/{payload.get('request_id')}#matches", "View request")
    return None
