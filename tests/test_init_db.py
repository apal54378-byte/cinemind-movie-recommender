"""Schema preflight tests that do not connect to a project database."""

import unittest

from sqlalchemy import create_engine, inspect, text

from backend.init_db import ensure_case_insensitive_indexes


class CaseInsensitiveIndexPreflightTests(unittest.TestCase):
    def test_duplicates_stop_before_any_index_is_created(self):
        engine = create_engine("sqlite+pysqlite:///:memory:")
        try:
            with engine.begin() as conn:
                conn.execute(
                    text("CREATE TABLE users (email TEXT, username TEXT)")
                )
                conn.execute(
                    text(
                        "INSERT INTO users(email, username) VALUES "
                        "('Person@example.com', 'MovieFan'), "
                        "('person@example.com', 'OtherFan')"
                    )
                )

            self.assertFalse(ensure_case_insensitive_indexes(engine))
            self.assertEqual(inspect(engine).get_indexes("users"), [])
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
