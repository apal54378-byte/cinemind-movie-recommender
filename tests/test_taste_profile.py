"""Request-time taste profile derivation from existing interaction records."""

import unittest

from backend import preferences


class TasteProfileTests(unittest.TestCase):
    def setUp(self):
        self.movies = {
            "1": {"Title": "Solar Voyage", "Genre": "Science Fiction, Adventure", "Overview": "A space mission."},
            "2": {"Title": "Quiet Hearts", "Genre": "Romance, Drama", "Overview": "A relationship and family story."},
            "3": {"Title": "City Laughs", "Genre": "Comedy", "Overview": "A funny parody."},
        }
        self._details = preferences.engine.get_movie_details
        preferences.engine.get_movie_details = lambda movie_id: self.movies.get(str(movie_id))

    def tearDown(self):
        preferences.engine.get_movie_details = self._details

    def test_empty_profile_has_no_invented_statistics(self):
        result = preferences.build_taste_profile({"liked_movies": [], "disliked_movies": []})
        self.assertEqual(result["total_likes"], 0)
        self.assertEqual(result["total_dislikes"], 0)
        self.assertEqual(result["total_watchlist"], 0)
        self.assertEqual(result["genres"], [])
        self.assertFalse(result["has_data"])

    def test_likes_only_produce_genre_counts_and_movie_summary(self):
        result = preferences.build_taste_profile({"liked_movies": [{"movie_id": "1"}]})
        self.assertEqual(result["total_likes"], 1)
        self.assertEqual(result["genres"][0]["name"], "Adventure")
        self.assertEqual(result["genres"][0]["count"], 1)
        self.assertEqual(result["genres"][0]["share"], 50.0)
        self.assertEqual(result["most_liked_movies"][0]["title"], "Solar Voyage")
        self.assertEqual(result["disliked_movies"], [])

    def test_dislikes_only_are_reported_as_avoided_not_liked(self):
        result = preferences.build_taste_profile({"disliked_movies": [{"movie_id": "2"}]})
        self.assertEqual(result["total_likes"], 0)
        self.assertEqual(result["total_dislikes"], 1)
        self.assertEqual(result["genres"], [])
        self.assertEqual(result["avoided_genres"][0]["name"], "Drama")
        self.assertEqual(result["disliked_movies"][0]["title"], "Quiet Hearts")

    def test_mixed_feedback_and_watchlist_are_kept_as_separate_signals(self):
        result = preferences.build_taste_profile(
            {
                "liked_movies": [{"movie_id": "1"}],
                "disliked_movies": [{"movie_id": "2"}],
            },
            [{"movie_id": "3", "title": "City Laughs"}],
        )
        self.assertEqual((result["total_likes"], result["total_dislikes"], result["total_watchlist"]), (1, 1, 1))
        self.assertEqual([item["name"] for item in result["genres"]], ["Adventure", "Science Fiction"])
        self.assertEqual([item["name"] for item in result["avoided_genres"]], ["Drama", "Romance"])
        self.assertEqual(result["watchlist_genres"][0]["name"], "Comedy")
        self.assertIn("watchlist leans toward Comedy", result["summary"])

    def test_watchlist_only_profile_does_not_claim_explicit_likes(self):
        result = preferences.build_taste_profile({}, [{"movie_id": "3"}])
        self.assertEqual(result["total_likes"], 0)
        self.assertEqual(result["genres"], [])
        self.assertEqual(result["watchlist_genres"][0]["name"], "Comedy")
        self.assertTrue(result["has_data"])


if __name__ == "__main__":
    unittest.main()
