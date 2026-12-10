"""Account emails through Zoho SMTP (stdlib smtplib, in a thread). Without SMTP settings the email is written to the
log instead (local development), so the verification link can still be followed.

Messages are plain text plus a simple HTML part. Links point at the console (CONSOLE_URL).
"""
from __future__ import annotations

import asyncio
import html
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid

from app.config import Settings

log = logging.getLogger("ezina.core.mail")


@dataclass
class Email:
    to: str
    subject: str
    text: str
    link: str | None = None
    link_label: str | None = None


class Mailer:
    def __init__(self, settings: Settings):
        self.s = settings
        self.outbox: list[Email] = []  # what was sent (tests and the log-only mode read it)

    @property
    def configured(self) -> bool:
        return bool(self.s.zoho_smtp_host and self.s.zoho_smtp_user and self.s.zoho_smtp_app_password.get_secret_value())

    async def send(self, email: Email) -> bool:
        """True when handed to SMTP (or logged in development). Never raises: a failed email is logged."""
        self.outbox.append(email)
        if not self.configured:
            # development only (no SMTP): the link must be visible to follow it, so it is in the message itself
            log.warning("SMTP not configured, email NOT sent. To %s | %s | link: %s", email.to, email.subject,
                        email.link or "-")
            return True
        try:
            await asyncio.to_thread(self._send_sync, email)
            log.info("email sent", extra={"subject": email.subject})
            return True
        except Exception as e:
            # in the message itself so it shows with the default log format (no credentials are in these errors)
            log.error("email NOT sent: %s | %s: %s (check ZOHO_SMTP_* in .env; Zoho India uses smtp.zoho.in)",
                      email.subject, type(e).__name__, str(e)[:200])
            return False

    def _build(self, email: Email) -> EmailMessage:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.s.core_mail_from, email.to, email.subject
        msg["Message-ID"] = make_msgid(domain="ezina.ai")
        text = email.text + (f"\n\n{email.link}\n" if email.link else "") + "\n— Ezina\n"
        msg.set_content(text)
        button = (
            f'<p><a href="{html.escape(email.link)}" style="display:inline-block;padding:10px 18px;background:#d4370c;'
            f'color:#fff;border-radius:8px;text-decoration:none">{html.escape(email.link_label or "Open")}</a></p>'
            f'<p style="color:#5a6570;font-size:13px">Or copy this link: {html.escape(email.link)}</p>'
            if email.link else ""
        )
        body = "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in email.text.split("\n\n"))
        msg.add_alternative(
            f'<div style="font-family:Arial,sans-serif;color:#1d2a38;max-width:560px">{body}{button}'
            f'<p style="color:#5a6570">— Ezina</p></div>', subtype="html")
        return msg

    def _send_sync(self, email: Email) -> None:
        msg = self._build(email)
        ctx = ssl.create_default_context()
        password = self.s.zoho_smtp_app_password.get_secret_value()
        if self.s.zoho_smtp_port == 465:
            with smtplib.SMTP_SSL(self.s.zoho_smtp_host, 465, context=ctx, timeout=15) as smtp:
                smtp.login(self.s.zoho_smtp_user, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(self.s.zoho_smtp_host, self.s.zoho_smtp_port, timeout=15) as smtp:
                smtp.starttls(context=ctx)
                smtp.login(self.s.zoho_smtp_user, password)
                smtp.send_message(msg)


# ------------------------------------------------------------------ the emails
def verify_email(to: str, first_name: str, link: str, hours: int) -> Email:
    return Email(to, "Verify your email for Ezina",
                 f"Hi {first_name},\n\nWelcome to Ezina. Please confirm your email address to finish creating your "
                 f"account. The link works for {hours} hours.\n\nIf you didn't create an Ezina account, you can "
                 "ignore this email.", link, "Verify email")


def invite(to: str, first_name: str, link: str, hours: int) -> Email:
    return Email(to, "Your Ezina operations account",
                 f"Hi {first_name},\n\nAn Ezina administrator created an operations account for you. Set your "
                 f"password to sign in. The link works for {hours} hours.", link, "Set password")


def reset_password(to: str, first_name: str, link: str, hours: int) -> Email:
    return Email(to, "Reset your Ezina password",
                 f"Hi {first_name},\n\nWe received a request to reset your password. The link works for {hours} "
                 "hours. If you didn't ask for this, you can ignore this email; your password stays the same.",
                 link, "Reset password")


def buyer_status(to: str, first_name: str, status: str, note: str | None, link: str) -> Email:
    lines = {
        "needs_information": "The Ezina team needs a little more information to verify your business.",
        "verified": "Good news: your Ezina buyer account has been verified.",
        "rejected": "Sorry, we couldn't verify your Ezina buyer account.",
        "suspended": "Your Ezina buyer account has been suspended.",
        "verification_pending": "The Ezina team has started verifying your business details.",
    }
    text = f"Hi {first_name},\n\n{lines.get(status, 'Your Ezina buyer account status has changed.')}"
    if note:
        text += f"\n\nNote from the Ezina team: {note}"
    return Email(to, "Your Ezina buyer account", text, link, "Open Ezina")
