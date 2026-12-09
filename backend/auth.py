"""
============================================================
CineMind — Authentication API
============================================================
Endpoints:
    POST /auth/register -> create an account + session
    POST /auth/login    -> verify credentials + session
    POST /auth/logout   -> revoke the current session
    GET  /auth/me       -> current user + CSRF token
    GET  /auth/sessions -> safe metadata for the current user's sessions
    POST /auth/change-password -> reauthenticate, rotate session, revoke others
    POST /auth/logout-all -> revoke every session for the current user
    POST /auth/delete-account -> reauthenticate and delete current account

Security properties:
- Argon2 password hashes only; plaintext passwords are never stored.
- Only SHA-256 session-token hashes are stored in PostgreSQL.
- Raw session tokens live in an HttpOnly, SameSite=Lax cookie.
- Cookie CSRF protection is required for authenticated mutations.
- Login failures are generic and timing-equalised for unknown emails.
- Database errors are never returned to clients.
============================================================
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from sqlalchemy import delete, desc, func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from . import emailer, rate_limit, security
from .db import get_db
from .models import EmailToken, User, UserSession
from .storage import reset_guest_db, set_guest_db

DEFAULT_SESSION_COOKIE = "cinemind_session"
DEFAULT_CSRF_COOKIE = "cinemind_csrf"

router = APIRouter(prefix="/auth", tags=["auth"])


# ------------------------------------------------------------------
# Configuration helpers (read lazily so tests can override env vars)
# ------------------------------------------------------------------
def session_cookie_name() -> str:
    return os.getenv("SESSION_COOKIE_NAME", "").strip() or DEFAULT_SESSION_COOKIE


def csrf_cookie_name() -> str:
    return os.getenv("CSRF_COOKIE_NAME", "").strip() or DEFAULT_CSRF_COOKIE


def cookie_secure() -> bool:
    # HTTPS is mandatory for cookies in production, even if a stale or
    # misconfigured local-development value says otherwise.
    if os.getenv("ENV", "development").strip().lower() == "production":
        return True
    return os.getenv("COOKIE_SECURE", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


# ------------------------------------------------------------------
# Request / response schemas
# ------------------------------------------------------------------
class RegisterRequest(BaseModel):
    email: EmailStr
    username: str = Field(min_length=security.USERNAME_MIN_LENGTH,
                          max_length=security.USERNAME_MAX_LENGTH)
    password: str = Field(min_length=security.PASSWORD_MIN_LENGTH,
                          max_length=security.PASSWORD_MAX_LENGTH)

    @field_validator("username")
    @classmethod
    def _username_policy(cls, value: str) -> str:
        return security.validate_username(value)

    @field_validator("password")
    @classmethod
    def _password_policy(cls, value: str) -> str:
        return security.validate_password(value)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=security.PASSWORD_MAX_LENGTH)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=security.PASSWORD_MAX_LENGTH)
    new_password: str = Field(
        min_length=security.PASSWORD_MIN_LENGTH,
        max_length=security.PASSWORD_MAX_LENGTH,
    )
    confirm_password: str = Field(min_length=1, max_length=security.PASSWORD_MAX_LENGTH)

    @field_validator("new_password")
    @classmethod
    def _new_password_policy(cls, value: str) -> str:
        return security.validate_password(value)

    @model_validator(mode="after")
    def _passwords_match(self):
        if self.new_password != self.confirm_password:
            raise ValueError("New password and confirmation do not match.")
        return self


class DeleteAccountRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=security.PASSWORD_MAX_LENGTH)
    confirmation: str = Field(min_length=1, max_length=32)

    @field_validator("confirmation")
    @classmethod
    def _explicit_confirmation(cls, value: str) -> str:
        if value != "DELETE MY ACCOUNT":
            raise ValueError("Type DELETE MY ACCOUNT to confirm account deletion.")
        return value


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=16, max_length=512)
    new_password: str = Field(
        min_length=security.PASSWORD_MIN_LENGTH,
        max_length=security.PASSWORD_MAX_LENGTH,
    )
    confirm_password: str = Field(min_length=1, max_length=security.PASSWORD_MAX_LENGTH)

    @field_validator("new_password")
    @classmethod
    def _new_password_policy(cls, value: str) -> str:
        return security.validate_password(value)

    @model_validator(mode="after")
    def _passwords_match(self):
        if self.new_password != self.confirm_password:
            raise ValueError("New password and confirmation do not match.")
        return self


class EmailTokenConfirm(BaseModel):
    token: str = Field(min_length=16, max_length=512)


class UserOut(BaseModel):
    id: int
    email: str
    username: str
    created_at: datetime
    full_name: str | None = None
    avatar_key: str = "film"
    last_login_at: datetime | None = None
    email_verified: bool = False

    model_config = {"from_attributes": True}


class AuthResponse(BaseModel):
    user: UserOut
    csrf_token: str
    verification_sent: bool | None = None
    already_verified: bool | None = None


# ------------------------------------------------------------------
# Cookie helpers
# ------------------------------------------------------------------
def _cookie_kwargs(max_age: int) -> dict:
    return {
        "max_age": max_age,
        "httponly": True,
        "secure": cookie_secure(),
        "samesite": "lax",
        "path": "/",
    }


def set_auth_cookies(response: Response, raw_token: str, csrf_token: str) -> None:
    max_age = security.session_max_age_seconds()
    response.set_cookie(
        session_cookie_name(), raw_token, **_cookie_kwargs(max_age)
    )
    response.set_cookie(
        csrf_cookie_name(), csrf_token, **_cookie_kwargs(max_age)
    )


def clear_auth_cookies(response: Response) -> None:
    max_age = security.session_max_age_seconds()
    response.set_cookie(
        session_cookie_name(), "", **_cookie_kwargs(0)
    )
    response.set_cookie(
        csrf_cookie_name(), "", **_cookie_kwargs(0)
    )


# ------------------------------------------------------------------
# Session helpers
# ------------------------------------------------------------------
def raw_session_token(request: Request) -> str | None:
    """Read the raw session token from the cookie or Bearer header."""
    token = request.cookies.get(session_cookie_name())
    if token:
        return token
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        value = header[7:].strip()
        return value or None
    return None


async def get_optional_db(request: Request):
    """Open PostgreSQL for authenticated requests or migrated guest state."""
    token_present = bool(raw_session_token(request))
    guest_mode = os.getenv("GUEST_STORAGE_BACKEND", "").strip().lower()
    database_configured = bool(os.getenv("DATABASE_URL", "").strip())
    if not token_present and guest_mode == "json" and database_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Guest JSON is a pre-migration snapshot. "
                "Use PostgreSQL guest storage or remove DATABASE_URL."
            ),
        )
    use_guest_db = guest_mode == "postgres" or database_configured
    if not token_present and not use_guest_db:
        storage_token = set_guest_db(None)
        try:
            yield None
        finally:
            reset_guest_db(storage_token)
        return
    if not token_present and not database_configured:
        if guest_mode == "postgres":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Shared guest storage requires DATABASE_URL.",
            )
        yield None
        return
    # Respect FastAPI dependency overrides (notably the test-only database
    # session) for both account-scoped and shared guest-state requests.
    db_dependency = request.app.dependency_overrides.get(get_db, get_db)
    dependency = db_dependency()
    if hasattr(dependency, "__next__"):
        db = next(dependency)
        close_dependency = True
    else:
        # A simple object-returning dependency override is also valid in
        # small tests and embedded applications.
        db = dependency
        close_dependency = False
    storage_token = set_guest_db(db)
    try:
        yield db
    finally:
        reset_guest_db(storage_token)
        if close_dependency:
            try:
                next(dependency)
            except StopIteration:
                pass


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _issue_session(
    db: Session, request: Request, user: User
) -> tuple[str, str]:
    """Create a DB session row and return (raw_token, csrf_token)."""
    raw_token = security.generate_session_token()
    token_hash = security.hash_session_token(raw_token)
    user_agent = (request.headers.get("user-agent") or "").strip()[:1000] or None
    db.add(
        UserSession(
            token_hash=token_hash,
            user_id=user.id,
            expires_at=security.session_expiry(),
            user_agent=user_agent,
        )
    )
    db.commit()
    return raw_token, security.csrf_token_for_session(raw_token)


def revoke_session(db: Session, raw_token: str | None) -> None:
    if not raw_token:
        return
    token_hash = security.hash_session_token(raw_token)
    db.execute(delete(UserSession).where(UserSession.token_hash == token_hash))
    db.commit()


# ------------------------------------------------------------------
# Email verification / password reset tokens
# ------------------------------------------------------------------
_EMAIL_TOKEN_TTL = {
    "verify": timedelta(hours=24),
    "reset": timedelta(hours=1),
}


def _email_token_hash(raw_token: str) -> str:
    return security.hash_session_token(raw_token)


def _issue_email_token(db: Session, user_id: int, kind: str) -> str:
    """Replace any pending token of this kind and return the raw token."""
    if kind not in _EMAIL_TOKEN_TTL:
        raise ValueError("Unsupported email token kind.")
    raw_token = security.generate_session_token()
    now = datetime.now(timezone.utc)
    db.execute(
        delete(EmailToken).where(
            EmailToken.user_id == user_id,
            EmailToken.kind == kind,
            EmailToken.used_at.is_(None),
        )
    )
    db.add(
        EmailToken(
            user_id=user_id,
            kind=kind,
            token_hash=_email_token_hash(raw_token),
            expires_at=now + _EMAIL_TOKEN_TTL[kind],
        )
    )
    db.commit()
    return raw_token


def _consume_email_token(db: Session, raw_token: str, kind: str) -> EmailToken | None:
    """Validate and single-use ``raw_token``; return the row or ``None``."""
    token_hash = _email_token_hash(raw_token)
    row = db.scalar(
        select(EmailToken)
        .where(EmailToken.token_hash == token_hash, EmailToken.kind == kind)
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    if row is None or row.used_at is not None:
        return None
    if _as_aware_utc(row.expires_at) <= now:
        return None
    row.used_at = now
    db.commit()
    return row


def _raise_rate_limited(retry_seconds: int) -> None:
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"Too many attempts. Try again in {retry_seconds} seconds.",
        headers={"Retry-After": str(retry_seconds)},
    )


def get_optional_user(
    request: Request, db: Session | None = Depends(get_optional_db)
) -> User | None:
    """FastAPI dependency: return the authenticated user, or None."""
    raw_token = raw_session_token(request)
    if not raw_token:
        return None

    # A token always causes get_optional_db to provide a session. Keep this
    # guard defensive for direct calls and dependency overrides.
    if db is None:
        return None
    token_hash = security.hash_session_token(raw_token)
    try:
        session_row = db.scalar(
            select(UserSession).where(UserSession.token_hash == token_hash)
        )
        if session_row is None:
            return None
        if _as_aware_utc(session_row.expires_at) <= datetime.now(timezone.utc):
            db.delete(session_row)
            db.commit()
            return None
        user = db.get(User, session_row.user_id)
        if user is None:
            db.delete(session_row)
            db.commit()
            return None
        return user
    except SQLAlchemyError:
        # Never leak internals. Guests are unaffected because they have no
        # session token; an authenticated request must not silently fall
        # back to guest/legacy JSON when PostgreSQL is unavailable.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account data is temporarily unavailable.",
        )


def get_current_user(
    user: User | None = Depends(get_optional_user),
) -> User:
    """FastAPI dependency: require a valid authenticated session."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Cookie"},
        )
    return user


