"""Phase 0 chatbot foundation: slots, contract, caps, actions, analytics."""

import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from backend import app as app_module
from backend import chatbot
from backend import chat_slots
from backend import rate_limit
from backend import recommendation_engine as engine


def _movies(*titles):
    return [
        {
            "movie_id": str(index),
            "Title": title,
            "Release_Date": "2020-01-01",
            "Vote_Average": 7.5,
            "Genre": "Comedy",
            "Original_Language": "en",
        }
        for index, title in enumerate(titles)
    ]


class ChatSlotTests(unittest.TestCase):
    def test_family_light_comedy(self):
        slots = chat_slots.extract_slots("family ke saath light comedy dekhni hai")
        self.assertEqual(slots["occasion"], "family")
        self.assertEqual(slots["energy"], "light")

    def test_date_night_and_language(self):
        slots = chat_slots.extract_slots("GF ke saath korean romantic movie")
        self.assertEqual(slots["occasion"], "date")
        self.assertEqual(slots["language"], "ko")

    def test_decades(self):
        self.assertEqual(chat_slots.extract_slots("90s wali movie")["decade"], "1990")
        self.assertEqual(chat_slots.extract_slots("1990s comedy")["decade"], "1990")
        self.assertEqual(chat_slots.extract_slots("2020s sci-fi")["decade"], "2020")

    def test_empty_input_has_all_keys(self):
        slots = chat_slots.extract_slots("")
        self.assertEqual(
            set(slots),
            {"occasion", "time", "energy", "language", "decade", "exclude_genres"},
        )
        self.assertEqual(slots["exclude_genres"], [])
        self.assertTrue(
            all(value is None for key, value in slots.items() if key != "exclude_genres")
        )

    def test_build_discovery_query_adds_hints(self):
        query = chat_slots.build_discovery_query(
            "funny comedy movies",
            {"occasion": "family", "energy": "light"},
        )
        self.assertIn("funny comedy movies", query)
        self.assertIn("family friendly", query)
        self.assertIn("light-hearted", query)


class FilterCandidatesTests(unittest.TestCase):
    def test_language_filter(self):
        rows = [
            {"Title": "A", "Original_Language": "en"},
            {"Title": "B", "Original_Language": "ko"},
        ]
        self.assertEqual(
            [row["Title"] for row in engine.filter_candidates(rows, language="ko")],
            ["B"],
        )

    def test_decade_filter(self):
        rows = [
            {"Title": "A", "Release_Date": "1994-01-01"},
            {"Title": "B", "Release_Date": "2004-01-01"},
            {"Title": "C", "Release_Date": ""},
        ]
        self.assertEqual(
            [row["Title"] for row in engine.filter_candidates(rows, decade="1990")],
            ["A"],
        )

    def test_no_filter_returns_a_copy(self):
        rows = [{"Title": "A"}]
        result = engine.filter_candidates(rows)
        self.assertEqual(result, rows)
        self.assertIsNot(result, rows)


class ChatContractTests(unittest.TestCase):
    def setUp(self):
        self.match_patch = mock.patch.object(
            chatbot, "_best_title_match", return_value=None
        )
        self.match = self.match_patch.start()
        self.addCleanup(self.match_patch.stop)

        self.discover_patch = mock.patch.object(chatbot.engine, "discover_movies")
        self.discover = self.discover_patch.start()
        self.addCleanup(self.discover_patch.stop)
        self.discover.return_value = _movies("Movie A", "Movie B")

        self.summarize_patch = mock.patch.object(
            chatbot, "_ai_summarize", return_value="Pick these."
        )
        self.summarize = self.summarize_patch.start()
        self.addCleanup(self.summarize_patch.stop)

    def test_mood_result_exposes_intent_context_and_slots(self):
        result = chatbot.chat("family ke saath light comedy")
        self.assertEqual(result["intent"], "mood_recommend")
        self.assertEqual(result["context"]["language"], "english")
        self.assertEqual(result["context"]["slots"]["occasion"], "family")
        self.assertEqual(
            [item["title"] for item in result["context"]["last_recommendations"]],
            ["Movie A", "Movie B"],
        )
        self.assertIsInstance(result["suggestions"], list)

    def test_empty_results_preserve_client_references(self):
        self.discover.return_value = []
        previous = [{"movie_id": "42", "title": "Earlier Pick"}]
        result = chatbot.chat("something funny", last_recommendations=previous)
        self.assertEqual(result["intent"], "mood_recommend")
        self.assertEqual(result["context"]["last_recommendations"], previous)

    def test_title_result_marks_source_title(self):
        self.match.return_value = "Interstellar"
        with mock.patch.object(
            chatbot.engine,
            "get_recommended_movie_details",
            return_value=({"Title": "Interstellar"}, _movies("Arrival")),
        ):
            result = chatbot.chat("movies like Interstellar")
        self.assertEqual(result["intent"], "title_recommend")
        self.assertEqual(result["context"]["source_title"], "Interstellar")

    def test_invalid_last_recommendations_are_ignored(self):
        self.discover.return_value = []
        result = chatbot.chat(
            "something funny",
            last_recommendations=[None, "bad", {"movie_id": 7}],
        )
        self.assertEqual(
            result["context"]["last_recommendations"],
            [{"movie_id": "7", "title": ""}],
        )


