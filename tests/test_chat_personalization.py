import unittest
from unittest import mock

from backend import app as app_module
from backend import chatbot
from backend.user_context import UserContext, reset_user_context, set_user_context


def _row(title, genre, score):
    return {
        "Title": title,
        "Genre": genre,
        "Overview": "",
        "Release_Date": "2020-01-01",
        "Vote_Average": 7.5,
        "Relevance": score,
    }


class ChatPersonalizationTests(unittest.TestCase):
    def setUp(self):
        self.prefs_patch = mock.patch.object(
            chatbot.prefs, "get_preferences",
            return_value={"preferred_genres": ["Action"], "preferred_themes": []},
        )
        self.prefs = self.prefs_patch.start()
        self.addCleanup(self.prefs_patch.stop)

        self.genre_patch = mock.patch.object(
            chatbot.engine, "genre_list",
            side_effect=lambda value: str(value or "").split("|") if value else [],
        )
        self.genre_patch.start()
        self.addCleanup(self.genre_patch.stop)

        self.theme_patch = mock.patch.object(
            chatbot.engine, "themes_in_text", return_value=[]
        )
        self.theme_patch.start()
        self.addCleanup(self.theme_patch.stop)

        self.match_patch = mock.patch.object(
            chatbot, "_best_title_match", return_value="Interstellar"
        )
        self.match_patch.start()
        self.addCleanup(self.match_patch.stop)

        self.configured_patch = mock.patch.object(
            chatbot.llm, "is_configured", return_value=False
        )
        self.configured_patch.start()
        self.addCleanup(self.configured_patch.stop)

        self.completion_patch = mock.patch.object(chatbot.llm, "chat_completion")
        self.completion_patch.start()
        self.addCleanup(self.completion_patch.stop)

        self.discover_patch = mock.patch.object(chatbot.engine, "discover_movies")
        self.discover = self.discover_patch.start()
        self.addCleanup(self.discover_patch.stop)
        self.discover.return_value = [
            _row("Comedy Pick", "Comedy", 0.9),
            _row("Action Pick", "Action", 0.8),
        ]

        self.personal_patch = mock.patch.object(
            chatbot.engine, "recommend_personalized",
            return_value=(
                {"Title": "Interstellar"},
                [_row("Personalized Pick", "Action", 0.9)],
            ),
        )
        self.personal = self.personal_patch.start()
        self.addCleanup(self.personal_patch.stop)

        self.local_patch = mock.patch.object(
            chatbot.engine, "get_recommended_movie_details",
            return_value=(
                {"Title": "Interstellar"},
                [_row("Plain Pick", "Comedy", 0.9)],
            ),
        )
        self.local = self.local_patch.start()
        self.addCleanup(self.local_patch.stop)

    def test_seed_request_uses_personalized_engine_when_preferences_exist(self):
        result = chatbot.chat("movies like Interstellar", personalized=True)
        self.personal.assert_called_once_with(
            "Interstellar", 5, {
                "preferred_genres": ["Action"],
                "preferred_themes": [],
                "watchlist": [],
            }
        )
        self.local.assert_not_called()
        self.assertEqual(result["recommendations"][0]["Title"], "Personalized Pick")

    def test_personalized_flag_false_bypasses_preferences(self):
        chatbot.chat("movies like Interstellar", personalized=False)
        self.prefs.assert_not_called()
        self.personal.assert_not_called()
        self.local.assert_called_once_with("Interstellar", 5)

    def test_seed_free_results_are_reranked_by_preferred_genre(self):
        result = chatbot.chat("Suggest something funny", personalized=True)
        self.discover.assert_called_once_with("funny comedy movies", 5)
        self.assertEqual(result["recommendations"][0]["Title"], "Action Pick")
        self.assertIn("Preference_Match", result["recommendations"][0])

    def test_no_preferences_keeps_discovery_order(self):
        self.prefs.return_value = {"preferred_genres": [], "preferred_themes": []}
        result = chatbot.chat("Suggest something funny", personalized=True)
        self.assertEqual(result["recommendations"][0]["Title"], "Comedy Pick")
        self.assertNotIn("Preference_Match", result["recommendations"][0])

    def test_preference_load_failure_is_non_fatal(self):
        self.prefs.side_effect = RuntimeError("mock preference failure")
        with mock.patch("builtins.print"):
            result = chatbot.chat("Suggest something funny", personalized=True)
        self.assertEqual(result["recommendations"][0]["Title"], "Comedy Pick")
        self.assertNotIn("Preference_Match", result["recommendations"][0])

    def test_personalized_chat_candidates_never_include_a_disliked_movie(self):
        preference = {
            "raw": {"disliked_movies": [{"movie_id": "blocked-id"}]},
            "genres": set(),
            "themes": set(),
        }
        results = chatbot._personalize_results([
            {"movie_id": "blocked-id", "Title": "Disliked Pick", "Genre": "Horror", "Relevance": 1.0},
            {"movie_id": "allowed-id", "Title": "Allowed Pick", "Genre": "Drama", "Relevance": 0.8},
        ], preference)
        self.assertEqual([row["Title"] for row in results], ["Allowed Pick"])

    def test_personalized_chat_uses_only_the_bound_users_watchlist(self):
        context = UserContext(
            user_id=23,
            preferences={"preferred_genres": [], "liked_movies": []},
            watchlist=[{"movie_id": "account-movie", "title": "Account Movie"}],
        )
        token = set_user_context(context)
        try:
            preference = chatbot._load_preferences(True)
        finally:
            reset_user_context(token)
        self.assertEqual(preference["raw"]["watchlist"], context.watchlist)


class ChatPersonalizationRequestTests(unittest.TestCase):
    def test_app_forwards_personalized_flag(self):
        request = app_module.ChatRequest(message="hello", personalized=False)
        response = {
            "reply": "Hi",
            "source_movie": None,
            "recommendations": [],
        }
        with mock.patch.object(app_module.chatbot_module, "chat", return_value=response) as chat, \
             mock.patch.object(app_module.insights_mod, "log_search"):
            result = app_module.chat(request)
        chat.assert_called_once_with(
            "hello",
            history=[],
            exclude_titles=[],
            personalized=False,
            last_recommendations=[],
        )
        self.assertEqual(result, response)


if __name__ == "__main__":
    unittest.main()