def require_csrf(request: Request) -> None:
    """Validate the double-submit CSRF token for cookie-authenticated writes.

    Bearer-token requests are not cookie-authenticated, so CSRF does
    not apply to them. Guest/legacy requests have no session cookie
    and are handled by the legacy JSON path.
    """
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    if not request.cookies.get(session_cookie_name()):
        return
    cookie_value = request.cookies.get(csrf_cookie_name())
    header_value = request.headers.get("x-csrf-token")
    if not security.constant_time_equal(cookie_value, header_value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed. Refresh the page and try again.",
        )


def current_csrf_token(request: Request) -> str:
    raw_token = raw_session_token(request) or ""
    return security.csrf_token_for_session(raw_token)


def _set_csrf_cookie(response: Response, csrf_token: str) -> None:
    response.set_cookie(
        csrf_cookie_name(),
        csrf_token,
        **_cookie_kwargs(security.session_max_age_seconds()),
    )


# ------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------
@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    email = security.normalise_email(str(payload.email))
    username = security.validate_username(payload.username)

    ip_key = rate_limit.client_key(request)
    retry = rate_limit.retry_after("register", ip_key, 10, 3600)
    if retry:
        _raise_rate_limited(retry)
    rate_limit.record("register", ip_key, 3600)

    try:
        email_taken = db.scalar(
            select(User.id).where(func.lower(User.email) == email)
        )
        username_taken = db.scalar(
            select(User.id).where(
                func.lower(User.username) == security.username_key(username)
            )
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Registration is temporarily unavailable.",
        )

    if email_taken or username_taken:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email or username is already registered.",
        )

    user = User(
        email=email,
        username=username,
        password_hash=security.hash_password(payload.password),
        last_login_at=datetime.now(timezone.utc),
    )
    db.add(user)
    try:
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email or username is already registered.",
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Registration is temporarily unavailable.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    raw_token, csrf_token = _issue_session(db, request, user)
    set_auth_cookies(response, raw_token, csrf_token)
    verification_sent = False
    try:
        verify_token = _issue_email_token(db, user.id, "verify")
        verification_sent = emailer.send_verification_email(
            user.email, user.username, verify_token
        )
    except Exception:  # noqa: BLE001 - registration must not fail on email
        db.rollback()
    return {
        "user": user,
        "csrf_token": csrf_token,
        "verification_sent": verification_sent,
    }


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    email = security.normalise_email(str(payload.email))
    ip_key = rate_limit.client_key(request)
    for bucket, limit in ((f"ip:{ip_key}", 30), (f"email:{email}", 8)):
        retry = rate_limit.retry_after("login", bucket, limit, 300)
        if retry:
            _raise_rate_limited(retry)
    try:
        user = db.scalar(
            select(User).where(func.lower(User.email) == email)
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Login is temporarily unavailable.",
        )

    stored_hash = user.password_hash if user is not None else None
    if not security.verify_password_or_dummy(payload.password, stored_hash):
        rate_limit.record("login", f"ip:{ip_key}", 300)
        rate_limit.record("login", f"email:{email}", 300)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Cookie"},
        )

    rate_limit.reset("login", f"email:{email}")
    user.last_login_at = datetime.now(timezone.utc)
    raw_token, csrf_token = _issue_session(db, request, user)
    set_auth_cookies(response, raw_token, csrf_token)
    return {"user": user, "csrf_token": csrf_token}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    require_csrf(request)
    try:
        revoke_session(db, raw_session_token(request))
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Session revocation is temporarily unavailable.",
        ) from exc
    clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/sessions")
