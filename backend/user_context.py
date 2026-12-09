"""
============================================================
CineMind — per-request user context
============================================================
A tiny immutable object plus a context variable so the chatbot
can read the authenticated user's PostgreSQL-backed preferences
and watchlist without importing the database layer itself.

When no context is set (guest requests, direct unit tests), the
chatbot keeps using the legacy JSON storage exactly as before.
============================================================
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass(frozen=True)
class UserContext:
    user_id: int
    preferences: dict = field(default_factory=dict)
    watchlist: list = field(default_factory=list)


_current: ContextVar[UserContext | None] = ContextVar(
    "cinemind_user_context", default=None
)


def current_user_context() -> UserContext | None:
    """Return the context bound to the current request/call, if any."""
    return _current.get()


def set_user_context(context: UserContext | None):
    """Bind a context and return the token needed to reset it."""
    return _current.set(context)


def reset_user_context(token) -> None:
    """Restore the previous context."""
    if token is not None:
        _current.reset(token)
