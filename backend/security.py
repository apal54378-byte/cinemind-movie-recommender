"""
============================================================
CineMind — Security primitives
============================================================
Small, dependency-light helpers shared by the authentication
layer and the tests:

- Argon2 password hashing / verification (via pwdlib).
- Password and username policy validation.
- Cryptographically secure session tokens.
- SHA-256 token hashing (only the hash is ever stored).
- CSRF token derivation bound to the raw session token.

Nothing in this module touches the database, prints credentials,
or logs secrets.
============================================================
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone

from pwdlib import PasswordHash

# ---- Policy constants -------------------------------------------------
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
USERNAME_MIN_LENGTH = 3
USERNAME_MAX_LENGTH = 50
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. -]*$")

DEFAULT_SESSION_MAX_AGE_SECONDS = 604800  # 7 days


class PasswordPolicyError(ValueError):
    """Raised when a password does not meet the approved policy."""


class UsernameValidationError(ValueError):
    """Raised when a username does not meet the approved policy."""


# ---- Password hashing ------------------------------------------------
_password_hasher = PasswordHash.recommended()
_dummy_hash: str | None = None
_dummy_lock = threading.Lock()


def hash_password(password: str) -> str:
    """Return an Argon2 hash for ``password``.

    Validation is intentionally separate so callers can return a
    field-specific error before spending time hashing.
    """
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Verify a password against a stored hash without leaking errors."""
    if not password_hash:
        return False
    try:
        return bool(_password_hasher.verify(password, password_hash))
    except Exception:
        # Malformed/legacy hash values must behave like a failed login.
        return False


def _get_dummy_hash() -> str:
    """Lazily build a real Argon2 hash used for timing equalisation."""
    global _dummy_hash
    if _dummy_hash is None:
        with _dummy_lock:
            if _dummy_hash is None:
                _dummy_hash = _password_hasher.hash(
                    secrets.token_urlsafe(32)
                )
    return _dummy_hash


def verify_password_or_dummy(password: str, password_hash: str | None) -> bool:
    """Verify a real hash, or do equivalent work for an unknown account."""
    if not password_hash:
        try:
            _password_hasher.verify(password, _get_dummy_hash())
        except Exception:
            pass
        return False
    return verify_password(password, password_hash)


# ---- Password / username policy --------------------------------------
def validate_password(password: str) -> str:
    """Validate and return ``password`` unchanged.

    Policy (approved): 8-128 characters, at least one letter and
    at least one digit. Spaces are allowed inside the password.
    """
    if not isinstance(password, str):
        raise PasswordPolicyError("Password must be text.")
    if len(password) < PASSWORD_MIN_LENGTH:
        raise PasswordPolicyError(
            f"Password must be at least {PASSWORD_MIN_LENGTH} characters."
        )
    if len(password) > PASSWORD_MAX_LENGTH:
        raise PasswordPolicyError(
            f"Password must be at most {PASSWORD_MAX_LENGTH} characters."
        )
    if not any(ch.isalpha() for ch in password):
        raise PasswordPolicyError("Password must contain at least one letter.")
    if not any(ch.isdigit() for ch in password):
        raise PasswordPolicyError("Password must contain at least one digit.")
    return password


def validate_username(username: str) -> str:
    """Validate and return the trimmed username."""
    if not isinstance(username, str):
        raise UsernameValidationError("Username must be text.")
    value = username.strip()
    if len(value) < USERNAME_MIN_LENGTH:
        raise UsernameValidationError(
            f"Username must be at least {USERNAME_MIN_LENGTH} characters."
        )
    if len(value) > USERNAME_MAX_LENGTH:
        raise UsernameValidationError(
            f"Username must be at most {USERNAME_MAX_LENGTH} characters."
        )
    if not USERNAME_PATTERN.match(value):
        raise UsernameValidationError(
            "Username may contain letters, numbers, spaces, dots, "
            "underscores and hyphens, and must start with a letter or number."
        )
    return value


def normalise_email(email: str) -> str:
    """Emails are stored and compared in lowercase."""
    return str(email).strip().lower()


def username_key(username: str) -> str:
    """Case-insensitive key that matches PostgreSQL ``lower()``."""
    return str(username).strip().lower()


# ---- Session tokens ---------------------------------------------------
def generate_session_token() -> str:
    """Return a 256-bit URL-safe session token (raw; never stored)."""
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    """Return the SHA-256 hex digest stored in ``sessions.token_hash``."""
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def session_max_age_seconds() -> int:
    """Read SESSION_MAX_AGE_SECONDS with a safe fallback."""
    raw = os.getenv("SESSION_MAX_AGE_SECONDS", "").strip()
    if not raw:
        return DEFAULT_SESSION_MAX_AGE_SECONDS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_SESSION_MAX_AGE_SECONDS
    # Keep the value sane: 1 minute .. 30 days.
    return max(60, min(value, 30 * 24 * 60 * 60))


def session_expiry(now: datetime | None = None) -> datetime:
    """Return an aware UTC expiry timestamp."""
    current = now or datetime.now(timezone.utc)
    return current + timedelta(seconds=session_max_age_seconds())


# ---- CSRF -------------------------------------------------------------
_csrf_secret: bytes | None = None
_csrf_lock = threading.Lock()


def _get_csrf_secret() -> bytes:
    """Return a stable per-process CSRF secret.

    Production deployments should set CSRF_SECRET (or SECRET_KEY).
    Without it a random per-process secret is generated, which is
    safe but invalidates outstanding CSRF tokens on restart.
    """
    global _csrf_secret
    if _csrf_secret is None:
        with _csrf_lock:
            if _csrf_secret is None:
                configured = (
                    os.getenv("CSRF_SECRET", "").strip()
                    or os.getenv("SECRET_KEY", "").strip()
                )
                _csrf_secret = (
                    configured.encode("utf-8")
                    if configured
                    else secrets.token_bytes(32)
                )
    return _csrf_secret


def csrf_token_for_session(session_token: str) -> str:
    """Derive a CSRF token bound to one raw session token."""
    return hmac.new(
        _get_csrf_secret(),
        str(session_token).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def constant_time_equal(left: str | None, right: str | None) -> bool:
    """Constant-time comparison that tolerates missing values."""
    if not left or not right:
        return False
    return hmac.compare_digest(str(left), str(right))
