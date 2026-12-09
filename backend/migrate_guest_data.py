"""Copy legacy shared guest JSON documents into PostgreSQL without deleting them.

Usage:
    python -m backend.migrate_guest_data
    python -m backend.migrate_guest_data --test

Guest documents remain global and are stored in ``guest_state`` without a
``user_id``. Source JSON files are preserved as backups and are never rewritten.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys

from sqlalchemy import inspect, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from . import insights, preferences, storage, watchlist
from .db import (
    get_engine,
    init_db,
    mask_database_url,
    reset_engine,
    test_database_url,
)
from .init_db import ensure_case_insensitive_indexes
from .models import GuestState


def legacy_documents() -> dict[str, dict]:
    defaults = {
        watchlist.WATCHLIST_FILE: watchlist.WATCHLIST_DEFAULT,
        preferences.PREFS_FILE: preferences.PREFS_DEFAULT,
        insights.HISTORY_FILE: insights.HISTORY_DEFAULT,
    }
    documents = {}
    for filename, default in defaults.items():
        path = storage._DATA_DIR / filename
        if not path.exists():
            documents[filename] = copy.deepcopy(default)
            continue
        try:
            with storage._lock_for(path), storage._file_lock(path):
                with path.open("r", encoding="utf-8") as source:
                    documents[filename] = json.load(source)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            raise ValueError(
                f"Could not safely read {filename}; no guest data was migrated."
            ) from exc

    invalid = [name for name, payload in documents.items() if not isinstance(payload, dict)]
    if invalid:
        raise ValueError(
            "Guest JSON root must be an object; migration stopped for: "
            + ", ".join(sorted(invalid))
        )
    try:
        json.dumps(documents, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Guest JSON contains a value PostgreSQL JSONB cannot store.") from exc
    return documents


def import_guest_documents(db: Session, documents: dict[str, dict]) -> str:
    """Atomically insert all documents; refuse partial state or overwrites."""
    required = {
        watchlist.WATCHLIST_FILE,
        preferences.PREFS_FILE,
        insights.HISTORY_FILE,
    }
    if set(documents) != required:
        raise ValueError("Migration requires the three supported guest documents.")

    try:
        if db.bind and db.bind.dialect.name == "postgresql":
            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtext('cinemind_guest_json_v1'))")
            )
        existing = {
            row.state_key: row
            for row in db.scalars(
                select(GuestState).where(GuestState.state_key.in_(required))
            ).all()
        }
        if existing:
            if set(existing) == required:
                db.rollback()
                return "already_migrated"
            db.rollback()
            raise RuntimeError(
                "Partial guest migration found. No documents were changed; "
                "inspect guest_state before retrying."
            )

        db.add_all(
            GuestState(state_key=name, payload=payload)
            for name, payload in documents.items()
        )
        db.commit()
        return "imported"
    except Exception:
        db.rollback()
        raise


def _counts(documents: dict[str, dict]) -> dict[str, int]:
    watch = documents[watchlist.WATCHLIST_FILE].get("watchlist", [])
    prefs = documents[preferences.PREFS_FILE]
    entries = documents[insights.HISTORY_FILE].get("entries", [])
    return {
        "watchlist": len(watch) if isinstance(watch, list) else 0,
        "liked_movies": len(prefs.get("liked_movies", [])),
        "disliked_movies": len(prefs.get("disliked_movies", [])),
        "activity_entries": len(entries) if isinstance(entries, list) else 0,
    }


def run(engine: Engine) -> int:
    try:
        if "users" in inspect(engine).get_table_names():
            if not ensure_case_insensitive_indexes(engine, apply=True):
                print("Stopped before schema/data migration.")
                return 1
        init_db(engine)
        documents = legacy_documents()
        with Session(engine, expire_on_commit=False) as db:
            result = import_guest_documents(db, documents)
        print("Guest JSON migration:", result)
        for label, count in _counts(documents).items():
            print(f"{label}: {count}")
        print("Source JSON files were preserved unchanged.")
        return 0
    except (OSError, ValueError, RuntimeError, SQLAlchemyError) as exc:
        print(f"Guest migration failed: {type(exc).__name__}: {exc}")
        return 1


def validated_test_database_url() -> str:
    """Reject a misconfigured test URL before the migration writes anything."""
    url = test_database_url()
    database = (make_url(url).database or "").lower()
    if not database.endswith("_test"):
        raise RuntimeError(
            "Refusing guest migration: TEST_DATABASE_URL must end in '_test'."
        )
    return url


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="Use TEST_DATABASE_URL.")
    args = parser.parse_args()
    if args.test:
        try:
            os.environ["DATABASE_URL"] = validated_test_database_url()
        except RuntimeError as exc:
            print(exc)
            return 2
        reset_engine()
    engine = get_engine()
    print("Database:", mask_database_url())
    return run(engine)


if __name__ == "__main__":
    sys.exit(main())
