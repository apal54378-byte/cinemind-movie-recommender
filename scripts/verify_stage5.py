"""
============================================================
CineMind — Stage 5 PostgreSQL verification
============================================================
Reads DATABASE_URL and TEST_DATABASE_URL from .env and verifies:
  - connection, role and database ownership
  - the five expected tables
  - primary keys, composite keys, unique/check constraints
  - foreign keys with ON DELETE CASCADE
  - JSONB and timestamptz columns
  - the required indexes (including created_at DESC)

Run from the project root:

    .venv\\Scripts\\python.exe scripts\\verify_stage5.py

Passwords are never printed; only masked URLs are shown.
Exit code 0 means every check passed.
============================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from sqlalchemy import create_engine, text  # noqa: E402

from backend.db import (  # noqa: E402
    database_url,
    mask_database_url,
    test_database_url,
)

TABLES = ("users", "sessions", "watchlist", "preferences", "activity_events")

EXPECTED_COLUMNS = {
    "users": {"id", "email", "username", "password_hash", "created_at"},
    "sessions": {"token_hash", "user_id", "created_at", "expires_at", "user_agent"},
    "watchlist": {"user_id", "movie_id", "title", "added_at"},
    "preferences": {"user_id", "movie_id", "action", "created_at"},
    "activity_events": {
        "id",
        "user_id",
        "event_type",
        "query",
        "selected_movie",
        "recommendations",
        "metadata",
        "created_at",
    },
}

TIMESTAMP_COLUMNS = {
    ("users", "created_at"),
    ("sessions", "created_at"),
    ("sessions", "expires_at"),
    ("watchlist", "added_at"),
    ("preferences", "created_at"),
    ("activity_events", "created_at"),
}

JSONB_COLUMNS = {
    ("activity_events", "recommendations"),
    ("activity_events", "metadata"),
}

COMPOSITE_PKS = {
    "watchlist": ("user_id", "movie_id"),
    "preferences": ("user_id", "movie_id"),
}

REQUIRED_INDEXES = {
    "watchlist": ("ix_watchlist_user_id", "(user_id)"),
    "preferences": ("ix_preferences_user_id", "(user_id)"),
    "sessions_user": ("ix_sessions_user_id", "(user_id)"),
    "sessions_expiry": ("ix_sessions_expires_at", "(expires_at)"),
    "activity": (
        "ix_activity_events_user_created",
        "(user_id, created_at DESC)",
    ),
}


class Report:
    def __init__(self) -> None:
        self.failures: list[str] = []

    def check(self, ok: bool, label: str, detail: str = "") -> None:
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {label}" + (f" — {detail}" if detail else ""))
        if not ok:
            self.failures.append(label)

    def done(self) -> bool:
        return not self.failures


def _connect(url: str):
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
        future=True,
    )


def verify_database(label: str, url: str, report: Report) -> None:
    print(f"\n=== {label} ===")
    print(f"URL: {mask_database_url(url)}")
    engine = _connect(url)

    with engine.connect() as conn:
        current_user, current_db, version = conn.execute(
            text("SELECT current_user, current_database(), version()")
        ).one()
    print(f"Connected as: {current_user} | Database: {current_db}")
    print(f"Server: {version.split(',')[0]}")

    with engine.connect() as conn:
        # --- role -------------------------------------------------
        role = conn.execute(
            text(
                "SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ).one()
        report.check(role.rolname == "cinemind", "dedicated role is cinemind", role.rolname)
        report.check(bool(role.rolcanlogin), "role can log in")
        report.check(not bool(role.rolsuper), "role is not a superuser")

        # --- database ownership / privileges ----------------------
        dbs = conn.execute(
            text(
                "SELECT datname, pg_get_userbyid(datdba) AS owner "
                "FROM pg_database WHERE datname IN ('cinemind', 'cinemind_test')"
            )
        ).all()
        owners = {row.datname: row.owner for row in dbs}
        report.check(
            owners.get("cinemind") == "cinemind",
            "database cinemind is owned by cinemind",
            owners.get("cinemind", "(missing)"),
        )
        report.check(
            owners.get("cinemind_test") == "cinemind",
            "database cinemind_test is owned by cinemind",
            owners.get("cinemind_test", "(missing)"),
        )
        report.check(
            bool(
                conn.execute(
                    text("SELECT has_database_privilege(current_user, current_database(), 'CONNECT')")
                ).scalar_one()
            ),
            "role has CONNECT on current database",
        )
        report.check(
            bool(
                conn.execute(
                    text("SELECT has_schema_privilege(current_user, 'public', 'CREATE')")
                ).scalar_one()
            ),
            "role can CREATE in schema public",
        )

        # --- tables ----------------------------------------------
        table_names = {
            row.table_name
            for row in conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
                )
            )
        }
        for table in TABLES:
            report.check(table in table_names, f"table exists: {table}")

        # --- columns ---------------------------------------------
        columns = {}
        for table, column, data_type in conn.execute(
            text(
                "SELECT table_name, column_name, data_type "
                "FROM information_schema.columns "
                "WHERE table_schema = 'public' "
                "AND table_name IN ('users', 'sessions', 'watchlist', "
                "                   'preferences', 'activity_events')"
            )
        ):
            columns[(table, column)] = data_type

        for table, expected in EXPECTED_COLUMNS.items():
            actual = {col for (tbl, col) in columns if tbl == table}
            missing = expected - actual
            report.check(not missing, f"columns complete: {table}", ", ".join(sorted(missing)) or "all present")

        for table, column in TIMESTAMP_COLUMNS:
            report.check(
                columns.get((table, column)) == "timestamp with time zone",
                f"timestamptz column: {table}.{column}",
                columns.get((table, column), "(missing)"),
            )
        for table, column in JSONB_COLUMNS:
            report.check(
                columns.get((table, column)) == "jsonb",
                f"JSONB column: {table}.{column}",
                columns.get((table, column), "(missing)"),
            )

        # --- constraints -----------------------------------------
        constraints = conn.execute(
            text(
                """
                SELECT rel.relname AS table_name,
                       con.conname,
                       con.contype,
                       pg_get_constraintdef(con.oid) AS definition
                FROM pg_constraint con
                JOIN pg_class rel ON rel.oid = con.conrelid
                JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
                WHERE nsp.nspname = 'public'
                  AND rel.relname IN
                      ('users', 'sessions', 'watchlist', 'preferences', 'activity_events')
                ORDER BY rel.relname, con.conname
                """
            )
        ).all()

        by_table: dict[str, list] = {}
        for row in constraints:
            by_table.setdefault(row.table_name, []).append(row)

        for table in TABLES:
            pk = [row for row in by_table.get(table, []) if row.contype == "p"]
            report.check(bool(pk), f"primary key: {table}", pk[0].definition if pk else "missing")

        for table, expected_cols in COMPOSITE_PKS.items():
            pk = [row for row in by_table.get(table, []) if row.contype == "p"]
            definition = pk[0].definition.lower() if pk else ""
            ordered = [c.strip() for c in definition.replace("primary key (", "").rstrip(")").split(",")]
            report.check(
                tuple(ordered) == expected_cols,
                f"composite primary key order: {table}",
                definition or "missing",
            )

        for table in TABLES:
            fks = [row for row in by_table.get(table, []) if row.contype == "f"]
            if table == "users":
                continue
            report.check(bool(fks), f"foreign key: {table}")
            for fk in fks:
                report.check(
                    "ON DELETE CASCADE" in fk.definition.upper(),
                    f"ON DELETE CASCADE: {table}.{fk.conname}",
                    fk.definition,
                )

        users_unique = [
            row.definition.lower()
            for row in by_table.get("users", [])
            if row.contype == "u"
        ]
        report.check(
            any("unique (email)" in d for d in users_unique),
            "unique constraint: users.email",
        )
        report.check(
            any("unique (username)" in d for d in users_unique),
            "unique constraint: users.username",
        )

        checks = [
            row.definition.lower()
            for row in by_table.get("preferences", [])
            if row.contype == "c"
        ]
        report.check(
            any("action" in d and "like" in d and "dislike" in d for d in checks),
            "check constraint: preferences.action",
        )
        user_checks = [
            row.definition.lower()
            for row in by_table.get("users", [])
            if row.contype == "c"
        ]
        report.check(
            any("length" in d and "username" in d for d in user_checks),
            "check constraint: users.username length",
            "; ".join(user_checks) or "missing",
        )

        # --- indexes ---------------------------------------------
        indexes = {
            row.indexname: row.indexdef
            for row in conn.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' "
                    "AND tablename IN "
                    "('users', 'sessions', 'watchlist', 'preferences', 'activity_events')"
                )
            )
        }
        for key, (index_name, fragment) in REQUIRED_INDEXES.items():
            definition = indexes.get(index_name, "")
            report.check(
                bool(definition) and fragment in definition,
                f"index: {index_name}",
                definition or "missing",
            )

    engine.dispose()


def main() -> int:
    print("CineMind — Stage 5 PostgreSQL verification")
    report = Report()
    try:
        dev_url = database_url()
        test_url = test_database_url()
    except RuntimeError as exc:
        print(f"\nCONFIGURATION ERROR: {exc}")
        return 2

    try:
        verify_database("Development database", dev_url, report)
        verify_database("Test database", test_url, report)
    except Exception as exc:
        print(f"\nCONNECTION/VERIFICATION ERROR: {type(exc).__name__}: {exc}")
        return 1

    print("\n=== Summary ===")
    if report.failures:
        print(f"FAILED: {len(report.failures)} check(s)")
        for failure in report.failures:
            print(f"  - {failure}")
        return 1
    print("ALL STAGE 5 SCHEMA CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
