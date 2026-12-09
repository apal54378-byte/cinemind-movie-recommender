"""
============================================================
CineMind — transactional email (verification / password reset)
============================================================
Sending is optional. Configure SMTP_HOST (plus SMTP_USER /
SMTP_PASSWORD / SMTP_FROM) to deliver real mail. When SMTP is not
configured the link is written to the server log ONLY in
development; production never logs live tokens.

Environment:
    PUBLIC_BASE_URL   e.g. https://cinemind.example  (defaults to local)
    SMTP_HOST, SMTP_PORT (default 587), SMTP_USER, SMTP_PASSWORD
    SMTP_FROM         defaults to SMTP_USER
    SMTP_STARTTLS     default true; set false for plain relay
    SMTP_SSL          default false; set true for implicit TLS (465)
============================================================
"""

from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger("cinemind.email")

DEFAULT_BASE_URL = "http://127.0.0.1:8000"


def public_base_url() -> str:
    return os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/") or DEFAULT_BASE_URL


def _is_production() -> bool:
    return os.getenv("ENV", "development").strip().lower() == "production"


def account_link(kind: str, token: str) -> str:
    """Build the browser link the user clicks from their inbox."""
    return f"{public_base_url()}/?{kind}={token}"


def _smtp_settings() -> dict | None:
    host = os.getenv("SMTP_HOST", "").strip()
    if not host:
        return None
    try:
        port = int(os.getenv("SMTP_PORT", "587"))
    except ValueError:
        port = 587
    user = os.getenv("SMTP_USER", "").strip()
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": os.getenv("SMTP_PASSWORD", ""),
        "from": os.getenv("SMTP_FROM", "").strip() or user or "no-reply@cinemind.local",
        "starttls": os.getenv("SMTP_STARTTLS", "true").strip().lower()
        in {"1", "true", "yes", "on"},
        "ssl": os.getenv("SMTP_SSL", "false").strip().lower()
        in {"1", "true", "yes", "on"},
    }


def _send(to: str, subject: str, body: str) -> bool:
    settings = _smtp_settings()
    if settings is None:
        if _is_production():
            logger.warning("SMTP is not configured; transactional email was skipped.")
        return False

    message = EmailMessage()
    message["To"] = to
    message["From"] = settings["from"]
    message["Subject"] = subject
    message.set_content(body)
    try:
        if settings["ssl"]:
            server = smtplib.SMTP_SSL(settings["host"], settings["port"], timeout=15)
        else:
            server = smtplib.SMTP(settings["host"], settings["port"], timeout=15)
        with server:
            if settings["starttls"] and not settings["ssl"]:
                server.starttls()
            if settings["user"]:
                server.login(settings["user"], settings["password"])
            server.send_message(message)
        return True
    except Exception:  # noqa: BLE001 - never surface SMTP internals to clients
        logger.exception("Transactional email delivery failed.")
        return False


def send_verification_email(to: str, username: str, token: str) -> bool:
    link = account_link("verify", token)
    body = (
        f"Hi {username},\n\n"
        "Confirm your CineMind email address to finish setting up your account:\n\n"
        f"{link}\n\n"
        "This link expires in 24 hours. If you did not create this account, "
        "you can ignore this message.\n"
    )
    sent = _send(to, "Confirm your CineMind email", body)
    if not sent and not _is_production():
        # Local development convenience: the link goes to the server log,
        # never to the HTTP response.
        logger.warning("SMTP not configured. Verification link: %s", link)
    return sent


def send_password_reset_email(to: str, username: str, token: str) -> bool:
    link = account_link("reset", token)
    body = (
        f"Hi {username},\n\n"
        "We received a request to reset your CineMind password:\n\n"
        f"{link}\n\n"
        "This link expires in 1 hour. If you did not request it, simply "
        "ignore this email; your password stays unchanged.\n"
    )
    sent = _send(to, "Reset your CineMind password", body)
    if not sent and not _is_production():
        logger.warning("SMTP not configured. Password reset link: %s", link)
    return sent
