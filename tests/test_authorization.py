"""Authorization / isolation tests against the test PostgreSQL database."""

import unittest
from unittest import mock

from fastapi.testclient import TestClient

from backend import app as app_module
from backend import recommendation_engine as engine
from backend.user_context import current_user_context

try:  # package import (python -m unittest tests.test_authorization)
    from .db_support import DatabaseTestCase
except ImportError:  # unittest discover -s tests
    from db_support import DatabaseTestCase


def _movie_id():
    return str(engine.movie_metadata.iloc[0]["movie_id"])


class AuthorizationTestCase(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.alice_csrf = self.register("alice@example.com", "Alice")
        self.alice_headers = self.csrf_headers(self.alice_csrf)
        self.alice = self.client

        self.bob = TestClient(app_module.app)
        response = self.bob.post(
            "/auth/register",
            json={
                "email": "bob@example.com",
                "username": "Bob",
                "password": "SecurePass9",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.bob_csrf = response.json()["csrf_token"]
        self.bob_headers = self.csrf_headers(self.bob_csrf)


class WatchlistIsolationTests(AuthorizationTestCase):
    def test_watchlist_is_scoped_per_user(self):
        movie = _movie_id()
        added = self.alice.post(
            "/watchlist/add", json={"movie_id": movie}, headers=self.alice_headers
        )
        self.assertEqual(added.status_code, 200, added.text)
        self.assertTrue(added.json()["added"])

        alice = self.alice.get("/watchlist").json()
        bob = self.bob.get("/watchlist").json()
        self.assertEqual(alice["count"], 1)
        self.assertEqual(bob["count"], 0)
        self.assertEqual(str(alice["results"][0]["movie_id"]), movie)

        # Bob cannot remove Alice's item, even with a valid CSRF token.
        removed = self.bob.delete(
            f"/watchlist/remove/{movie}", headers=self.bob_headers
        )
        self.assertEqual(removed.status_code, 200)
        self.assertFalse(removed.json()["removed"])
        self.assertEqual(self.alice.get("/watchlist").json()["count"], 1)

    def test_watchlist_check_is_scoped_per_user(self):
        movie = _movie_id()
        self.alice.post(
            "/watchlist/add", json={"movie_id": movie}, headers=self.alice_headers
        )
        alice = self.alice.get(f"/watchlist/check/{movie}").json()
        bob = self.bob.get(f"/watchlist/check/{movie}").json()
        self.assertTrue(alice["in_watchlist"])
        self.assertFalse(bob["in_watchlist"])

    def test_authenticated_watchlist_add_requires_csrf(self):
        movie = _movie_id()
        missing = self.alice.post("/watchlist/add", json={"movie_id": movie})
        wrong = self.alice.post(
            "/watchlist/add",
            json={"movie_id": movie},
            headers={"X-CSRF-Token": "not-the-token"},
        )
        self.assertEqual(missing.status_code, 403)
        self.assertEqual(wrong.status_code, 403)
        self.assertEqual(self.alice.get("/watchlist").json()["count"], 0)


class PreferencesIsolationTests(AuthorizationTestCase):
    def test_feedback_and_preferences_are_scoped(self):
        movie = _movie_id()
        liked = self.alice.post(
            "/preferences/feedback",
            json={"movie_id": movie, "action": "like"},
            headers=self.alice_headers,
        )
        self.assertEqual(liked.status_code, 200, liked.text)
        self.assertEqual(liked.json()["preferences"]["stats"]["total_likes"], 1)

        alice = self.alice.get("/preferences").json()
        bob = self.bob.get("/preferences").json()
        self.assertEqual(alice["stats"]["total_likes"], 1)
        self.assertEqual(bob["stats"]["total_likes"], 0)
        self.assertTrue(alice["preferred_genres"])
        self.assertEqual(bob["preferred_genres"], [])

        reset = self.alice.post("/preferences/reset", headers=self.alice_headers)
        self.assertEqual(reset.status_code, 200)
        self.assertEqual(
            self.alice.get("/preferences").json()["stats"]["total_likes"], 0
        )

    def test_preferences_mutation_requires_csrf(self):
        movie = _movie_id()
        response = self.alice.post(
            "/preferences/feedback", json={"movie_id": movie, "action": "like"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            self.alice.get("/preferences").json()["stats"]["total_likes"], 0
        )


class InsightsIsolationTests(AuthorizationTestCase):
    def test_chat_receives_only_the_signed_in_users_context(self):
        movie = _movie_id()
        self.alice.post(
            "/watchlist/add", json={"movie_id": movie}, headers=self.alice_headers
        )
        self.alice.post(
            "/preferences/feedback",
            json={"movie_id": movie, "action": "like"},
            headers=self.alice_headers,
        )
        alice_id = self.alice.get("/auth/me").json()["user"]["id"]

        captured = {}

        def fake_chat(message, **kwargs):
            captured["context"] = current_user_context()
            return {"reply": "ok"}

        with mock.patch.object(
            app_module.chatbot_module, "chat", side_effect=fake_chat
        ):
            response = self.alice.post(
                "/chat",
                json={"message": "hi", "personalized": True},
                headers=self.alice_headers,
            )

        self.assertEqual(response.status_code, 200, response.text)
        context = captured["context"]
        self.assertIsNotNone(context)
        self.assertEqual(context.user_id, alice_id)
        self.assertEqual(len(context.watchlist), 1)
        self.assertEqual(context.preferences["stats"]["total_likes"], 1)
        # The request-scoped context must not leak into later work.
        self.assertIsNone(current_user_context())

    def test_activity_and_insights_are_scoped(self):
        movie = _movie_id()
        self.alice.post(
            "/preferences/feedback",
            json={"movie_id": movie, "action": "like"},
            headers=self.alice_headers,
        )
        self.assertEqual(self.alice.get("/search", params={"q": "spider"}).status_code, 200)

        alice = self.alice.get("/insights").json()
        bob = self.bob.get("/insights").json()
        self.assertEqual(alice["total_likes"], 1)
        self.assertEqual(alice["total_searches"], 1)
        self.assertGreaterEqual(alice["total_feedback"], 1)
        self.assertEqual(bob["total_likes"], 0)
        self.assertEqual(bob["total_searches"], 0)
        self.assertEqual(bob["recent_activity"], [])


class GuestAuthorizationTests(DatabaseTestCase):
    def test_guest_personalization_requires_login(self):
        movie_title = str(engine.movie_metadata.iloc[0]["Title"])
        chat = self.client.post(
            "/chat", json={"message": "Hello", "personalized": True}
        )
        recommend = self.client.post(
            "/recommend",
            json={"movie": movie_title, "n": 3, "personalized": True},
        )
        self.assertEqual(chat.status_code, 401)
        self.assertEqual(recommend.status_code, 401)

    def test_guest_browsing_still_works_without_login(self):
        self.assertEqual(self.client.get("/watchlist").status_code, 200)
        self.assertEqual(self.client.get("/preferences").status_code, 200)
        self.assertEqual(self.client.get("/insights").status_code, 200)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)

    def test_guest_json_routes_do_not_open_a_database_session(self):
        with mock.patch.dict(
            "os.environ", {"DATABASE_URL": "", "GUEST_STORAGE_BACKEND": "auto"}
        ), mock.patch(
            "backend.db.get_session_factory",
            side_effect=AssertionError("guest unexpectedly opened PostgreSQL"),
        ):
            self.assertEqual(self.client.get("/watchlist").status_code, 200)
            self.assertEqual(self.client.get("/preferences").status_code, 200)


class AuthenticatedPostCSRFTests(AuthorizationTestCase):
    def test_authenticated_personal_post_routes_require_csrf(self):
        movie = str(engine.movie_metadata.iloc[0]["Title"])
        responses = [
            self.alice.post("/recommend", json={"movie": movie, "n": 3}),
            self.alice.post("/chat", json={"message": "hello"}),
            self.alice.post("/what-if", json={"movie": movie, "n": 3}),
            self.alice.post("/ai-discovery", json={"query": "space adventure"}),
        ]
        self.assertEqual([item.status_code for item in responses], [403] * 4)


if __name__ == "__main__":
    unittest.main()
