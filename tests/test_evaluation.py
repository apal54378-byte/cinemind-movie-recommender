"""Offline recommendation metrics — pure helpers, no model needed."""

import unittest

from backend.evaluation import (
    dcg_at_k,
    genre_diversity,
    genre_overlap,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
)


class RankingMetricsTests(unittest.TestCase):
    def test_precision_at_k(self):
        self.assertEqual(precision_at_k(["a", "b", "c"], {"a", "c"}, 2), 0.5)
        self.assertEqual(precision_at_k(["a", "b"], {"a", "b"}, 5), 1.0)
        self.assertEqual(precision_at_k([], {"a"}, 5), 0.0)
        self.assertEqual(precision_at_k(["a"], {"a"}, 0), 0.0)

    def test_recall_at_k(self):
        self.assertAlmostEqual(recall_at_k(["a", "b", "c"], {"a", "c", "d"}, 3), 2 / 3)
        self.assertEqual(recall_at_k(["a"], set(), 3), 0.0)
        self.assertEqual(recall_at_k(["a"], {"a"}, 0), 0.0)

    def test_dcg_rewards_relevance_and_position(self):
        relevance = {"a": 2.0, "b": 1.0}
        good = dcg_at_k(["a", "b"], relevance, 2)
        bad = dcg_at_k(["b", "a"], relevance, 2)
        self.assertGreater(good, bad)
        self.assertEqual(dcg_at_k([], relevance, 2), 0.0)

    def test_ndcg_is_bounded_and_ideal_is_one(self):
        relevance = {"a": 2.0, "b": 1.0, "c": 1.0}
        ideal = ndcg_at_k(["a", "b", "c"], relevance, 3)
        self.assertAlmostEqual(ideal, 1.0)
        self.assertLess(ndcg_at_k(["c", "a"], relevance, 2), 1.0)
        self.assertGreaterEqual(ndcg_at_k(["c", "a"], relevance, 2), 0.0)
        self.assertEqual(ndcg_at_k(["a"], {}, 2), 0.0)

    def test_genre_overlap(self):
        recs = [{"Genre": "Action|Sci-Fi"}, {"Genre": "Comedy"}, {"Genre": "Drama"}]
        self.assertAlmostEqual(genre_overlap(["action"], recs), 1 / 3)
        self.assertEqual(genre_overlap([], recs), 0.0)
        self.assertEqual(genre_overlap(["action"], []), 0.0)

    def test_genre_diversity_counts_distinct_genres(self):
        recs = [{"Genre": "Action|Sci-Fi"}, {"Genre": "action"}, {"Genre": "Drama"}]
        self.assertEqual(genre_diversity(recs), 3)
        self.assertEqual(genre_diversity([]), 0)


if __name__ == "__main__":
    unittest.main()
