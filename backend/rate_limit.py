"""
============================================================
CineMind — in-process rate limiting
============================================================
Small sliding-window counter used to slow down credential
stuffing and registration abuse. It is intentionally dependency
free and process-local: a multi-worker deployment should put a
shared limiter (Redis, gateway) in front of it.

Keys combine a scope with a caller-derived identifier, e.g.
``login:203.0.113.5:person@example.com``.
============================================================
"""

from __future__ import annotations

import math
import os
import threading
import time

_events: dict[str, list[float]] = {}
_lock = threading.Lock()

# Test hook: lets tests drive a virtual clock without sleeping.
_clock = time.monotonic


def _configured(scope: str, default_limit: int, default_window: int) -> tuple[int, int]:
    prefix = f"RATE_LIMIT_{scope.upper()}_"
    try:
        limit = int(os.getenv(prefix + "LIMIT", str(default_limit)))
    except ValueError:
        limit = default_limit
    try:
        window = int(os.getenv(prefix + "WINDOW_SECONDS", str(default_window)))
    except ValueError:
        window = default_window
    return max(1, limit), max(1, window)


def retry_after(
    scope: str,
    key: str,
    default_limit: int,
    default_window: int,
) -> int:
    """Return seconds to wait when the bucket is full, else 0."""
    limit, window = _configured(scope, default_limit, default_window)
    now = _clock()
    bucket_key = f"{scope}:{key}"
    with _lock:
        events = [stamp for stamp in _events.get(bucket_key, []) if now - stamp < window]
        _events[bucket_key] = events
        if len(events) >= limit:
            return max(1, math.ceil(window - (now - events[0])))
    return 0


def record(scope: str, key: str, default_window: int) -> None:
    """Record one failed attempt and drop stale entries."""
    _, window = _configured(scope, 1, default_window)
    now = _clock()
    bucket_key = f"{scope}:{key}"
    with _lock:
        events = [stamp for stamp in _events.get(bucket_key, []) if now - stamp < window]
        events.append(now)
        _events[bucket_key] = events[-200:]


def reset(scope: str, key: str) -> None:
    """Forget a bucket (used after a successful authentication)."""
    with _lock:
        _events.pop(f"{scope}:{key}", None)


def clear_all() -> None:
    """Testing helper: drop every tracked bucket."""
    with _lock:
        _events.clear()


def client_key(request) -> str:
    """Prefer the proxy-reported client address, falling back to the socket."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64] or "unknown"
    client = getattr(request, "client", None)
    host = getattr(client, "host", "") if client else ""
    return str(host or "unknown")[:64]
