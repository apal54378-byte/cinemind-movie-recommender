"""Tests for shared guest-document migration and PostgreSQL-backed access."""

import os
import hashlib
import unittest
from unittest import mock

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.db import get_test_engine
from backend import recommendation_engine as engine
from backend import migrate_guest_data
from backend.migrate_guest_data import import_guest_documents
from backend.models import GuestState
from backend.storage import load_json, reset_guest_db, set_guest_db, update_json

try:
    from .db_support import DatabaseTestCase
except ImportError:
    from db_support import DatabaseTestCase


class GuestMigrationTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        factory = sessionmaker(
            bind=get_test_engine(), expire_on_commit=False, future=True
        )
        self.db = factory()

    def tearDown(self):
        self.db.close()
        super().tearDown()

    def test_import_is_idempotent_and_preserves_global_documents(self):
        documents = {
            "watchlist.json": {"watchlist": [{"movie_id": "12", "title": "X"}]},
            "user_preferences.json": {
                "liked_movies": [{"movie_id": "12"}],
                "disliked_movies": [],
                "preferred_genres": ["Drama"],
                "preferred_themes": [],
            },
            "recommendation_history.json": {
                "entries": [{"type": "search", "query": "sample"}]
            },
        }
        self.assertEqual(import_guest_documents(self.db, documents), "imported")
        self.assertEqual(import_guest_documents(self.db, documents), "already_migrated")

        keys = set(self.db.scalars(select(GuestState.state_key)).all())
        self.assertEqual(keys, set(documents))
        self.assertNotIn("user_id", GuestState.__table__.columns)

        storage_token = set_guest_db(self.db)
        try:
            with mock.patch.dict(os.environ, {"GUEST_STORAGE_BACKEND": "auto"}):
                self.assertEqual(load_json("watchlist.json", {}), documents["watchlist.json"])
                update_json(
                    "watchlist.json",
                    {"watchlist": []},
                    lambda current: (
                        {"watchlist": current["watchlist"] + [{"movie_id": "99"}]},
                        None,
                    ),
                )
                self.assertEqual(
                    len(load_json("watchlist.json", {})["watchlist"]), 2
                )
        finally:
            reset_guest_db(storage_token)

    def test_partial_existing_migration_is_not_overwritten(self):
        self.db.add(
            GuestState(state_key="watchlist.json", payload={"watchlist": []})
        )
        self.db.commit()
        documents = {
            "watchlist.json": {"watchlist": []},
            "user_preferences.json": {"liked_movies": [], "disliked_movies": []},
            "recommendation_history.json": {"entries": []},
        }
        with self.assertRaisesRegex(RuntimeError, "Partial guest migration"):
            import_guest_documents(self.db, documents)
        keys = set(self.db.scalars(select(GuestState.state_key)).all())
        self.assertEqual(keys, {"watchlist.json"})

    def test_test_migration_rejects_a_development_database_url(self):
        with mock.patch.object(
            migrate_guest_data, "test_database_url", return_value="postgresql://x/y"
        ):
            with self.assertRaisesRegex(RuntimeError, "must end in '_test'"):
                migrate_guest_data.validated_test_database_url()

    def test_http_guest_routes_use_shared_postgres_state_after_import(self):
        first = str(engine.movie_metadata.iloc[0]["movie_id"])
        second = str(engine.movie_metadata.iloc[1]["movie_id"])
        documents = {
            "watchlist.json": {
                "watchlist": [{"movie_id": first, "title": "legacy guest"}]
            },
            "user_preferences.json": {
                "liked_movies": [],
                "disliked_movies": [],
                "preferred_genres": [],
                "preferred_themes": [],
            },
            "recommendation_history.json": {"entries": []},
        }
        self.assertEqual(import_guest_documents(self.db, documents), "imported")
        source_path = __import__("backend.storage", fromlist=["_DATA_DIR"])._DATA_DIR / "watchlist.json"
        source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()

        with mock.patch.dict(os.environ, {"GUEST_STORAGE_BACKEND": "postgres"}):
            guest = self.client.get("/watchlist")
            self.assertEqual(guest.status_code, 200, guest.text)
            self.assertEqual(guest.json()["count"], 1)
            added = self.client.post("/watchlist/add", json={"movie_id": second})
            self.assertEqual(added.status_code, 200, added.text)
            self.assertTrue(added.json()["added"])

        self.db.expire_all()
        stored = self.db.get(GuestState, "watchlist.json").payload
        self.assertEqual(len(stored["watchlist"]), 2)
        self.assertEqual(
            hashlib.sha256(source_path.read_bytes()).hexdigest(), source_hash
        )


if __name__ == "__main__":
    unittest.main()
