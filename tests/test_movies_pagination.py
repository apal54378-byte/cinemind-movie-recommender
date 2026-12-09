"""Catalogue pagination contract for ``GET /movies``."""

import unittest

from backend.app import list_movies


class MoviePaginationTests(unittest.TestCase):
    def _page(self, limit, offset, sort_by="popularity"):
        return list_movies(
            limit=limit,
            offset=offset,
            sort_by=sort_by,
            genre=None,
            lang=None,
            not_lang=None,
            min_votes=0,
        )

    def test_response_includes_pagination_metadata(self):
        page = self._page(5, 0)
        self.assertEqual(set(page).issuperset({"results", "total", "offset", "limit", "has_more"}), True)
        self.assertEqual(page["offset"], 0)
        self.assertEqual(page["limit"], 5)
        self.assertGreater(page["total"], 5)
        self.assertEqual(len(page["results"]), 5)
        self.assertTrue(page["has_more"])

    def test_pages_do_not_overlap(self):
        first = self._page(4, 0)
        second = self._page(4, 4)
        first_ids = {str(m["movie_id"]) for m in first["results"]}
        second_ids = {str(m["movie_id"]) for m in second["results"]}
        self.assertEqual(len(first_ids), 4)
        self.assertEqual(len(second_ids), 4)
        self.assertFalse(first_ids & second_ids)

    def test_offset_past_end_is_empty_and_has_no_more(self):
        page = self._page(10, 10_000_000)
        self.assertEqual(page["results"], [])
        self.assertFalse(page["has_more"])
        self.assertEqual(page["total"], self._page(1, 0)["total"])

    def test_total_is_stable_across_offsets(self):
        a = self._page(3, 0)
        b = self._page(3, 30)
        self.assertEqual(a["total"], b["total"])


if __name__ == "__main__":
    unittest.main()
