"""
============================================================
CineMind — PostgreSQL / SQLAlchemy 2.0 database setup
============================================================
A single place for the SQLAlchemy engine, session factory and
declarative base. Connection details come from environment
variables (loaded from .env when python-dotenv is available):

    DATABASE_URL       -> development database
    TEST_DATABASE_URL  -> separate test database

Nothing is hardcoded and no credential is ever printed. The
engine is created lazily so importing ``backend.app`` does not
open a database connection (and does not fail when the DB is
temporarily unavailable).
============================================================
"""

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# Load .env if python-dotenv is installed. Importing the app already
# does this, but keeping it here makes this module usable on its own.
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # pragma: no cover - dotenv is an optional convenience
    pass


class Base(DeclarativeBase):
    """Declarative base shared by every ORM model."""


_engine: Engine | None = None
_test_engine: Engine | None = None
_session_factory: sessionmaker | None = None


def _normalise_url(url: str) -> str:
    """Force SQLAlchemy to use the psycopg 3 driver.

    ``postgresql://`` and ``postgres://`` default to psycopg2 in
    SQLAlchemy, so we rewrite them to ``postgresql+psycopg://``.
    Other URLs (for example SQLite) are returned untouched.
    """
    value = url.strip()
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value[len("postgres://"):]
    if value.startswith("postgresql://"):
        return "postgresql+psycopg://" + value[len("postgresql://"):]
    return value


def database_url(required: bool = True) -> str | None:
    """Return the normalised DATABASE_URL, or None when not required."""
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        if required:
            raise RuntimeError(
                "DATABASE_URL is not set. Add it to .env (see .env.example) "
                "or export it before starting CineMind."
            )
        return None
    return _normalise_url(raw)


def test_database_url(required: bool = True) -> str | None:
    """Return the normalised TEST_DATABASE_URL."""
    raw = os.getenv("TEST_DATABASE_URL", "").strip()
    if not raw:
        if required:
            raise RuntimeError(
                "TEST_DATABASE_URL is not set. Add it to .env (see "
                ".env.example) before running database tests."
            )
        return None
    return _normalise_url(raw)


def _create_engine(url: str) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        future=True,
        connect_args={"connect_timeout": 5},
    )


def get_engine() -> Engine:
    """Lazily create (and cache) the development engine."""
    global _engine
    if _engine is None:
        _engine = _create_engine(database_url())
    return _engine


def get_test_engine() -> Engine:
    """Lazily create (and cache) the test engine."""
    global _test_engine
    if _test_engine is None:
        _test_engine = _create_engine(test_database_url())
    return _test_engine


def get_session_factory() -> sessionmaker:
    """Return the cached session factory bound to the development engine."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            expire_on_commit=False,
            future=True,
        )
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency: yield one session and always close it."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Context manager that commits on success and rolls back on error."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db(engine: Engine | None = None) -> None:
    """Create missing tables and apply safe additive profile columns."""
    from . import models  # noqa: F401  (registers the models on Base.metadata)

    target = engine or get_engine()
    Base.metadata.create_all(bind=target)
    if target.dialect.name == "postgresql":
        # create_all does not alter existing tables. Keep this migration
        # additive so existing account rows and related data remain intact.
        with target.begin() as conn:
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS full_name VARCHAR(120)"
            ))
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS bio VARCHAR(500)"
            ))
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_key VARCHAR(24) "
                "NOT NULL DEFAULT 'film'"
            ))
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ"
            ))
            conn.execute(text(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ"
            ))


def reset_engine() -> None:
    """Testing helper: dispose and forget cached engines/session factory."""
    global _engine, _test_engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    if _test_engine is not None:
        _test_engine.dispose()
    _engine = None
    _test_engine = None
    _session_factory = None


def mask_database_url(url: str | None = None) -> str:
    """Return a log-safe URL with the password replaced by ``***``."""
    raw = (url or os.getenv("DATABASE_URL") or "").strip()
    if not raw:
        return "(not set)"
    try:
        parts = urlsplit(_normalise_url(raw))
        userinfo = parts.username or ""
        if parts.password:
            userinfo = f"{userinfo}:***" if userinfo else ":***"
        netloc = f"{userinfo}@" if userinfo else ""
        netloc += parts.hostname or ""
        if parts.port:
            netloc += f":{parts.port}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    except Exception:  # pragma: no cover - defensive only
        return "(invalid database URL)"
