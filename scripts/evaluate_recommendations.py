"""
============================================================
CineMind — offline recommendation evaluation
============================================================

Runs the production recommendation path over a sample of seed
movies and reports ranking-quality proxies that do not need
per-user ground truth:

    * genre_overlap@k   — share of recs sharing a genre with the seed
    * genre_diversity@k — distinct genres surfaced per seed
    * semantic sim@k    — mean cosine similarity of the top-k
    * precision@k / recall@k / nDCG@k — against a "same genre"
      pseudo-relevance judgement (a weak but stable sanity check)

Usage:
    .venv\\Scripts\\python.exe scripts/evaluate_recommendations.py
    .venv\\Scripts\\python.exe scripts/evaluate_recommendations.py --k 10 --samples 200
    .venv\\Scripts\\python.exe scripts/evaluate_recommendations.py --json out.json

The script only reads the existing artifacts. It never retrains or
mutates the model.
============================================================
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import evaluation as ev  # noqa: E402
from backend import recommendation_engine as engine  # noqa: E402


def _genre_set(movie: dict) -> set[str]:
    return ev.split_genres(movie.get("Genre", ""))


def _primary_genre(movie: dict) -> str | None:
    raw = str(movie.get("Genre", "")).replace("|", ",")
    first = raw.split(",")[0].strip().lower()
    return first or None


def _seed_titles(samples: int) -> list[str]:
    frame = engine.movie_metadata
    # Spread seeds across popularity so we do not only test blockbusters.
    frame = frame.sort_values("Popularity", ascending=False)
    step = max(1, len(frame) // max(1, samples))
    picked = frame.iloc[::step].head(samples)
    return [str(title) for title in picked["Title"].tolist()]


def evaluate(k: int = 10, samples: int = 120) -> dict:
    titles = _seed_titles(samples)
    rows = []
    for title in titles:
        selected, recs = engine.get_recommended_movie_details(title, n=k)
        if not selected or not recs:
            continue
        seed_genres = _genre_set(selected)
        # Pseudo-relevance: the recommendation shares the seed's *primary*
        # (first-listed) genre. Weaker than real ground truth, but it keeps
        # precision/recall/nDCG from being trivially perfect.
        primary = _primary_genre(selected)
        relevant = {
            str(r.get("movie_id"))
            for r in recs
            if primary and primary in _genre_set(r)
        }
        recommended_ids = [str(r.get("movie_id")) for r in recs]
        sims = [
            float(r.get("Semantic_Similarity"))
            for r in recs
            if r.get("Semantic_Similarity") is not None
        ]
        relevance_gain = {
            movie_id: 1.0 for movie_id in recommended_ids if movie_id in relevant
        }
        rows.append(
            {
                "seed": title,
                "genre_overlap": ev.genre_overlap(seed_genres, recs),
                "genre_diversity": ev.genre_diversity(recs),
                "mean_similarity": statistics.fmean(sims) if sims else 0.0,
                "precision": ev.precision_at_k(recommended_ids, relevant, k),
                "recall": ev.recall_at_k(recommended_ids, relevant, k),
                "ndcg": ev.ndcg_at_k(recommended_ids, relevance_gain, k),
            }
        )

    if not rows:
        return {"k": k, "samples": 0, "error": "No seeds resolved to a movie."}

    def mean(key: str) -> float:
        return round(statistics.fmean(row[key] for row in rows), 4)

    return {
        "k": k,
        "samples": len(rows),
        "mean_genre_overlap": mean("genre_overlap"),
        "mean_genre_diversity": round(
            statistics.fmean(row["genre_diversity"] for row in rows), 2
        ),
        "mean_semantic_similarity": mean("mean_similarity"),
        "mean_precision_at_k": mean("precision"),
        "mean_recall_at_k": mean("recall"),
        "mean_ndcg_at_k": mean("ndcg"),
        "per_seed": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CineMind offline recommendation metrics")
    parser.add_argument("--k", type=int, default=10, help="Cut-off for top-k metrics")
    parser.add_argument("--samples", type=int, default=120, help="Number of seed movies")
    parser.add_argument("--json", type=str, default="", help="Write the full report to this path")
    args = parser.parse_args(argv)

    report = evaluate(k=max(1, args.k), samples=max(1, args.samples))
    summary_keys = [key for key in report if key != "per_seed"]
    for key in summary_keys:
        print(f"{key:>24}: {report[key]}")

    if args.json:
        out = Path(args.json)
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nFull report written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
