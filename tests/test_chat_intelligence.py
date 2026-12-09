import unittest
from unittest import mock

import pandas as pd

from backend import chatbot
from backend import mood_detector
from backend import recommendation_engine as engine
from backend import watchlist as watchlist_mod


def _movies(*titles):
    return [
        {
            "Title": title,
            "movie_id": index + 1,
            "Release_Date": "2020-01-01",
            "Vote_Average": 7.5,
            "Genre": "Comedy",
            "Overview": "A funny comedy.",
            "Semantic_Similarity": 0.8,
        }
        for index, title in enumerate(titles)
    ]


class TasteProfileChatTests(unittest.TestCase):
    def test_populated_profile_mentions_genres_and_liked_titles(self):
        profile = {
            "has_data": True,
            "total_likes": 2,
            "total_dislikes": 1,
            "genres": [{"name": "Action", "count": 2}],
            "themes": [{"name": "space", "count": 1}],
            "liked_titles": ["Interstellar"],
            "disliked_titles": ["The Room"],
        }
        with mock.patch.object(chatbot.prefs, "build_taste_profile", return_value=profile), \
             mock.patch.object(chatbot.llm, "chat_completion") as completion:
            result = chatbot.chat("Mera movie taste kya hai?")
        completion.assert_not_called()
        self.assertIn("Top genres: Action", result["reply"])
        self.assertIn("Liked: Interstellar", result["reply"])
        self.assertIn("Disliked: The Room", result["reply"])
        self.assertEqual(result["recommendations"], [])

    def test_empty_profile_uses_graceful_fallback(self):
        with mock.patch.object(
            chatbot.prefs,
            "build_taste_profile",
            return_value={"has_data": False},
        ):
            result = chatbot.chat("summarize my preferences")
        self.assertIn("enough taste information", result["reply"])
        self.assertIsNone(result["source_movie"])

    def test_hindi_hinglish_taste_questions_are_recognized(self):
        messages = (
            "Mujhe kis type ki movies pasand hain?",
            "Maine kin movies ko like kiya?",
            "Mujhe kis genre ki movies pasand hain?",
        )
        for message in messages:
            with self.subTest(message=message):
                self.assertTrue(chatbot._taste_intent(message))


class WatchlistChatTests(unittest.TestCase):
    def setUp(self):
        self.entries = [
            {
                "Title": "Movie A",
                "movie_id": 1,
                "Genre": "Action",
                "Overview": "A hero fights a battle.",
            },
            {
                "Title": "Movie B",
                "movie_id": 2,
                "Genre": "Comedy",
                "Overview": "A funny comedy.",
            },
        ]
        self.watchlist_patch = mock.patch.object(
            chatbot.watchlist_mod,
            "get_watchlist",
            return_value=self.entries,
        )
        self.watchlist = self.watchlist_patch.start()
        self.addCleanup(self.watchlist_patch.stop)

    def test_list_and_count_use_watchlist_only(self):
        result = chatbot.chat("Watchlist dikhao")
        self.assertIn("2 movies", result["reply"])
        self.assertIn("Movie A", result["reply"])
        self.assertEqual([m["Title"] for m in result["recommendations"]], ["Movie A", "Movie B"])

        counted = chatbot.chat("How many movies in my watchlist?")
        self.assertIn("2 movies", counted["reply"])
        self.assertEqual(counted["recommendations"], [])

    def test_filter_uses_watchlist_entries_only(self):
        with mock.patch.object(chatbot.engine, "discover_movies") as discover:
            result = chatbot.chat("watchlist me action movies dikhao")
        discover.assert_not_called()
        self.assertEqual([m["Title"] for m in result["recommendations"]], ["Movie A"])

    def test_recommend_respects_exclusions(self):
        result = chatbot.chat(
            "Recommend from my watchlist",
            exclude_titles=["Movie A"],
        )
        self.assertEqual([m["Title"] for m in result["recommendations"]], ["Movie B"])
        self.assertIn("Movie B", result["reply"])

    def test_check_uses_watchlist_state(self):
        frame = pd.DataFrame([{"movie_id": 1, "Title": "Interstellar"}])
        with mock.patch.object(chatbot, "_best_title_match", return_value="Interstellar"), \
             mock.patch.object(chatbot.engine, "find_movie", return_value=0), \
             mock.patch.object(chatbot.engine, "movie_metadata", frame), \
             mock.patch.object(chatbot.watchlist_mod, "is_in_watchlist", return_value=True):
            result = chatbot.chat("Is Interstellar in my watchlist?")
        self.assertIn("Yes", result["reply"])
        self.assertIn("Interstellar", result["reply"])


