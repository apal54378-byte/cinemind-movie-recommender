"""Service-level tests for PostgreSQL-backed user data."""

import unittest
from unittest import mock

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from backend import recommendation_engine as engine
from backend import security, user_data
from backend.db import get_test_engine
from backend.models import ActivityEvent, Preference, User, Watchlist

try:  # package import (python -m unittest tests.test_user_data)
    from .db_support import DatabaseTestCase
except ImportError:  # unittest discover -s tests
    from db_support import DatabaseTestCase


class UserDataServiceTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        factory = sessionmaker(
            bind=get_test_engine(),
            autoflush=False,
            expire_on_commit=False,
            future=True,
        )
        self.db = factory()
        self.alice = User(
            email="alice@example.com",
            username="Alice",
            password_hash=security.hash_password("SecurePass9"),
        )
        self.bob = User(
            email="bob@example.com",
            username="Bob",
            password_hash=security.hash_password("SecurePass9"),
        )
        self.db.add_all([self.alice, self.bob])
        self.db.commit()
        self.db.refresh(self.alice)
        self.db.refresh(self.bob)
        self.movie_id = str(engine.movie_metadata.iloc[0]["movie_id"])

    def tearDown(self):
        self.db.close()
        super().tearDown()

    def test_watchlist_is_scoped_and_idempotent(self):
        first = user_data.add_to_watchlist(self.db, self.alice.id, self.movie_id)
        second = user_data.add_to_watchlist(self.db, self.alice.id, self.movie_id)
        self.assertTrue(first["added"])
        self.assertFalse(second["added"])
        self.assertEqual(len(user_data.get_watchlist(self.db, self.alice.id)), 1)
        self.assertEqual(user_data.get_watchlist(self.db, self.bob.id), [])
        self.assertTrue(
            user_data.is_in_watchlist(self.db, self.alice.id, self.movie_id)
        )
        self.assertFalse(
            user_data.is_in_watchlist(self.db, self.bob.id, self.movie_id)
        )

        self.assertFalse(
            user_data.remove_from_watchlist(self.db, self.bob.id, self.movie_id)
        )
        self.assertTrue(
            user_data.remove_from_watchlist(self.db, self.alice.id, self.movie_id)
        )
        self.assertEqual(user_data.get_watchlist(self.db, self.alice.id), [])

    def test_preferences_are_scoped_and_change_action(self):
        liked = user_data.add_feedback(
            self.db, self.alice.id, self.movie_id, "like"
        )
        self.assertEqual(liked["stats"]["total_likes"], 1)
        self.assertEqual(liked["stats"]["total_dislikes"], 0)
        self.assertTrue(liked["preferred_genres"])

        disliked = user_data.add_feedback(
            self.db, self.alice.id, self.movie_id, "dislike"
        )
        self.assertEqual(disliked["stats"]["total_likes"], 0)
        self.assertEqual(disliked["stats"]["total_dislikes"], 1)

        bob = user_data.get_preferences(self.db, self.bob.id)
        self.assertEqual(bob["stats"]["total_likes"], 0)
        self.assertEqual(bob["stats"]["total_dislikes"], 0)

        cleared = user_data.clear_preferences(self.db, self.alice.id)
        self.assertEqual(cleared["stats"]["total_likes"], 0)
        self.assertEqual(cleared["stats"]["total_dislikes"], 0)
        with get_test_engine().connect() as conn:
            self.assertEqual(
                conn.execute(
                    select(func.count()).select_from(Preference).where(
                        Preference.user_id == self.alice.id
                    )
                ).scalar_one(),
                0,
            )

    def test_invalid_movie_and_action_raise(self):
        with self.assertRaises(LookupError):
            user_data.add_to_watchlist(self.db, self.alice.id, "does-not-exist")
        with self.assertRaises(LookupError):
            user_data.add_feedback(
                self.db, self.alice.id, "does-not-exist", "like"
            )
        with self.assertRaises(ValueError):
            user_data.add_feedback(self.db, self.alice.id, self.movie_id, "meh")

    def test_activity_logging_is_scoped_and_best_effort(self):
        user_data.log_event(
            self.db,
            self.alice.id,
            "feedback",
            action="like",
            movie_id=self.movie_id,
            title="Example",
        )
        user_data.log_recommendation(
            self.db,
            self.alice.id,
            "Example",
            [{"Title": "One"}, {"Title": "Two"}],
        )
        user_data.log_search(self.db, self.alice.id, "space movies")

        alice = user_data.get_insights(self.db, self.alice.id)
        bob = user_data.get_insights(self.db, self.bob.id)
        self.assertEqual(alice["total_searches"], 1)
        self.assertEqual(alice["total_recommendations"], 1)
        self.assertGreaterEqual(alice["total_feedback"], 1)
        self.assertEqual(bob["total_searches"], 0)
        self.assertEqual(bob["recent_activity"], [])

        with get_test_engine().connect() as conn:
            self.assertEqual(
                conn.execute(
                    select(func.count()).select_from(ActivityEvent).where(
                        ActivityEvent.user_id == self.alice.id
                    )
                ).scalar_one(),
                3,
            )

        # A logging failure must never bubble up to the caller.
        with mock.patch.object(self.db, "add", side_effect=RuntimeError("boom")):
            self.assertIsNone(
                user_data.log_event(self.db, self.alice.id, "search", query="x")
            )

    def test_chat_context_uses_only_that_users_data(self):
        user_data.add_to_watchlist(self.db, self.alice.id, self.movie_id)
        user_data.add_feedback(self.db, self.alice.id, self.movie_id, "like")

        alice = user_data.get_chat_context(self.db, self.alice.id)
        bob = user_data.get_chat_context(self.db, self.bob.id)
        self.assertEqual(alice.user_id, self.alice.id)
        self.assertEqual(len(alice.watchlist), 1)
        self.assertEqual(alice.preferences["stats"]["total_likes"], 1)
        self.assertEqual(bob.user_id, self.bob.id)
        self.assertEqual(bob.watchlist, [])
        self.assertEqual(bob.preferences["stats"]["total_likes"], 0)

    def test_cascade_delete_removes_user_data(self):
        user_data.add_to_watchlist(self.db, self.alice.id, self.movie_id)
        user_data.add_feedback(self.db, self.alice.id, self.movie_id, "like")
        user_data.log_search(self.db, self.alice.id, "hello")

        self.db.delete(self.alice)
        self.db.commit()
        with get_test_engine().connect() as conn:
            for table in (Watchlist, Preference, ActivityEvent):
                self.assertEqual(
                    conn.execute(
                        select(func.count()).select_from(table)
                    ).scalar_one(),
                    0,
                )


if __name__ == "__main__":
    unittest.main()
