"""
============================================================
CineMind — database initialization / schema smoke test
============================================================
Usage (from the project root):

    python -m backend.init_db
    python -m backend.init_db --check
    python -m backend.init_db --smoke
    python -m backend.init_db --test --smoke   # uses TEST_DATABASE_URL
    python -m backend.init_db --url "postgresql+psycopg://..."
    python -m backend.init_db --drop --yes   # test DB only

By default this reads DATABASE_URL from .env. It never prints the
password: only a masked URL is shown.
============================================================
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session as OrmSession

from .db import (
    Base,
    get_engine,
    init_db,
    mask_database_url,
    reset_engine,
    test_database_url,
)

EXPECTED_TABLES = {
    "users",
    "sessions",
    "watchlist",
    "preferences",
    "activity_events",
    "guest_state",
}


def _print_header(title: str) -> None:
    print("\n" + title)
    print("-" * len(title))


def _connection_report(engine: Engine) -> str:
    with engine.connect() as conn:
        version = conn.execute(text("SELECT version()")).scalar_one()
        database = conn.execute(text("SELECT current_database()")).scalar_one()
        user = conn.execute(text("SELECT current_user")).scalar_one()
    print(f"Database : {database}")
    print(f"User     : {user}")
    print(f"Server   : {version.split(',')[0]}")
    return database


def _table_report(engine: Engine) -> bool:
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    _print_header("Tables")
    for name in sorted(EXPECTED_TABLES):
        columns = inspector.get_columns(name) if name in existing else []
        detail = ", ".join(c["name"] for c in columns) if columns else "(missing)"
        mark = "OK " if name in existing else "ERR"
        print(f"[{mark}] {name}: {detail}")

    missing = EXPECTED_TABLES - existing
    if missing:
        print(f"\nMissing tables: {', '.join(sorted(missing))}")
        return False

    # Verify the constraints/indexes that matter most to the auth design.
    _print_header("Key constraints")
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT conrelid::regclass::text AS table_name,
                       conname,
                       contype
                FROM pg_constraint
                WHERE conrelid::regclass::text IN
                      ('users', 'sessions', 'watchlist', 'preferences', 'activity_events', 'guest_state')
                ORDER BY table_name, conname
                """
            )
        ).all()
    for table_name, conname, contype in rows:
        print(f"{table_name:16} {conname:40} ({contype})")

    _print_header("Indexes")
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT tablename, indexname
                FROM pg_indexes
                WHERE schemaname = 'public'
                  AND tablename IN
                      ('users', 'sessions', 'watchlist', 'preferences', 'activity_events', 'guest_state')
                ORDER BY tablename, indexname
                """
            )
        ).all()
    for tablename, indexname in rows:
        print(f"{tablename:16} {indexname}")
    return True


def ensure_case_insensitive_indexes(engine: Engine, apply: bool = True) -> bool:
    """Safely add lower() unique indexes after checking for duplicates.

    Existing accounts are never modified, merged or deleted. If any
    case-insensitive duplicate exists this function reports it and
    returns False without touching the schema.
    """
    _print_header("Case-insensitive uniqueness")
    with engine.begin() as conn:
        # Prevent concurrent inserts from introducing duplicates between
        # the preflight query and index creation on PostgreSQL.
        if apply and engine.dialect.name == "postgresql":
            conn.execute(text("LOCK TABLE users IN SHARE MODE"))
        email_dupes = conn.execute(
            text(
                "SELECT lower(email), count(*) FROM users "
                "GROUP BY 1 HAVING count(*) > 1 ORDER BY 1"
            )
        ).all()
        username_dupes = conn.execute(
            text(
                "SELECT lower(username), count(*) FROM users "
                "GROUP BY 1 HAVING count(*) > 1 ORDER BY 1"
            )
        ).all()

        if email_dupes or username_dupes:
            if email_dupes:
                print(f"Duplicate emails (case-insensitive): {email_dupes}")
            if username_dupes:
                print(f"Duplicate usernames (case-insensitive): {username_dupes}")
            print("STOPPED: resolve duplicates manually before adding indexes.")
            return False

        if apply:
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email_lower "
                    "ON users (lower(email))"
                )
            )
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_username_lower "
                    "ON users (lower(username))"
                )
            )
            print("Applied unique indexes on lower(email) and lower(username).")
        else:
            print("No case-insensitive duplicates found.")

    if engine.dialect.name == "postgresql":
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT indexname FROM pg_indexes WHERE schemaname = 'public' "
                    "AND tablename = 'users' AND indexname IN "
                    "('uq_users_email_lower', 'uq_users_username_lower')"
                )
            ).scalars().all()
    else:
        rows = [
            item["name"]
            for item in inspect(engine).get_indexes("users")
            if item["name"] in {
                "uq_users_email_lower",
                "uq_users_username_lower",
            }
        ]
    for name in ("uq_users_email_lower", "uq_users_username_lower"):
        print(f"[{'OK ' if name in rows else 'ERR'}] {name}")
    return len(rows) == 2


def _smoke_test(engine: Engine) -> bool:
    """Insert one row per table inside a transaction and roll it back."""
    from .models import (
        ActivityEvent,
        Preference,
        User,
        UserSession,
        Watchlist,
    )

    now = datetime.now(timezone.utc)
    try:
        with OrmSession(engine) as session:
            user = User(
                email="stage5-smoke@example.invalid",
                username="stage5_smoke",
                password_hash="not-a-real-hash",
            )
            session.add(user)
            session.flush()

            session.add(
                UserSession(
                    token_hash="0" * 64,
                    user_id=user.id,
                    expires_at=now + timedelta(days=1),
                    user_agent="stage5-smoke-test",
                )
            )
            session.add(
                Watchlist(user_id=user.id, movie_id="1", title="Smoke Movie")
            )
            session.add(
                Preference(user_id=user.id, movie_id="1", action="like")
            )
            session.add(
                ActivityEvent(
                    user_id=user.id,
                    event_type="search",
                    query="smoke",
                    recommendations=["Smoke Movie"],
                    event_metadata={"source": "stage5-smoke"},
                )
            )
            session.flush()

            counts = {
                "users": session.scalar(select(func.count()).select_from(User)),
                "sessions": session.scalar(
                    select(func.count()).select_from(UserSession)
                ),
                "watchlist": session.scalar(
                    select(func.count()).select_from(Watchlist)
                ),
                "preferences": session.scalar(
                    select(func.count()).select_from(Preference)
                ),
                "activity_events": session.scalar(
                    select(func.count()).select_from(ActivityEvent)
                ),
            }
            print("Inserted/visible rows inside transaction:")
            for name, count in counts.items():
                print(f"  {name}: {count}")

            # JSONB round-trip check.
            event = session.scalar(
                select(ActivityEvent).where(
                    ActivityEvent.user_id == user.id,
                    ActivityEvent.event_type == "search",
                )
            )
            assert event is not None
            assert event.event_metadata == {"source": "stage5-smoke"}
            assert event.recommendations == ["Smoke Movie"]

            session.rollback()
    except Exception as exc:
        print(f"SMOKE TEST FAILED: {type(exc).__name__}: {exc}")
        return False

    print("SMOKE TEST OK (transaction rolled back; no rows persisted)")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Create/verify the CineMind schema.")
    parser.add_argument("--url", help="Override DATABASE_URL for this run.")
    parser.add_argument(
        "--test",
        action="store_true",
        help="Use TEST_DATABASE_URL instead of DATABASE_URL.",
    )
    parser.add_argument("--check", action="store_true", help="Verify only; do not create tables.")
    parser.add_argument("--smoke", action="store_true", help="Run an insert/rollback smoke test.")
    parser.add_argument("--drop", action="store_true", help="Drop all CineMind tables before creating.")
    parser.add_argument("--yes", action="store_true", help="Required with --drop.")
    args = parser.parse_args()

    if args.url:
        os.environ["DATABASE_URL"] = args.url
        reset_engine()
    elif args.test:
        os.environ["DATABASE_URL"] = test_database_url()
        reset_engine()

    if args.drop and not args.yes:
        print("Refusing to drop tables without --yes.")
        return 2

    try:
        engine = get_engine()
    except RuntimeError as exc:
        print(f"Configuration error: {exc}")
        return 2

    _print_header("Connection")
    print(f"URL      : {mask_database_url()}")
    try:
        database = _connection_report(engine)
    except Exception as exc:
        print(f"CONNECTION FAILED: {type(exc).__name__}: {exc}")
        return 1

    # Existing records must be checked before any schema mutation. For an
    # existing users table, create the unique indexes under the same lock as
    # the duplicate check; create_all() then only creates missing objects.
    if not args.drop and inspect(engine).has_table("users"):
        if not ensure_case_insensitive_indexes(engine, apply=not args.check):
            return 1

    if args.drop:
        if not database.endswith("_test"):
            print("Refusing to drop tables on a non-test database.")
            return 2
        _print_header("Drop")
        from . import models  # noqa: F401
        Base.metadata.drop_all(bind=engine)
        print("Dropped CineMind tables.")

    if not args.check:
        _print_header("Create")
        init_db(engine)
        print("create_all() finished (existing tables were left untouched).")

    ok = _table_report(engine)
    if not ensure_case_insensitive_indexes(engine, apply=not args.check):
        ok = False
    if args.smoke and ok:
        _print_header("Smoke test")
        ok = _smoke_test(engine)

    print("\nRESULT:", "OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
