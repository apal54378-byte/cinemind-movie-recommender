import hashlib
import unittest
from unittest import mock

from sqlalchemy import func, select, text

from backend import security
from backend.auth import session_cookie_name
from backend.auth import cookie_secure
from backend import auth as auth_module
from backend.db import get_test_engine
from backend.models import User, UserSession

try:  # package import (python -m unittest tests.test_auth)
    from .db_support import DatabaseTestCase
except ImportError:  # unittest discover -s tests
    from db_support import DatabaseTestCase


class RegistrationTests(DatabaseTestCase):
    def test_production_cookies_are_secure_even_if_dev_flag_is_false(self):
        with mock.patch.dict(
            "os.environ", {"ENV": "production", "COOKIE_SECURE": "false"}
        ):
            self.assertTrue(cookie_secure())

    def test_development_cookie_secure_setting_is_respected(self):
        with mock.patch.dict(
            "os.environ", {"ENV": "development", "COOKIE_SECURE": "true"}
        ):
            self.assertTrue(cookie_secure())

    def test_register_creates_argon2_user_and_session(self):
        response = self.client.post(
            "/auth/register",
            json={
                "email": "Alice@Example.com",
                "username": "Alice",
                "password": "SecurePass9",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.assertEqual(body["user"]["email"], "alice@example.com")
        self.assertEqual(body["user"]["username"], "Alice")
        self.assertNotIn("password_hash", body["user"])
        self.assertTrue(body["csrf_token"])

        with get_test_engine().connect() as conn:
            password_hash = conn.execute(
                select(User.password_hash).where(User.email == "alice@example.com")
            ).scalar_one()
            session_hash = conn.execute(
                select(UserSession.token_hash)
            ).scalar_one()
        self.assertTrue(password_hash.startswith("$argon2id$"))
        self.assertEqual(len(session_hash), 64)
        self.assertNotEqual(session_hash, body["csrf_token"])

    def test_session_cookie_is_httponly_and_samesite(self):
        response = self.client.post(
            "/auth/register",
            json={
                "email": "cookie@example.com",
                "username": "CookieUser",
                "password": "SecurePass9",
            },
        )
        self.assertEqual(response.status_code, 201)
        raw_cookies = response.headers.get_list("set-cookie")
        session_cookie = next(
            item for item in raw_cookies
            if item.startswith(session_cookie_name() + "=")
        )
        lowered = session_cookie.lower()
        self.assertIn("httponly", lowered)
        self.assertIn("samesite=lax", lowered)
        self.assertIn("path=/", lowered)

        raw_token = self.client.cookies.get(session_cookie_name())
        expected_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        with get_test_engine().connect() as conn:
            stored = conn.execute(select(UserSession.token_hash)).scalar_one()
        self.assertEqual(stored, expected_hash)

    def test_duplicate_email_is_case_insensitive(self):
        self.register("Case@Example.com", "FirstUser")
        response = self.client.post(
            "/auth/register",
            json={
                "email": "case@example.com",
                "username": "SecondUser",
                "password": "SecurePass9",
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["detail"], "Email or username is already registered."
        )

    def test_duplicate_username_is_case_insensitive(self):
        self.register("first@example.com", "SameName")
        response = self.client.post(
            "/auth/register",
            json={
                "email": "second@example.com",
                "username": "samename",
                "password": "SecurePass9",
            },
        )
        self.assertEqual(response.status_code, 409)

    def test_password_and_username_policy(self):
        cases = [
            {"email": "a@example.com", "username": "ValidName", "password": "short1"},
            {"email": "b@example.com", "username": "ValidName", "password": "allletters"},
            {"email": "c@example.com", "username": "ValidName", "password": "12345678"},
            {"email": "d@example.com", "username": "ab", "password": "SecurePass9"},
            {"email": "not-an-email", "username": "ValidName", "password": "SecurePass9"},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                response = self.client.post("/auth/register", json=payload)
                self.assertEqual(response.status_code, 422)


class LoginTests(DatabaseTestCase):
    def test_login_success_and_me(self):
        self.register("login@example.com", "LoginUser")
        self.client.cookies.clear()
        csrf = self.login("LOGIN@example.com")
        me = self.client.get("/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["user"]["username"], "LoginUser")
        self.assertEqual(me.json()["csrf_token"], csrf)

    def test_wrong_password_and_unknown_email_are_generic(self):
        self.register("real@example.com", "RealUser")
        self.client.cookies.clear()

        wrong = self.client.post(
            "/auth/login",
            json={"email": "real@example.com", "password": "WrongPass9"},
        )
        unknown = self.client.post(
            "/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPass9"},
        )
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(wrong.json()["detail"], unknown.json()["detail"])
        self.assertEqual(wrong.json()["detail"], "Invalid email or password.")


class SessionLifecycleTests(DatabaseTestCase):
    def test_logout_reports_failure_when_server_side_revocation_fails(self):
        csrf = self.register("revoke-error@example.com", "RevokeError")
        with mock.patch.object(
            auth_module,
            "revoke_session",
            side_effect=auth_module.SQLAlchemyError("database unavailable"),
        ):
            response = self.client.post(
                "/auth/logout", headers=self.csrf_headers(csrf)
            )
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.headers.get_list("set-cookie"))
        self.assertEqual(self.client.get("/auth/me").status_code, 200)

    def test_logout_requires_csrf_and_revokes_session(self):
        csrf = self.register("logout@example.com", "LogoutUser")

        missing = self.client.post("/auth/logout")
        self.assertEqual(missing.status_code, 403)

        response = self.client.post(
            "/auth/logout", headers=self.csrf_headers(csrf)
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        with get_test_engine().connect() as conn:
            self.assertEqual(
                conn.execute(select(func.count()).select_from(UserSession)).scalar_one(),
                0,
            )

    def test_expired_session_is_rejected_and_deleted(self):
        self.register("expired@example.com", "ExpiredUser")
        with get_test_engine().begin() as conn:
            conn.execute(
                text(
                    "UPDATE sessions SET expires_at = now() - interval '1 minute'"
                )
            )
        response = self.client.get("/auth/me")
        self.assertEqual(response.status_code, 401)
        with get_test_engine().connect() as conn:
            self.assertEqual(
                conn.execute(select(func.count()).select_from(UserSession)).scalar_one(),
                0,
            )

    def test_invalid_cookie_is_rejected(self):
        self.client.cookies.set(session_cookie_name(), "not-a-real-token")
        self.assertEqual(self.client.get("/auth/me").status_code, 401)


if __name__ == "__main__":
    unittest.main()
