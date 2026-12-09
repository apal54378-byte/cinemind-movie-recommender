import unittest
from unittest import mock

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


class SeedFreeChatTests(unittest.TestCase):
    def setUp(self):
        self.discover_patch = mock.patch.object(chatbot.engine, "discover_movies")
        self.discover = self.discover_patch.start()
        self.addCleanup(self.discover_patch.stop)
        self.discover.return_value = _movies("Movie A", "Movie B", "Movie C", "Movie D", "Movie E")

        self.match_patch = mock.patch.object(chatbot, "_best_title_match", return_value=None)
        self.match_patch.start()
        self.addCleanup(self.match_patch.stop)

        self.configured_patch = mock.patch.object(chatbot.llm, "is_configured", return_value=False)
        self.configured_patch.start()
        self.addCleanup(self.configured_patch.stop)

        self.completion_patch = mock.patch.object(chatbot.llm, "chat_completion")
        self.completion = self.completion_patch.start()
        self.addCleanup(self.completion_patch.stop)

    def _assert_envelope(self, result):
        self.assertTrue(
            {"reply", "source_movie", "recommendations"}.issubset(result)
        )
        self.assertIsNone(result["source_movie"])

    def _assert_language(self, reply, language):
        if language == "english":
            self.assertIn("Here are some", reply)
        elif language == "hinglish":
            self.assertIn("Aapke liye", reply)
        else:
            self.assertTrue(any("\u0900" <= ch <= "\u097f" for ch in reply))

    def test_mood_requests_use_discovery_without_llm(self):
        cases = [
            ("Suggest something funny.", "funny comedy movies", "english"),
            ("Suggest something light.", "light-hearted relaxing movies", "english"),
            ("Recommend a thriller.", "thriller suspense movies", "english"),
            ("I am feeling bored.", "entertaining fun movies", "english"),
            ("I want an emotional movie.", "emotional movies", "english"),
            ("Give me a motivational movie.", "motivational inspiring movies", "english"),
            ("Suggest some action movies.", "action movies", "english"),
            ("I want something mind-blowing.", "mind-blowing intense movies", "english"),
            ("Koi horror movie batao", "horror scary movies", "hinglish"),
            ("Aaj kuch comedy dekhna hai", "funny comedy movies", "hinglish"),
            ("Kuch emotional movie suggest karo", "emotional movies", "hinglish"),
            ("Aaj dimag thak gaya hai", "light-hearted relaxing movies", "hinglish"),
            ("Koi action movie suggest karo", "action movies", "hinglish"),
            ("Mujhe motivational movie chahiye", "motivational inspiring movies", "hinglish"),
            ("Kuch halka-phulka batao", "light-hearted relaxing movies", "hinglish"),
            ("मुझे कॉमेडी फ़िल्में चाहिए", "funny comedy movies", "hindi"),
            ("कोई थ्रिलर फ़िल्म बताओ", "thriller suspense movies", "hindi"),
        ]
        for message, query, language in cases:
            with self.subTest(message=message):
                self.discover.reset_mock()
                self.completion.reset_mock()
                result = chatbot.chat(message)
                self.discover.assert_called_once_with(query, 5)
                self.completion.assert_not_called()
                self._assert_envelope(result)
                self._assert_language(result["reply"], language)
                self.assertEqual(len(result["recommendations"]), 5)
                self.assertIn("Movie A", result["reply"])

    def test_explicit_count_is_forwarded_to_discovery(self):
        result = chatbot.chat("Give me 3 comedy movies")
        self.discover.assert_called_once_with("funny comedy movies", 3)
        self.completion.assert_not_called()
        self._assert_envelope(result)
        self.assertEqual(result["recommendations"], self.discover.return_value[:3])
        self.assertIn("Movie C", result["reply"])
        self.assertNotIn("Movie D", result["reply"])

    def test_transliterated_filler_is_not_treated_as_a_seed(self):
        with mock.patch.object(chatbot, "_best_title_match", return_value="Karo") as match:
            result = chatbot.chat("Kuch emotional movie suggest karo")
        match.assert_not_called()
        self.discover.assert_called_once_with("emotional movies", 5)
        self._assert_envelope(result)

    def test_hindi_reply_uses_hindi_mood_label(self):
        result = chatbot.chat("मुझे कॉमेडी फ़िल्में चाहिए")
        self.assertIn("कॉमेडी", result["reply"])
        self.assertNotIn("comedy", result["reply"].lower())
        self.assertIn("Movie A", result["reply"])

    def test_seed_based_request_still_takes_priority(self):
        selected = {"Title": "Interstellar"}
        recommendations = _movies("Gravity", "The Martian")
        self.completion.return_value = "Groq phrasing"
        with mock.patch.object(chatbot, "_best_title_match", return_value="Interstellar"), \
             mock.patch.object(chatbot.engine, "get_recommended_movie_details",
                               return_value=(selected, recommendations)) as local, \
             mock.patch.object(chatbot.llm, "is_configured", return_value=True):
            result = chatbot.chat("Recommend 3 sad movies like Interstellar")
        local.assert_called_once_with("Interstellar", 3)
        self.discover.assert_not_called()
        self.assertEqual(result["reply"], "Groq phrasing")
        self.assertEqual(result["source_movie"], selected)
        self.assertEqual(result["recommendations"], recommendations)

    def test_discovery_failure_uses_local_fallback(self):
        self.discover.side_effect = RuntimeError("mock discovery failure")
        with mock.patch("builtins.print"):
            result = chatbot.chat("Aaj kuch comedy dekhna hai")
        self._assert_envelope(result)
        self.assertEqual(result["recommendations"], [])
        self.assertIn("Maaf karo", result["reply"])
        self.completion.assert_not_called()

    def test_ambiguous_message_asks_clarifying_question(self):
        result = chatbot.chat("hello")
        self.discover.assert_not_called()
        self.completion.assert_not_called()
        self._assert_envelope(result)
        self.assertEqual(result["recommendations"], [])
        self.assertEqual(result.get("intent"), "clarify")
        self.assertTrue(result.get("suggestions"))

    def test_counts_ignore_numbers_inside_titles(self):
        self.assertEqual(chatbot._extract_count("3 comedy movies"), 3)
        self.assertEqual(chatbot._extract_count("two action movies"), 2)
        self.assertEqual(chatbot._extract_count("movies like 12 Angry Men"), 5)
        self.assertEqual(chatbot._extract_count("movies like 1917"), 5)


if __name__ == "__main__":
    unittest.main()
