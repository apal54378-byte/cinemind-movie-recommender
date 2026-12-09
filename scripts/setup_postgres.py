"""
============================================================
CineMind — secure PostgreSQL 18 bootstrap
============================================================
Run this once from the project root:

    .venv\\Scripts\\python.exe scripts\\setup_postgres.py

It prompts for:
  1. the PostgreSQL administrator password (for example, the
     ``postgres`` superuser password chosen during installation),
  2. a new password for the dedicated ``cinemind`` role.

It then:
  - creates/updates the ``cinemind`` LOGIN role,
  - creates the ``cinemind`` and ``cinemind_test`` databases,
  - grants schema access,
  - writes DATABASE_URL / TEST_DATABASE_URL into .env.

Passwords are read with getpass (never echoed), are not placed in
shell history, and are never printed. .env is gitignored.
============================================================
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
from pathlib import Path
from urllib.parse import quote

try:
    import psycopg
    from psycopg import sql
except ImportError:
    print("psycopg 3 is not installed. Run: pip install 'psycopg[binary]>=3.2'")
    sys.exit(2)

IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"


def _read_password(prompt: str) -> str:
    value = getpass.getpass(prompt)
    if not value:
        raise ValueError("password cannot be empty")
    return value


def _validate_identifier(value: str, label: str) -> str:
    if not IDENTIFIER_RE.match(value):
        raise ValueError(
            f"{label} must start with a letter/underscore and contain only "
            "letters, digits and underscores."
        )
    return value


def _mask_url(url: str) -> str:
    # Only the non-secret parts are printed.
    match = re.match(r"^(?P<scheme>[^:]+://)(?P<user>[^:]+):[^@]*@(?P<rest>.+)$", url)
    if not match:
        return "(invalid URL)"
    return f"{match.group('scheme')}{match.group('user')}:***@{match.group('rest')}"


def _update_env(updates: dict[str, str]) -> None:
    raw = ENV_PATH.read_text(encoding="utf-8") if ENV_PATH.exists() else ""
    newline = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines()
    remaining = dict(updates)
    output: list[str] = []

    for line in lines:
        match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if match and match.group(1) in remaining:
            key = match.group(1)
            output.append(f"{key}={remaining.pop(key)}")
        else:
            output.append(line)

    if output and output[-1].strip():
        output.append("")
    for key, value in remaining.items():
        output.append(f"{key}={value}")

    with ENV_PATH.open("w", encoding="utf-8", newline="") as handle:
        handle.write(newline.join(output) + newline)


def _ensure_role(conn: psycopg.Connection, role: str, password: str) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
        exists = cur.fetchone() is not None
        if exists:
            # Utility statements cannot use bind parameters, so quote the
            # password with sql.Literal (safe, never concatenated raw).
            cur.execute(
                sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(password)
                )
            )
            return "updated"
        cur.execute(
            sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(password)
            )
        )
        return "created"


def _ensure_database(conn: psycopg.Connection, database: str, owner: str) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
        if cur.fetchone() is None:
            cur.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(database), sql.Identifier(owner)
                )
            )
            return "created"
        cur.execute(
            sql.SQL("ALTER DATABASE {} OWNER TO {}").format(
                sql.Identifier(database), sql.Identifier(owner)
            )
        )
        return "exists (owner ensured)"


def _grant_schema(
    host: str,
    port: int,
    admin_user: str,
    admin_password: str,
    database: str,
    role: str,
) -> None:
    with psycopg.connect(
        host=host,
        port=port,
        user=admin_user,
        password=admin_password,
        dbname=database,
        autocommit=True,
    ) as db_conn, db_conn.cursor() as cur:
        cur.execute(
            sql.SQL("GRANT ALL ON SCHEMA public TO {}").format(sql.Identifier(role))
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Create the CineMind PostgreSQL role/databases.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--admin-user", default="postgres")
    parser.add_argument("--role", default="cinemind")
    parser.add_argument("--dev-db", default="cinemind")
    parser.add_argument("--test-db", default="cinemind_test")
    args = parser.parse_args()

    try:
        role = _validate_identifier(args.role, "role")
        dev_db = _validate_identifier(args.dev_db, "development database")
        test_db = _validate_identifier(args.test_db, "test database")
    except ValueError as exc:
        print(f"ERROR: {exc}")
        return 2

    print("CineMind PostgreSQL bootstrap")
    print(f"Host: {args.host}:{args.port} | Admin role: {args.admin_user}")
    print("Nothing you type is printed or written to shell history.\n")

    try:
        # Optional non-interactive path used by the PowerShell wrapper.
        # Values are never printed and are removed from the environment
        # by the wrapper after this process exits.
        admin_password = os.getenv("CINEMIND_ADMIN_PASSWORD") or _read_password(
            f"PostgreSQL admin password for '{args.admin_user}': "
        )
        role_password = os.getenv("CINEMIND_ROLE_PASSWORD")
        if not role_password:
            role_password = _read_password(f"New password for role '{role}': ")
            confirm = _read_password(f"Confirm password for role '{role}': ")
            if role_password != confirm:
                print("ERROR: role passwords do not match.")
                return 2

        with psycopg.connect(
            host=args.host,
            port=args.port,
            user=args.admin_user,
            password=admin_password,
            dbname="postgres",
            autocommit=True,
        ) as conn:
            role_action = _ensure_role(conn, role, role_password)
            dev_action = _ensure_database(conn, dev_db, role)
            test_action = _ensure_database(conn, test_db, role)
            _grant_schema(
                args.host, args.port, args.admin_user, admin_password, dev_db, role
            )
            _grant_schema(
                args.host, args.port, args.admin_user, admin_password, test_db, role
            )

        credentials = f"{quote(role, safe='')}:{quote(role_password, safe='')}"
        dev_url = f"postgresql+psycopg://{credentials}@{args.host}:{args.port}/{dev_db}"
        test_url = f"postgresql+psycopg://{credentials}@{args.host}:{args.port}/{test_db}"

        _update_env(
            {
                "DATABASE_URL": dev_url,
                "TEST_DATABASE_URL": test_url,
            }
        )

        print("\nDone.")
        print(f"  role {role}: {role_action}")
        print(f"  database {dev_db}: {dev_action}")
        print(f"  database {test_db}: {test_action}")
        print(f"  .env updated: {ENV_PATH}")
        print(f"  DATABASE_URL      = {_mask_url(dev_url)}")
        print(f"  TEST_DATABASE_URL = {_mask_url(test_url)}")
        return 0
    except Exception as exc:
        print(f"\nERROR: {type(exc).__name__}: {exc}")
        print("No credentials were printed. Check the admin role/password and try again.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