class ExplainableChatTests(unittest.TestCase):
    def setUp(self):
        frame = pd.DataFrame([{
            "movie_id": 1,
            "Title": "Interstellar",
            "Genre": "Sci-Fi, Adventure",
            "Overview": "A space journey about love and family.",
            "Release_Date": "2014-11-07",
            "Vote_Average": 8.6,
        }])
        self.frame = frame

    def test_explanation_uses_grounded_reasons(self):
        with mock.patch.object(chatbot, "_best_title_match", return_value="Interstellar"), \
             mock.patch.object(chatbot.engine, "find_movie", return_value=0), \
             mock.patch.object(chatbot.engine, "movie_metadata", self.frame), \
             mock.patch.object(chatbot.llm, "chat_completion") as completion:
            result = chatbot.chat("Why Interstellar?")
        completion.assert_not_called()
        self.assertTrue(result["reply"].startswith("Here's why Interstellar fits"))
        self.assertIn("Reasons", result["recommendations"][0])
        self.assertTrue(result["recommendations"][0]["Reasons"]["reasons"])
        self.assertEqual(result["source_movie"]["Title"], "Interstellar")

    def test_explanation_uses_preference_genres(self):
        preference = {"raw": {}, "genres": {"sci-fi"}, "themes": set()}
        with mock.patch.object(chatbot, "_context_mood", return_value=None), \
             mock.patch.object(chatbot, "_best_title_match", return_value="Interstellar"), \
             mock.patch.object(chatbot.engine, "find_movie", return_value=0), \
             mock.patch.object(chatbot.engine, "movie_metadata", self.frame), \
             mock.patch.object(chatbot, "_load_preferences", return_value=preference), \
             mock.patch.object(chatbot.llm, "chat_completion") as completion:
            result = chatbot.chat("Why Interstellar?", personalized=True)
        completion.assert_not_called()
        self.assertIn("Matches genres you've liked before", result["reply"])

    def test_explanation_without_target_asks_for_movie(self):
        with mock.patch.object(chatbot, "_best_title_match", return_value=None):
            result = chatbot.chat("Why this movie?")
        self.assertIn("which movie", result["reply"].lower())
        self.assertEqual(result["recommendations"], [])

    def test_discovery_reasons_are_attached(self):
        with mock.patch.object(engine, "_load_sentence_model", return_value=False), \
             mock.patch.object(engine, "_keywords_from", return_value=["action"]):
            results = engine.discover_movies("action query", limit=2)
        self.assertTrue(results)
        self.assertIn("Reasons", results[0])
        self.assertTrue(results[0]["Reasons"]["reasons"])


class MoodDetectorChatTests(unittest.TestCase):
    def test_all_requested_moods_are_detected(self):
        cases = [
            ("fun comedy", "fun", "funny comedy movies"),
            ("something relaxing", "relaxed", "light-hearted relaxing movies"),
            ("a scary movie", "scary", "horror scary movies"),
            ("an emotional drama", "emotional", "emotional movies"),
            ("mind-bending film", "mind_bending", "mind-blowing intense movies"),
            ("motivational movie", "motivational", "motivational inspiring movies"),
            ("action packed movie", "action", "action movies"),
            ("romantic movie", "romantic", "romantic movies"),
            ("suspenseful thriller", "suspenseful", "thriller suspense movies"),
        ]
        for message, mood, query in cases:
            with self.subTest(message=message):
                detected = mood_detector.detect(message)
                self.assertIsNotNone(detected)
                self.assertEqual(detected["mood"], mood)
                self.assertIn(query, detected["query"])

    def test_chat_routes_new_mood_to_discovery(self):
        with mock.patch.object(chatbot, "_best_title_match", return_value=None), \
             mock.patch.object(chatbot.engine, "discover_movies", return_value=_movies("Romance A")) as discover, \
             mock.patch.object(chatbot.llm, "chat_completion") as completion:
            result = chatbot.chat("Suggest something romantic")
        discover.assert_called_once_with("romantic movies", 5)
        completion.assert_not_called()
        self.assertEqual(result["recommendations"], _movies("Romance A"))

    def test_mood_off_routes_to_discovery(self):
        with mock.patch.object(chatbot, "_best_title_match", return_value=None), \
             mock.patch.object(chatbot.engine, "discover_movies", return_value=_movies("Feel Good A")) as discover, \
             mock.patch.object(chatbot.llm, "chat_completion") as completion:
            result = chatbot.chat("mood off hai koi movie bata")
        discover.assert_called_once_with("motivational inspiring movies", 5)
        completion.assert_not_called()
        self.assertEqual(result["recommendations"], _movies("Feel Good A"))

    def test_seed_free_requests_pass_exclusions(self):
        with mock.patch.object(chatbot, "_best_title_match", return_value=None), \
             mock.patch.object(chatbot.engine, "discover_movies", return_value=_movies("A", "B")) as discover:
            chatbot.chat("Suggest something funny", exclude_titles=["A"])
        self.assertEqual(discover.call_args.args[1], 6)