def list_sessions(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """List safe session metadata for the authenticated account only."""
    current_hash = security.hash_session_token(raw_session_token(request) or "")
    rows = db.scalars(
        select(UserSession)
        .where(
            UserSession.user_id == user.id,
            UserSession.expires_at > datetime.now(timezone.utc),
        )
        .order_by(desc(UserSession.created_at))
        .limit(50)
    ).all()
    return {
        "sessions": [
            {
                "created_at": row.created_at,
                "expires_at": row.expires_at,
                "device": "".join(
                    char for char in (row.user_agent or "Browser session")
                    if char.isprintable()
                )[:240],
                "is_current": security.constant_time_equal(
                    row.token_hash, current_hash
                ),
            }
            for row in rows
        ],
        "truncated": len(rows) == 50,
    }


@router.post("/change-password")
def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Reauthenticate, rotate the current session, and revoke all old sessions."""
    require_csrf(request)
    current = db.get(User, user.id)
    if current is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    if not security.verify_password(payload.current_password, current.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if security.verify_password(payload.new_password, current.password_hash):
        raise HTTPException(
            status_code=400,
            detail="Choose a new password different from your current password.",
        )

    raw_token = security.generate_session_token()
    csrf_token = security.csrf_token_for_session(raw_token)
    user_agent = (request.headers.get("user-agent") or "").strip()[:1000] or None
    current.password_hash = security.hash_password(payload.new_password)
    db.execute(delete(UserSession).where(UserSession.user_id == current.id))
    db.add(
        UserSession(
            token_hash=security.hash_session_token(raw_token),
            user_id=current.id,
            expires_at=security.session_expiry(),
            user_agent=user_agent,
        )
    )
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password could not be changed right now.",
        ) from exc
    set_auth_cookies(response, raw_token, csrf_token)
    return {"ok": True, "csrf_token": csrf_token}


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Revoke every session for the current account, including this one."""
    require_csrf(request)
    try:
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Sessions could not be revoked right now.",
        ) from exc
    clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/delete-account", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    payload: DeleteAccountRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Delete the authenticated account after password + explicit confirmation."""
    require_csrf(request)
    current = db.get(User, user.id)
    if current is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    if not security.verify_password(payload.current_password, current.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    try:
        # ON DELETE CASCADE removes this user's sessions, watchlist,
        # preferences, and activity. Shared guest_state and movie assets
        # have no user foreign key and are intentionally untouched.
        db.delete(current)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account could not be deleted right now.",
        ) from exc
    clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=AuthResponse)