class ChatEndpointPhase0Tests(unittest.TestCase):
    def setUp(self):
        rate_limit.clear_all()
        self.addCleanup(rate_limit.clear_all)
        self.client = TestClient(app_module.app)

    def test_message_length_is_capped(self):
        response = self.client.post("/chat", json={"message": "x" * 501})
        self.assertEqual(response.status_code, 422)

    def test_last_recommendations_are_forwarded(self):
        captured = {}

        def fake_chat(message, **kwargs):
            captured.update(kwargs)
            return {"reply": "ok", "source_movie": None, "recommendations": []}

        with mock.patch.object(
            app_module.chatbot_module, "chat", side_effect=fake_chat
        ):
            response = self.client.post(
                "/chat",
                json={
                    "message": "isko like karo",
                    "last_recommendations": [
                        {"movie_id": "1", "title": "Arrival"}
                    ],
                },
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            captured["last_recommendations"],
            [{"movie_id": "1", "title": "Arrival"}],
        )

    def test_chat_rate_limit_returns_429(self):
        with mock.patch.dict(
            os.environ,
            {
                "RATE_LIMIT_CHAT_LIMIT": "2",
                "RATE_LIMIT_CHAT_WINDOW_SECONDS": "60",
            },
        ), mock.patch.object(
            app_module.chatbot_module,
            "chat",
            return_value={"reply": "ok", "recommendations": []},
        ):
            first = self.client.post("/chat", json={"message": "hi"})
            second = self.client.post("/chat", json={"message": "hi"})
            third = self.client.post("/chat", json={"message": "hi"})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(third.status_code, 429)
        self.assertIn("Retry-After", third.headers)

    def test_explicit_actions_are_executed_for_guests(self):
        with mock.patch.object(
            app_module.chatbot_module,
            "chat",
            return_value={
                "reply": "Marked.",
                "source_movie": None,
                "recommendations": [],
                "actions": [{"type": "like", "movie_id": "123"}],
            },
        ), mock.patch.object(
            app_module.prefs_mod, "add_feedback"
        ) as feedback:
            response = self.client.post("/chat", json={"message": "like it"})
        self.assertEqual(response.status_code, 200, response.text)
        feedback.assert_called_once_with("123", "like")
        self.assertEqual(
            response.json()["action_results"],
            [{"type": "like", "movie_id": "123", "ok": True}],
        )

    def test_intent_turn_is_logged_best_effort(self):
        with mock.patch.object(
            app_module.chatbot_module,
            "chat",
            return_value={
                "reply": "ok",
                "source_movie": None,
                "recommendations": [],
                "intent": "general",
                "context": {"language": "english"},
            },
        ), mock.patch.object(
            app_module.insights_mod, "log_event"
        ) as logged, mock.patch.object(
            app_module.insights_mod, "log_search"
        ):
            response = self.client.post("/chat", json={"message": "hi"})
        self.assertEqual(response.status_code, 200, response.text)
        logged.assert_called_once()
        self.assertEqual(logged.call_args.args[0], "chat_turn")
        self.assertEqual(logged.call_args.kwargs["intent"], "general")


if __name__ == "__main__":
    unittest.main()
