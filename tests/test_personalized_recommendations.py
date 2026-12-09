"""Deterministic tests for personalized reranking over mocked FAISS candidates."""

import unittest
from unittest import mock

import numpy as np
import pandas as pd

from backend import recommendation_engine as engine


class _FakeFaiss:
    ntotal = 8

    def search(self, query, count):
        indices = np.array([[0, 1, 2, 3, 4, 5, 6, 7]], dtype=np.int64)[:, :count]
        scores = np.array([[1.0, 0.88, 0.73, 0.95, 0.80, 0.75, 0.78, 0.79]], dtype=np.float32)[:, :count]
        return scores, indices


class PersonalizedRecommendationTests(unittest.TestCase):
    def setUp(self):
        self.metadata = pd.DataFrame([
            {"movie_id": i, "Title": title, "Genre": genre, "Overview": overview,
             "Vote_Average": 7.0}
            for i, title, genre, overview in [
                (0, "Seed", "Action", "mission adventure"),
                (1, "Liked Anchor", "Science Fiction", "space future"),
                (2, "Disliked Film", "Horror", "dark haunted story"),
                (3, "Seed Similar", "Action", "mission chase"),
                (4, "Taste Similar", "Science Fiction", "space time travel"),
                (5, "Saved Film", "Adventure", "journey"),
                (6, "Comedy Choice", "Comedy", "funny story"),
                (7, "Watchlist Similar", "Drama", "journey and family"),
            ]
        ])
        self.embeddings = np.asarray([
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.1, 0.0, 0.99],
            [0.9, 0.1, 0.0],
            [0.1, 0.9, 0.0],
            [0.0, 0.0, 1.0],
            [0.0, 0.0, -1.0],
            [0.05, 0.2, 0.97],
        ], dtype=np.float32)
        self.embeddings /= np.linalg.norm(self.embeddings, axis=1, keepdims=True)
        self.patches = [
            mock.patch.object(engine, "movie_metadata", self.metadata),
            mock.patch.object(engine, "loaded_movie_embeddings", self.embeddings),
            mock.patch.object(engine, "loaded_faiss_index", _FakeFaiss()),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _prefs(self):
        return {
            "liked_movies": [{"movie_id": "1"}],
            "disliked_movies": [{"movie_id": "2"}],
            "preferred_genres": ["Science Fiction"],
            "watchlist": [{"movie_id": "5"}],
        }

    def test_empty_profile_still_returns_useful_faiss_recommendations(self):
        selected, recommendations = engine.recommend_personalized("Seed", 4, {})
        self.assertEqual(selected["Title"], "Seed")
        self.assertEqual(len(recommendations), 4)
        self.assertTrue(all(row["Personalized_Ranking"] for row in recommendations))
        self.assertTrue(all(row["Semantic_Similarity"] >= 0 for row in recommendations))

    def test_disliked_movies_and_already_saved_or_liked_movies_are_filtered(self):
        _, recommendations = engine.recommend_personalized("Seed", 8, self._prefs())
        ids = {str(row["movie_id"]) for row in recommendations}
        self.assertNotIn("2", ids)
        self.assertNotIn("1", ids)
        self.assertNotIn("5", ids)

    def test_dislikes_only_still_returns_recommendations_after_hard_filtering(self):
        _, recommendations = engine.recommend_personalized(
            "Seed", 4, {"disliked_movies": [{"movie_id": "2"}]}
        )
        self.assertEqual(len(recommendations), 4)
        self.assertNotIn("2", {str(row["movie_id"]) for row in recommendations})

    def test_liked_similarity_can_outweigh_a_higher_seed_similarity(self):
        _, recommendations = engine.recommend_personalized("Seed", 4, self._prefs())
        titles = [row["Title"] for row in recommendations]
        self.assertLess(titles.index("Taste Similar"), titles.index("Seed Similar"))
        liked = next(row for row in recommendations if row["Title"] == "Taste Similar")
        self.assertEqual(liked["Liked_Movie_Match"], "Liked Anchor")
        self.assertGreater(liked["Score_Contributions"]["liked_similarity"], 0)
        self.assertTrue(any("you've liked" in reason for reason in liked["Reasons"]["reasons"]))

    def test_watchlist_is_a_weaker_signal_and_has_grounded_reason(self):
        _, recommendations = engine.recommend_personalized("Seed", 8, self._prefs())
        row = next(item for item in recommendations if item["Title"] == "Watchlist Similar")
        self.assertGreater(row["Score_Contributions"]["watchlist_similarity"], 0)
        self.assertLess(
            engine.PERSONALIZED_WEIGHTS["watchlist_similarity"],
            engine.PERSONALIZED_WEIGHTS["liked_similarity"],
        )
        self.assertTrue(any("watchlist" in reason for reason in row["Reasons"]["reasons"]))
        no_watchlist = engine.rerank_personalized_candidates(
            [self.metadata.iloc[7].to_dict()],
            {"liked_movies": [{"movie_id": "1"}]}, n=1,
        )[0]
        self.assertEqual(no_watchlist["Score_Contributions"]["watchlist_similarity"], 0)
        self.assertGreater(row["Watchlist_Affinity"], no_watchlist["Watchlist_Affinity"])

    def test_seed_free_explanation_names_local_relevance_not_semantic_similarity(self):
        row = engine.rerank_personalized_candidates(
            [{**self.metadata.iloc[6].to_dict(), "Relevance": 0.8}],
            {}, n=1,
        )[0]
        reasons = row["Reasons"]["reasons"]
        self.assertTrue(any("Local discovery relevance" in reason for reason in reasons))
        self.assertFalse(any("Semantic similarity" in reason for reason in reasons))
        self.assertIsNone(row["Reasons"]["factors"]["semantic"])
        self.assertEqual(row["Reasons"]["factors"]["discovery_relevance"], 0.8)

    def test_genre_cap_and_semantic_penalty_preserve_variety(self):
        candidates = [
            {**self.metadata.iloc[i].to_dict(), "Semantic_Similarity": 0.9 - i * 0.01,
             "_Candidate_Index": i}
            for i in (2, 3, 4, 5, 6, 7)
        ]
        ranked = engine.rerank_personalized_candidates(candidates, {}, n=4)
        primary = [sorted(engine.genre_list(row["Genre"]), key=str.casefold)[0] for row in ranked]
        self.assertLessEqual(max(primary.count(genre) for genre in set(primary)), 2)
        self.assertTrue(any(row["Diversity_Penalty"] > 0 or row["Diversity_Protected"] for row in ranked))
        self.assertTrue(all(
            any("varied" in reason for reason in row["Reasons"]["reasons"])
            for row in ranked
            if row["Diversity_Penalty"] > 0 or row["Diversity_Protected"]
        ))

    def test_standard_recommendation_order_and_payload_remain_unpersonalized(self):
        selected, recommendations = engine.get_recommended_movie_details("Seed", 3)
        self.assertEqual(selected["Title"], "Seed")
        self.assertEqual([row["Title"] for row in recommendations], [
            "Liked Anchor", "Disliked Film", "Seed Similar",
        ])
        self.assertTrue(all("Personalized_Ranking" not in row for row in recommendations))


if __name__ == "__main__":
    unittest.main()
