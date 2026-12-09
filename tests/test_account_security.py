"""Account security lifecycle tests against the guarded PostgreSQL test DB."""

import unittest

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend import app as app_module
from backend.db import get_test_engine
from backend.models import ActivityEvent, GuestState, Preference, User, UserSession, Watchlist

try:
    from .db_support import DatabaseTestCase
except ImportError:
    from db_support import DatabaseTestCase


class AccountSecurityTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.csrf = self.register("security@example.com", "SecurityUser")
        self.headers = self.csrf_headers(self.csrf)
        self.second_client = TestClient(app_module.app)
        response = self.second_client.post(
            "/auth/login",
            json={"email": "security@example.com", "password": "SecurePass9"},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def _session_count(self):
        with get_test_engine().connect() as conn:
            return conn.execute(select(func.count()).select_from(UserSession)).scalar_one()

    def test_session_listing_exposes_only_safe_current_account_metadata(self):
        response = self.client.get("/auth/sessions")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(len(data["sessions"]), 2)
        self.assertEqual(sum(row["is_current"] for row in data["sessions"]), 1)
        self.assertTrue(all("token_hash" not in row for row in data["sessions"]))
        self.assertTrue(all("user_id" not in row for row in data["sessions"]))

    def test_password_change_reauthenticates_rotates_session_and_revokes_others(self):
        denied = self.client.post(
            "/auth/change-password",
            json={"current_password": "SecurePass9", "new_password": "SecurePass10", "confirm_password": "SecurePass10"},
        )
        wrong = self.client.post(
            "/auth/change-password",
            json={"current_password": "WrongPass9", "new_password": "SecurePass10", "confirm_password": "SecurePass10"},
            headers=self.headers,
        )
        reused = self.client.post(
            "/auth/change-password",
            json={"current_password": "SecurePass9", "new_password": "SecurePass9", "confirm_password": "SecurePass9"},
            headers=self.headers,
        )
        mismatch = self.client.post(
            "/auth/change-password",
            json={"current_password": "SecurePass9", "new_password": "SecurePass10", "confirm_password": "DifferentPass10"},
            headers=self.headers,
        )
        weak = self.client.post(
            "/auth/change-password",
            json={"current_password": "SecurePass9", "new_password": "short", "confirm_password": "short"},
            headers=self.headers,
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(reused.status_code, 400)
        self.assertEqual(mismatch.status_code, 422)
        self.assertEqual(weak.status_code, 422)
        self.assertEqual(self._session_count(), 2)

        changed = self.client.post(
            "/auth/change-password",
            json={"current_password": "SecurePass9", "new_password": "SecurePass10", "confirm_password": "SecurePass10"},
            headers=self.headers,
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        self.headers = self.csrf_headers(changed.json()["csrf_token"])
        self.assertEqual(self.client.get("/auth/me").status_code, 200)
        self.assertEqual(self.second_client.get("/auth/me").status_code, 401)
        self.assertEqual(self._session_count(), 1)

        fresh = TestClient(app_module.app)
        old_login = fresh.post(
            "/auth/login",
            json={"email": "security@example.com", "password": "SecurePass9"},
        )
        new_login = fresh.post(
            "/auth/login",
            json={"email": "security@example.com", "password": "SecurePass10"},
        )
        self.assertEqual(old_login.status_code, 401)
        self.assertEqual(new_login.status_code, 200)

    def test_logout_all_requires_csrf_and_revokes_every_session(self):
        denied = self.client.post("/auth/logout-all")
        self.assertEqual(denied.status_code, 403)
        revoked = self.client.post("/auth/logout-all", headers=self.headers)
        self.assertEqual(revoked.status_code, 204)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        self.assertEqual(self.second_client.get("/auth/me").status_code, 401)
        self.assertEqual(self._session_count(), 0)

    def test_account_deletion_requires_auth_csrf_password_and_explicit_text(self):
        guest = TestClient(app_module.app)
        unauthorized = guest.post(
            "/auth/delete-account",
            json={"current_password": "SecurePass9", "confirmation": "DELETE MY ACCOUNT"},
        )
        missing_csrf = self.client.post(
            "/auth/delete-account",
            json={"current_password": "SecurePass9", "confirmation": "DELETE MY ACCOUNT"},
        )
        wrong_password = self.client.post(
            "/auth/delete-account",
            json={"current_password": "WrongPass9", "confirmation": "DELETE MY ACCOUNT"},
            headers=self.headers,
        )
        wrong_confirmation = self.client.post(
            "/auth/delete-account",
            json={"current_password": "SecurePass9", "confirmation": "DELETE"},
            headers=self.headers,
        )
        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(missing_csrf.status_code, 403)
        self.assertEqual(wrong_password.status_code, 400)
        self.assertEqual(wrong_confirmation.status_code, 422)
        self.assertEqual(self.client.get("/auth/me").status_code, 200)

    def test_account_deletion_cascades_private_data_but_preserves_shared_guest_state(self):
        movie_id = str(app_module.engine.movie_metadata.iloc[0]["movie_id"])
        self.client.post(
            "/watchlist/add", json={"movie_id": movie_id}, headers=self.headers
        )
        self.client.post(
            "/preferences/feedback",
            json={"movie_id": movie_id, "action": "like"},
            headers=self.headers,
        )
        with get_test_engine().begin() as conn:
            conn.execute(
                GuestState.__table__.insert().values(
                    state_key="shared-preserve-test", payload={"keep": True}
                )
            )

        deleted = self.client.post(
            "/auth/delete-account",
            json={"current_password": "SecurePass9", "confirmation": "DELETE MY ACCOUNT"},
            headers=self.headers,
        )
        self.assertEqual(deleted.status_code, 204, deleted.text)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        with get_test_engine().connect() as conn:
            for model in (User, UserSession, Watchlist, Preference, ActivityEvent):
                self.assertEqual(
                    conn.execute(select(func.count()).select_from(model)).scalar_one(), 0
                )
            self.assertEqual(
                conn.execute(
                    select(func.count()).select_from(GuestState).where(
                        GuestState.state_key == "shared-preserve-test"
                    )
                ).scalar_one(),
                1,
            )


if __name__ == "__main__":
    unittest.main()
