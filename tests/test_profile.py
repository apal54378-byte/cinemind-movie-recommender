"""Profile endpoint authorization, validation, and ownership tests."""

import unittest
from unittest import mock

from backend import recommendation_engine as engine
from backend import app as app_module

try:  # package import (python -m unittest tests.test_profile)
    from .db_support import DatabaseTestCase
except ImportError:  # unittest discover -s tests
    from db_support import DatabaseTestCase


class ProfileEndpointTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.alice_csrf = self.register("alice-profile@example.com", "AliceProfile")
        self.alice_headers = self.csrf_headers(self.alice_csrf)
        self.bob = self._new_client()

    def _new_client(self):
        from fastapi.testclient import TestClient
        from backend import app as app_module

        client = TestClient(app_module.app)
        response = client.post(
            "/auth/register",
            json={
                "email": "bob-profile@example.com",
                "username": "BobProfile",
                "password": "SecurePass9",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        client.csrf = response.json()["csrf_token"]
        return client

    def test_profile_requires_login_and_excludes_internal_fields(self):
        guest = self._new_guest_client()
        self.assertEqual(guest.get("/profile").status_code, 401)

        response = self.client.get("/profile")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["username"], "AliceProfile")
        self.assertEqual(data["account_type"], "Registered")
        self.assertEqual(data["avatar_key"], "film")
        self.assertIsNotNone(data["created_at"])
        self.assertIsNotNone(data["last_login_at"])
        self.assertNotIn("password", data)
        self.assertNotIn("password_hash", data)

    def _new_guest_client(self):
        from fastapi.testclient import TestClient
        from backend import app as app_module

        return TestClient(app_module.app)

    def test_profile_edits_require_csrf_and_update_current_user_only(self):
        payload = {
            "full_name": "Alice Example",
            "username": "AliceUpdated",
            "bio": "I like thoughtful science fiction.",
            "avatar_key": "comet",
        }
        denied = self.client.patch("/profile", json=payload)
        self.assertEqual(denied.status_code, 403)

        saved = self.client.patch("/profile", json=payload, headers=self.alice_headers)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["full_name"], "Alice Example")
        self.assertEqual(saved.json()["username"], "AliceUpdated")
        self.assertEqual(saved.json()["bio"], payload["bio"])
        self.assertEqual(saved.json()["avatar_key"], "comet")
        self.assertEqual(self.bob.get("/profile").json()["username"], "BobProfile")

    def test_profile_stats_are_scoped_to_the_current_user(self):
        movie_id = str(engine.movie_metadata.iloc[0]["movie_id"])
        self.client.post(
            "/preferences/feedback",
            json={"movie_id": movie_id, "action": "like"},
            headers=self.alice_headers,
        )
        self.client.post(
            "/watchlist/add", json={"movie_id": movie_id}, headers=self.alice_headers
        )

        alice = self.client.get("/profile").json()
        bob = self.bob.get("/profile").json()
        self.assertEqual(alice["total_liked"], 1)
        self.assertEqual(alice["total_watchlist"], 1)
        self.assertEqual(alice["taste_summary"]["total_watchlist"], 1)
        self.assertTrue(alice["taste_summary"]["watchlist_genres"])
        self.assertEqual(bob["total_liked"], 0)
        self.assertEqual(bob["total_watchlist"], 0)
        self.assertEqual(bob["taste_summary"]["total_watchlist"], 0)
        self.assertEqual(bob["taste_summary"]["watchlist_genres"], [])

        self.client.delete(
            f"/watchlist/remove/{movie_id}", headers=self.alice_headers
        )
        updated = self.client.get("/profile").json()["taste_summary"]
        self.assertEqual(updated["total_watchlist"], 0)
        self.assertEqual(updated["watchlist_genres"], [])

        self.client.post(
            "/preferences/feedback",
            json={"movie_id": movie_id, "action": "dislike"},
            headers=self.alice_headers,
        )
        changed = self.client.get("/profile").json()["taste_summary"]
        self.assertEqual(changed["total_likes"], 0)
        self.assertEqual(changed["total_dislikes"], 1)
        self.assertEqual(changed["genres"], [])
        self.assertTrue(changed["avoided_genres"])

    def test_personalized_recommendations_receive_only_current_users_signals(self):
        alice_row = engine.movie_metadata.iloc[10]
        bob_row = engine.movie_metadata.iloc[20]
        alice_id, bob_id = str(alice_row["movie_id"]), str(bob_row["movie_id"])
        self.client.post(
            "/watchlist/add", json={"movie_id": alice_id}, headers=self.alice_headers
        )
        self.bob.post(
            "/watchlist/add", json={"movie_id": bob_id},
            headers=self.csrf_headers(self.bob.csrf),
        )
        self.client.post(
            "/preferences/feedback", json={"movie_id": alice_id, "action": "like"},
            headers=self.alice_headers,
        )
        self.bob.post(
            "/preferences/feedback", json={"movie_id": bob_id, "action": "dislike"},
            headers=self.csrf_headers(self.bob.csrf),
        )
        selected = {"Title": str(alice_row["Title"]), "movie_id": alice_id}
        with mock.patch.object(
            app_module.engine, "recommend_personalized", return_value=(selected, [])
        ) as ranker:
            alice_response = self.client.post(
                "/recommend",
                json={"movie": selected["Title"], "n": 5, "personalized": True},
                headers=self.alice_headers,
            )
            bob_response = self.bob.post(
                "/recommend",
                json={"movie": selected["Title"], "n": 5, "personalized": True},
                headers=self.csrf_headers(self.bob.csrf),
            )
        self.assertEqual(alice_response.status_code, 200, alice_response.text)
        self.assertEqual(bob_response.status_code, 200, bob_response.text)
        alice_preferences = ranker.call_args_list[0].args[2]
        bob_preferences = ranker.call_args_list[1].args[2]
        self.assertEqual([str(row["movie_id"]) for row in alice_preferences["watchlist"]], [alice_id])
        self.assertEqual([str(row["movie_id"]) for row in bob_preferences["watchlist"]], [bob_id])
        self.assertEqual(alice_preferences["stats"]["total_likes"], 1)
        self.assertEqual(bob_preferences["stats"]["total_dislikes"], 1)

    def test_username_conflict_and_invalid_avatar_are_rejected(self):
        conflict = self.client.patch(
            "/profile",
            json={"username": "BobProfile"},
            headers=self.alice_headers,
        )
        invalid_avatar = self.client.patch(
            "/profile",
            json={"avatar_key": "https://example.invalid/avatar.svg"},
            headers=self.alice_headers,
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(invalid_avatar.status_code, 422)


if __name__ == "__main__":
    unittest.main()