def me(
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
):
    csrf_token = current_csrf_token(request)
    _set_csrf_cookie(response, csrf_token)
    return {"user": user, "csrf_token": csrf_token}


# ------------------------------------------------------------------
# Email verification / password reset
# ------------------------------------------------------------------
@router.post("/verify-email/confirm")
def confirm_email(
    payload: EmailTokenConfirm,
    request: Request,
    db: Session = Depends(get_db),
):
    """Consume a verification token and mark the account's email verified."""
    ip_key = rate_limit.client_key(request)
    retry = rate_limit.retry_after("email_token", ip_key, 15, 900)
    if retry:
        _raise_rate_limited(retry)

    try:
        row = _consume_email_token(db, payload.token, "verify")
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email verification is temporarily unavailable.",
        )
    if row is None:
        rate_limit.record("email_token", ip_key, 900)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This verification link is invalid or has expired.",
        )
    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="This account no longer exists.")
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(timezone.utc)
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Email verification is temporarily unavailable.",
            )
    return {"ok": True, "email_verified": True}


@router.post("/verify-email/resend")
def resend_verification(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Re-send the verification link for the signed-in account."""
    require_csrf(request)
    if user.email_verified_at is not None:
        return {"ok": True, "already_verified": True, "sent": False}

    retry = rate_limit.retry_after("verify_resend", str(user.id), 3, 600)
    if retry:
        _raise_rate_limited(retry)
    rate_limit.record("verify_resend", str(user.id), 600)
    try:
        raw_token = _issue_email_token(db, user.id, "verify")
        sent = emailer.send_verification_email(user.email, user.username, raw_token)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Verification email could not be prepared right now.",
        )
    return {"ok": True, "already_verified": False, "sent": sent}


@router.post("/password-reset/request")
def request_password_reset(
    payload: PasswordResetRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Send a reset link if the account exists (never reveals which)."""
    ip_key = rate_limit.client_key(request)
    email = security.normalise_email(str(payload.email))
    for bucket, limit, window in (
        (f"ip:{ip_key}", 10, 900),
        (f"email:{email}", 5, 900),
    ):
        retry = rate_limit.retry_after("password_reset", bucket, limit, window)
        if retry:
            _raise_rate_limited(retry)
    rate_limit.record("password_reset", f"ip:{ip_key}", 900)
    rate_limit.record("password_reset", f"email:{email}", 900)

    try:
        user = db.scalar(select(User).where(func.lower(User.email) == email))
        if user is not None:
            raw_token = _issue_email_token(db, user.id, "reset")
            emailer.send_password_reset_email(user.email, user.username, raw_token)
    except SQLAlchemyError:
        # Keep the response identical to avoid account enumeration.
        db.rollback()

    return {
        "ok": True,
        "message": (
            "If an account exists for that email, a reset link has been sent."
        ),
    }


@router.post("/password-reset/confirm")
def confirm_password_reset(
    payload: PasswordResetConfirm,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Set a new password from a valid token and revoke every session."""
    ip_key = rate_limit.client_key(request)
    retry = rate_limit.retry_after("reset_confirm", ip_key, 15, 900)
    if retry:
        _raise_rate_limited(retry)

    try:
        row = _consume_email_token(db, payload.token, "reset")
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset is temporarily unavailable.",
        )
    if row is None:
        rate_limit.record("reset_confirm", ip_key, 900)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This reset link is invalid or has expired.",
        )

    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="This account no longer exists.")
    if security.verify_password(payload.new_password, user.password_hash):
        raise HTTPException(
            status_code=400,
            detail="Choose a new password different from your current password.",
        )

    user.password_hash = security.hash_password(payload.new_password)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset is temporarily unavailable.",
        )
    clear_auth_cookies(response)
    return {"ok": True, "message": "Password updated. Please sign in again."}
