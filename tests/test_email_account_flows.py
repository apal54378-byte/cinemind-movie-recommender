"""Email verification and password reset flows against the test database."""

import os
import unittest
from unittest import mock

from sqlalchemy import select

from backend import rate_limit
from backend.db import get_test_engine
from backend.models import EmailToken
from backend import app as app_module  # noqa: F401  (registers routes)

try:
    from .db_support import DatabaseTestCase
except ImportError:
    from db_support import DatabaseTestCase


class EmailAccountFlowTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        rate_limit.clear_all()

    def test_registration_sends_verification_and_confirm_marks_verified(self):
        captured = {}

        def fake_send(to, username, token):
            captured["token"] = token
            return True

        with mock.patch(
            "backend.auth.emailer.send_verification_email", side_effect=fake_send
        ):
            response = self.client.post(
                "/auth/register",
                json={
                    "email": "verify@example.com",
                    "username": "VerifyUser",
                    "password": "SecurePass9",
                },
            )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertTrue(response.json()["verification_sent"])
        self.assertFalse(response.json()["user"]["email_verified"])
        self.assertIn("token", captured)

        confirm = self.client.post(
            "/auth/verify-email/confirm", json={"token": captured["token"]}
        )
        self.assertEqual(confirm.status_code, 200, confirm.text)
        self.assertTrue(confirm.json()["email_verified"])

        me = self.client.get("/auth/me")
        self.assertEqual(me.status_code, 200, me.text)
        self.assertTrue(me.json()["user"]["email_verified"])

    def test_verification_token_is_single_use(self):
        captured = {}

        def capture_verify(to, username, token):
            captured["token"] = token
            return True

        with mock.patch(
            "backend.auth.emailer.send_verification_email",
            side_effect=capture_verify,
        ):
            self.register("once@example.com", "OnceUser")

        first = self.client.post(
            "/auth/verify-email/confirm", json={"token": captured["token"]}
        )
        second = self.client.post(
            "/auth/verify-email/confirm", json={"token": captured["token"]}
        )
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 400, second.text)

    def test_password_reset_changes_password_and_revokes_sessions(self):
        captured = {}

        def fake_send(to, username, token):
            captured["token"] = token
            return True

        self.register("reset@example.com", "ResetUser")

        with mock.patch(
            "backend.auth.emailer.send_password_reset_email", side_effect=fake_send
        ):
            request = self.client.post(
                "/auth/password-reset/request",
                json={"email": "reset@example.com"},
            )
        self.assertEqual(request.status_code, 200, request.text)
        self.assertEqual(request.json()["ok"], True)
        self.assertIn("token", captured)

        confirm = self.client.post(
            "/auth/password-reset/confirm",
            json={
                "token": captured["token"],
                "new_password": "NewSecurePass10",
                "confirm_password": "NewSecurePass10",
            },
        )
        self.assertEqual(confirm.status_code, 200, confirm.text)

        # Every existing session was revoked and the response cleared cookies.
        self.assertEqual(self.client.get("/auth/me").status_code, 401)

        old = self.client.post(
            "/auth/login", json={"email": "reset@example.com", "password": "SecurePass9"}
        )
        self.assertEqual(old.status_code, 401, old.text)
        new = self.client.post(
            "/auth/login",
            json={"email": "reset@example.com", "password": "NewSecurePass10"},
        )
        self.assertEqual(new.status_code, 200, new.text)

    def test_password_reset_request_hides_unknown_accounts(self):
        with mock.patch(
            "backend.auth.emailer.send_password_reset_email", return_value=True
        ) as sender:
            response = self.client.post(
                "/auth/password-reset/request",
                json={"email": "missing@example.com"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("If an account exists", response.json()["message"])
        sender.assert_not_called()

    def test_expired_tokens_are_rejected(self):
        captured = {}

        def capture_reset(to, username, token):
            captured["token"] = token
            return True

        with mock.patch(
            "backend.auth.emailer.send_password_reset_email",
            side_effect=capture_reset,
        ):
            self.register("expired@example.com", "ExpiredTokenUser")
            self.client.post(
                "/auth/password-reset/request",
                json={"email": "expired@example.com"},
            )

        with get_test_engine().begin() as conn:
            conn.execute(
                EmailToken.__table__.update().values(
                    expires_at=__import__("datetime").datetime(
                        2000, 1, 1, tzinfo=__import__("datetime").timezone.utc
                    )
                )
            )

        response = self.client.post(
            "/auth/password-reset/confirm",
            json={
                "token": captured["token"],
                "new_password": "NewSecurePass10",
                "confirm_password": "NewSecurePass10",
            },
        )
        self.assertEqual(response.status_code, 400, response.text)


class LoginRateLimitTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        rate_limit.clear_all()
        self.register("throttle@example.com", "ThrottleUser")
        self.client.cookies.clear()

    def test_repeated_failures_are_throttled(self):
        with mock.patch.dict(os.environ, {"RATE_LIMIT_LOGIN_LIMIT": "2"}):
            first = self.client.post(
                "/auth/login",
                json={"email": "throttle@example.com", "password": "WrongPass9"},
            )
            second = self.client.post(
                "/auth/login",
                json={"email": "throttle@example.com", "password": "WrongPass9"},
            )
            third = self.client.post(
                "/auth/login",
                json={"email": "throttle@example.com", "password": "WrongPass9"},
            )
        self.assertEqual(first.status_code, 401, first.text)
        self.assertEqual(second.status_code, 401, second.text)
        self.assertEqual(third.status_code, 429, third.text)
        self.assertIn("Retry-After", third.headers)


if __name__ == "__main__":
    unittest.main()
