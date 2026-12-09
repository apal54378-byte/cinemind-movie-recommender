"""Shared helpers for PostgreSQL-backed tests.

The guard is intentionally strict: tests must never run against the
development database. Every test class that inherits DatabaseTestCase
gets a clean ``users`` table before each test and the app's ``get_db``
dependency is overridden to the test engine.
"""

from __future__ import annotations

import os
import unittest

# Rate limiting is exercised by its own unit tests; the shared DB tests
# deliberately raise the ceilings so they can register many fixtures.
os.environ.setdefault("RATE_LIMIT_REGISTER_LIMIT", "10000")
os.environ.setdefault("RATE_LIMIT_LOGIN_LIMIT", "10000")
os.environ.setdefault("RATE_LIMIT_PASSWORD_RESET_LIMIT", "10000")
os.environ.setdefault("RATE_LIMIT_RESET_CONFIRM_LIMIT", "10000")
os.environ.setdefault("RATE_LIMIT_EMAIL_TOKEN_LIMIT", "10000")
os.environ.setdefault("RATE_LIMIT_VERIFY_RESEND_LIMIT", "10000")

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from backend import app as app_module
from backend import rate_limit
from backend.db import get_db, get_test_engine, init_db, test_database_url

_TEST_SESSION = None


def _guard_test_database() -> None:
    url = test_database_url()
    database = (make_url(url).database or "").lower()
    if not database.endswith("_test"):
        raise RuntimeError(
            f"Refusing to run DB tests against '{database}'. "
            "TEST_DATABASE_URL must point to a database ending in '_test'."
        )


def _session_factory():
    global _TEST_SESSION
    if _TEST_SESSION is None:
        _TEST_SESSION = sessionmaker(
            bind=get_test_engine(),
            autoflush=False,
            expire_on_commit=False,
            future=True,
        )
    return _TEST_SESSION


def override_get_db():
    session = _session_factory()()
    try:
        yield session
    finally:
        session.close()


def truncate_users() -> None:
    with get_test_engine().begin() as conn:
        conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))


def truncate_guest_state() -> None:
    with get_test_engine().begin() as conn:
        conn.execute(text("TRUNCATE guest_state"))


class DatabaseTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _guard_test_database()
        init_db(get_test_engine())
        rate_limit.clear_all()
        app_module.app.dependency_overrides[get_db] = override_get_db

    @classmethod
    def tearDownClass(cls):
        app_module.app.dependency_overrides.pop(get_db, None)
        try:
            truncate_users()
            truncate_guest_state()
        except Exception:
            pass

    def setUp(self):
        truncate_users()
        truncate_guest_state()
        self.client = TestClient(app_module.app)

    def register(self, email, username, password="SecurePass9"):
        response = self.client.post(
            "/auth/register",
            json={"email": email, "username": username, "password": password},
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["csrf_token"]

    def login(self, email, password="SecurePass9"):
        response = self.client.post(
            "/auth/login",
            json={"email": email, "password": password},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["csrf_token"]

    def csrf_headers(self, token):
        return {"X-CSRF-Token": token}
