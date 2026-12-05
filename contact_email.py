# import smtplib, os
# from email.message import EmailMessage

# msg = EmailMessage()
# msg["From"] = "Jane via Ezina Website <noreply@ezina.ai>"            # must be your Zoho address or alias
# msg["To"] = "chitta@ezina.ai"
# msg["Reply-To"] = "visitor@gmail.com"
# msg["Subject"] = "[Ezina website] New enquiry"
# msg.set_content("test message from noreply")

# with smtplib.SMTP_SSL("smtp.zoho.in", 465) as s:   # use your region's server
#     s.login("chitta@ezina.ai", "ewUcDxYKGqEL")
#     s.send_message(msg)

##############

"""
Send a contact-form enquiry email through Zoho SMTP.

Settings come from .env (never hard-code the password):
    ZOHO_SMTP_HOST=smtp.zoho.in
    ZOHO_SMTP_PORT=465
    ZOHO_SMTP_USER=chitta@ezina.ai          # mailbox you log in with
    ZOHO_SMTP_APP_PASSWORD=...              # Zoho app password
    CONTACT_FROM_EMAIL=noreply@ezina.ai     # alias shown as the sender
    CONTACT_TO_EMAIL=chitta@ezina.ai        # where enquiries arrive (comma-separate for several)

Usage:
    from contact_email import send_contact_email
    send_contact_email(first_name="Jane", last_name="Doe", email="jane@abcfoods.com",
                       company="ABC Foods", message="We need 2 tonnes of tomatoes.",
                       phone="+267 71 234 567")
"""

from __future__ import annotations

import os
import re
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name(".env"))
except ImportError:
    pass

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_LEN = {"first_name": 100, "last_name": 100, "company": 200, "phone": 40, "email": 254, "message": 2000}


class ContactFormError(ValueError):
    """Raised when the submitted form data is invalid."""


def _clean_line(value: str | None, field: str) -> str:
    """Single-line field: trim, remove line breaks (prevents email header injection), limit length."""
    value = re.sub(r"[\r\n\t]+", " ", (value or "")).strip()
    if len(value) > MAX_LEN[field]:
        raise ContactFormError(f"{field} is too long")
    return value


def _clean_message(value: str | None) -> str:
    value = (value or "").replace("\r\n", "\n").strip()
    if len(value) > MAX_LEN["message"]:
        raise ContactFormError("message is too long")
    return value


def build_contact_email(first_name: str, last_name: str, email: str, company: str,
                        message: str, phone: str | None = None,
                        page_url: str | None = None) -> EmailMessage:
    """Validate the form values and build the email (without sending it)."""
    first = _clean_line(first_name, "first_name")
    last = _clean_line(last_name, "last_name")
    mail = _clean_line(email, "email")
    comp = _clean_line(company, "company")
    tel = _clean_line(phone, "phone")
    body = _clean_message(message)

    if not first or not last:
        raise ContactFormError("first and last name are required")
    if not EMAIL_RE.match(mail):
        raise ContactFormError("a valid email address is required")
    if not body:
        raise ContactFormError("message is required")

    full_name = f"{first} {last}"
    from_addr = os.environ["CONTACT_FROM_EMAIL"]
    to_addrs = [a.strip() for a in os.environ["CONTACT_TO_EMAIL"].split(",") if a.strip()]

    msg = EmailMessage()
    # formataddr quotes the display name safely, even if it contains commas or quotes
    msg["From"] = formataddr((f"{full_name} via Ezina Website", from_addr))
    msg["To"] = ", ".join(to_addrs)
    msg["Reply-To"] = formataddr((full_name, mail))     # "Reply" goes straight to the visitor
    subject_company = f", {comp}" if comp else ""
    msg["Subject"] = f"[Ezina website] New enquiry: {full_name}{subject_company}"
    msg["Message-ID"] = make_msgid(domain=from_addr.split("@")[-1])

    lines = [
        "New enquiry from the Ezina website",
        "",
        f"Name:     {full_name}",
        f"Email:    {mail}",
    ]
    if tel:                                             # phone only if provided
        lines.append(f"Phone:    {tel}")
    if comp:
        lines.append(f"Company:  {comp}")
    lines += [
        "",
        "Message:",
        body,
        "",
        "---",
        f"Received: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
    ]
    if page_url:
        lines.append(f"Page: {_clean_line(page_url, 'company')}")
    lines.append("Reply to this email to answer the visitor directly.")

    msg.set_content("\n".join(lines))
    return msg


def send_contact_email(first_name: str, last_name: str, email: str, company: str,
                       message: str, phone: str | None = None,
                       page_url: str | None = None) -> None:
    """Validate, build and send the enquiry email via Zoho SMTP."""
    msg = build_contact_email(first_name, last_name, email, company, message, phone, page_url)
    host = os.environ.get("ZOHO_SMTP_HOST", "smtp.zoho.in")
    port = int(os.environ.get("ZOHO_SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(host, port, timeout=20) as s:
        s.login(os.environ["ZOHO_SMTP_USER"], os.environ["ZOHO_SMTP_APP_PASSWORD"])
        s.send_message(msg)


if __name__ == "__main__":
    # Quick manual test: python contact_email.py
    send_contact_email(
        first_name="Jane",
        last_name="Doe",
        email="jane@abcfoods.com",
        company="ABC Foods",
        phone="+267 71 234 567",          
        message="We need 2 tonnes of Grade A tomatoes every month.",
    )
    