class IntentPrecedenceTests(unittest.TestCase):
    def test_watchlist_mood_wins_over_plain_discovery(self):
        with mock.patch.object(
            chatbot.watchlist_mod,
            "get_watchlist",
            return_value=[{"Title": "Scary Movie", "movie_id": 1, "Genre": "Horror", "Overview": "horror"}],
        ), mock.patch.object(chatbot.engine, "discover_movies") as discover:
            result = chatbot.chat("watchlist me horror movies dikhao")
        discover.assert_not_called()
        self.assertEqual([m["Title"] for m in result["recommendations"]], ["Scary Movie"])

    def test_preference_recommendation_uses_profile_not_taste_summary(self):
        profile = {
            "has_data": True,
            "liked_titles": ["Interstellar"],
            "disliked_titles": [],
            "genres": [{"name": "Adventure", "count": 1}],
            "themes": [{"name": "inspiring", "count": 1}],
            "total_likes": 1,
            "total_dislikes": 0,
        }
        with mock.patch.object(chatbot.prefs, "build_taste_profile", return_value=profile), \
             mock.patch.object(chatbot.engine, "get_recommended_movie_details", return_value=_movies("Pref A")) as seed_recs, \
             mock.patch.object(chatbot.engine, "discover_movies") as discover, \
             mock.patch.object(chatbot, "_load_preferences", return_value=None), \
             mock.patch.object(chatbot.llm, "chat_completion") as completion:
            result = chatbot.chat("meri pasand ke according movies suggest karo")
        seed_recs.assert_called_once_with("Interstellar", 5)
        discover.assert_called_once_with("Adventure inspiring", 5)
        completion.assert_not_called()
        self.assertEqual([m["Title"] for m in result["recommendations"]], ["Pref A"])

    def test_empty_llm_reply_uses_local_fallback(self):
        with mock.patch.object(chatbot, "_best_title_match", return_value=None), \
             mock.patch.object(chatbot.llm, "is_configured", return_value=True), \
             mock.patch.object(chatbot.llm, "chat_completion", return_value=""):
            result = chatbot.chat("hello")
        self.assertTrue(result["reply"])
        self.assertEqual(result["recommendations"], [])


class WatchlistStorageTests(unittest.TestCase):
    def test_invalid_and_duplicate_entries_are_ignored(self):
        raw = {
            "watchlist": [
                {"movie_id": "1", "title": "Movie A"},
                {"movie_id": "1", "title": "Duplicate A"},
                {"title": "Missing id"},
                "not-a-dict",
            ]
        }
        with mock.patch.object(watchlist_mod, "load_json", return_value=raw), \
             mock.patch.object(watchlist_mod.engine, "get_movie_details", return_value=None):
            entries = watchlist_mod.get_watchlist()
            count = watchlist_mod.watchlist_count()
            present = watchlist_mod.is_in_watchlist("1")
        self.assertEqual(count, 1)
        self.assertEqual([entry["movie_id"] for entry in entries], ["1"])
        self.assertTrue(present)

    def test_empty_watchlist_is_safe(self):
        with mock.patch.object(watchlist_mod, "load_json", return_value={"watchlist": []}):
            self.assertEqual(watchlist_mod.get_watchlist(), [])
            self.assertEqual(watchlist_mod.watchlist_count(), 0)
            self.assertFalse(watchlist_mod.is_in_watchlist("1"))


if __name__ == "__main__":
    unittest.main()
