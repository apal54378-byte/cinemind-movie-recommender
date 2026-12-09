"""Guests must keep the legacy, JSON-backed behaviour without login."""

import unittest
from unittest import mock

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend import app as app_module
from backend import recommendation_engine as engine
from backend.db import get_test_engine
from backend.models import ActivityEvent
from backend.user_context import current_user_context

try:  # package import (python -m unittest tests.test_guest_behavior)
    from .db_support import DatabaseTestCase
except ImportError:  # unittest discover -s tests
    from db_support import DatabaseTestCase


class GuestBehaviorTests(DatabaseTestCase):
    def test_authenticated_data_never_leaks_to_guests(self):
        guest = self.client
        baseline_watchlist = guest.get("/watchlist").json()
        baseline_preferences = guest.get("/preferences").json()
        baseline_insights = guest.get("/insights").json()

        alice = TestClient(app_module.app)
        response = alice.post(
            "/auth/register",
            json={
                "email": "alice@example.com",
                "username": "Alice",
                "password": "SecurePass9",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        csrf = response.json()["csrf_token"]
        headers = {"X-CSRF-Token": csrf}
        movie = str(engine.movie_metadata.iloc[0]["movie_id"])
        alice.post("/watchlist/add", json={"movie_id": movie}, headers=headers)
        alice.post(
            "/preferences/feedback",
            json={"movie_id": movie, "action": "like"},
            headers=headers,
        )

        self.assertEqual(guest.get("/watchlist").json(), baseline_watchlist)
        self.assertEqual(guest.get("/preferences").json(), baseline_preferences)
        self.assertEqual(guest.get("/insights").json(), baseline_insights)

    def test_guest_browsing_does_not_create_database_rows(self):
        with get_test_engine().connect() as conn:
            before = conn.execute(
                select(func.count()).select_from(ActivityEvent)
            ).scalar_one()

        captured = {}

        def fake_chat(message, **kwargs):
            captured["context"] = current_user_context()
            return {"reply": "Hello from the guest fallback."}

        with mock.patch.object(
            app_module.chatbot_module, "chat", side_effect=fake_chat
        ), mock.patch.object(app_module.insights_mod, "log_search") as logged:
            response = self.client.post(
                "/chat", json={"message": "hello", "personalized": False}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reply"], "Hello from the guest fallback.")
        self.assertIsNone(captured["context"])
        logged.assert_called_once()

        with get_test_engine().connect() as conn:
            after = conn.execute(
                select(func.count()).select_from(ActivityEvent)
            ).scalar_one()
        self.assertEqual(before, after)

    def test_guest_recommendations_stay_on_the_legacy_path(self):
        selected = {"movie_id": "0", "Title": "Selected"}
        recommendations = [{"movie_id": "1", "Title": "Recommended"}]
        with mock.patch.object(
            app_module.engine,
            "get_recommended_movie_details",
            return_value=(selected, recommendations),
        ) as get_recs, mock.patch.object(
            app_module.insights_mod, "log_recommendation"
        ) as logged:
            response = self.client.post(
                "/recommend", json={"movie": "Selected", "n": 3}
            )

        self.assertEqual(response.status_code, 200, response.text)
        get_recs.assert_called_once_with("Selected", 3)
        logged.assert_called_once()
        self.assertFalse(response.json()["personalized"])

    def test_guest_personalized_requests_are_rejected_before_any_work(self):
        with mock.patch.object(
            app_module.engine, "recommend_personalized"
        ) as personalized, mock.patch.object(
            app_module.chatbot_module, "chat"
        ) as chat:
            rec = self.client.post(
                "/recommend",
                json={"movie": "Whatever", "n": 3, "personalized": True},
            )
            msg = self.client.post(
                "/chat", json={"message": "hello", "personalized": True}
            )
        self.assertEqual(rec.status_code, 401)
        self.assertEqual(msg.status_code, 401)
        personalized.assert_not_called()
        chat.assert_not_called()


if __name__ == "__main__":
    unittest.main()
