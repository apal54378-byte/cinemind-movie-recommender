"""
============================================================
CineMind — offline recommendation metrics
============================================================
Pure helpers used by ``scripts/evaluate_recommendations.py``.
They accept plain lists/dicts so they can be unit tested without
loading the FAISS index or a sentence model.
============================================================
"""

from __future__ import annotations

import math
import re


def precision_at_k(recommended, relevant, k: int) -> float:
    """Fraction of the top-k recommendations that are relevant."""
    if k <= 0:
        return 0.0
    top = list(recommended)[:k]
    if not top:
        return 0.0
    wanted = set(relevant)
    return sum(1 for item in top if item in wanted) / len(top)


def recall_at_k(recommended, relevant, k: int) -> float:
    """Fraction of relevant items found in the top-k recommendations."""
    wanted = set(relevant)
    if not wanted or k <= 0:
        return 0.0
    top = set(list(recommended)[:k])
    return len(top & wanted) / len(wanted)


def dcg_at_k(recommended, relevance: dict, k: int) -> float:
    total = 0.0
    for index, item in enumerate(list(recommended)[:k]):
        gain = max(0.0, float(relevance.get(item, 0.0)))
        if gain:
            total += (2 ** gain - 1) / math.log2(index + 2)
    return total


def ndcg_at_k(recommended, relevance: dict, k: int) -> float:
    """Normalised DCG@k against the ideal ordering of known gains."""
    if not relevance or k <= 0:
        return 0.0
    ideal = sorted((max(0.0, float(v)) for v in relevance.values()), reverse=True)
    best = sum(
        (2 ** gain - 1) / math.log2(index + 2)
        for index, gain in enumerate(ideal[:k])
        if gain
    )
    if best <= 0:
        return 0.0
    actual = 0.0
    for index, item in enumerate(list(recommended)[:k]):
        gain = max(0.0, float(relevance.get(item, 0.0)))
        if gain:
            actual += (2 ** gain - 1) / math.log2(index + 2)
    return min(1.0, actual / best)


_GENRE_SPLIT = re.compile(r"[|,]")


def split_genres(value) -> set[str]:
    """Parse a Genre cell that may be comma- or pipe-separated."""
    if value is None:
        return set()
    return {
        part.strip().lower()
        for part in _GENRE_SPLIT.split(str(value))
        if part.strip()
    }


def genre_overlap(seed_genres, recommendations, genre_key="Genre") -> float:
    """Share of recommendations sharing at least one genre with the seed."""
    seed = {str(genre).strip().lower() for genre in (seed_genres or []) if str(genre).strip()}
    if not seed or not recommendations:
        return 0.0
    hits = 0
    for movie in recommendations:
        raw = movie.get(genre_key, "") if isinstance(movie, dict) else ""
        if seed & split_genres(raw):
            hits += 1
    return hits / len(recommendations)


def genre_diversity(recommendations, genre_key="Genre") -> int:
    """Count distinct genres represented across a recommendation list."""
    seen = set()
    for movie in recommendations:
        raw = movie.get(genre_key, "") if isinstance(movie, dict) else ""
        seen.update(split_genres(raw))
    return len(seen)
