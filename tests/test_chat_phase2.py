import unittest
from unittest import mock

from backend import app as app_module
from backend import chatbot


def _movies(*titles):
    return [
        {
            "Title": title,
            "Release_Date": "2020-01-01",
            "Vote_Average": 7.5,
            "Genre": "Comedy",
            "Semantic_Similarity": 0.8,
        }
        for title in titles
    ]


class ChatRefinementTests(unittest.TestCase):
    def setUp(self):
        self.match_patch = mock.patch.object(chatbot, "_best_title_match", return_value=None)
        self.match = self.match_patch.start()
        self.addCleanup(self.match_patch.stop)

        self.discover_patch = mock.patch.object(chatbot.engine, "discover_movies")
        self.discover = self.discover_patch.start()
        self.addCleanup(self.discover_patch.stop)
        self.discover.return_value = _movies(
            "Movie A", "Movie B", "Movie C", "Movie D", "Movie E", "Movie F"
        )

        self.whatif_patch = mock.patch.object(chatbot.engine, "what_if_recommendations")
        self.whatif = self.whatif_patch.start()
        self.addCleanup(self.whatif_patch.stop)
        self.whatif.return_value = (
            {"Title": "Interstellar"}, _movies("Gravity", "The Martian")
        )

        self.local_patch = mock.patch.object(
            chatbot.engine, "get_recommended_movie_details",
            return_value=({"Title": "Interstellar"}, _movies("Arrival", "Oppenheimer")),
        )
        self.local = self.local_patch.start()
        self.addCleanup(self.local_patch.stop)

        self.completion_patch = mock.patch.object(chatbot.llm, "chat_completion")
        self.completion = self.completion_patch.start()
        self.addCleanup(self.completion_patch.stop)

    def test_more_action_uses_last_seed_with_whatif(self):
        self.match.return_value = "Interstellar"
        result = chatbot.chat(
            "more action",
            history=["Suggest 5 movies like Interstellar"],
        )
        self.whatif.assert_called_once_with("Interstellar", {"action": 30}, 5)
        self.discover.assert_not_called()
        self.completion.assert_not_called()
        self.assertEqual(result["source_movie"]["Title"], "Interstellar")
        self.assertEqual(
            [r["Title"] for r in result["recommendations"]],
            ["Gravity", "The Martian"],
        )

    def test_less_scary_maps_to_opposite_weight(self):
        self.match.return_value = "Interstellar"
        chatbot.chat(
            "less scary",
            history=["Suggest movies like Interstellar"],
        )
        self.whatif.assert_called_once_with("Interstellar", {"comedy": 30}, 5)

    def test_another_excludes_previously_shown_titles(self):
        result = chatbot.chat(
            "another one",
            history=["Suggest something funny"],
            exclude_titles=["Movie A"],
        )
        self.discover.assert_called_once_with("funny comedy movies", 6)
        self.assertEqual(
            [r["Title"] for r in result["recommendations"]],
            ["Movie B", "Movie C", "Movie D", "Movie E", "Movie F"],
        )
        self.assertIsNone(result["source_movie"])
        self.assertNotIn("Movie A", result["reply"])

    def test_more_action_after_mood_appends_query_term(self):
        chatbot.chat(
            "more action",
            history=["Suggest something funny"],
        )
        self.discover.assert_called_once_with("funny comedy movies action-packed", 5)
        self.whatif.assert_not_called()

    def test_hinglish_followup_uses_context_mood(self):
        result = chatbot.chat(
            "aur action",
            history=["मुझे कॉमेडी फ़िल्में चाहिए"],
        )
        self.discover.assert_called_once_with("funny comedy movies action-packed", 5)
        self.assertIn("Aapke liye", result["reply"])

    def test_another_without_context_treats_message_as_new_request(self):
        chatbot.chat("another thriller")
        self.discover.assert_called_once_with("thriller suspense movies", 5)
        self.whatif.assert_not_called()

    def test_current_seed_in_refinement_wins_over_history(self):
        self.match.return_value = "The Dark Knight"
        self.whatif.return_value = (
            {"Title": "The Dark Knight"}, _movies("Batman Begins", "Inception")
        )
        chatbot.chat(
            "like Interstellar but more emotional",
            history=["Suggest movies like Inception"],
        )
        self.whatif.assert_called_once_with("The Dark Knight", {"emotion": 30}, 5)


class ChatRequestContractTests(unittest.TestCase):
    def test_app_forwards_history_and_exclusions(self):
        request = app_module.ChatRequest(
            message="more action",
            history=["Suggest 5 movies like Interstellar"],
            exclude_titles=["Gravity"],
        )
        response = {
            "reply": "Refined",
            "source_movie": None,
            "recommendations": [],
        }
        with mock.patch.object(app_module.chatbot_module, "chat", return_value=response) as chat, \
             mock.patch.object(app_module.insights_mod, "log_search"):
            result = app_module.chat(request)
        chat.assert_called_once_with(
            "more action",
            history=["Suggest 5 movies like Interstellar"],
            exclude_titles=["Gravity"],
            personalized=False,
            last_recommendations=[],
        )
        self.assertEqual(result, response)


if __name__ == "__main__":
    unittest.main()
