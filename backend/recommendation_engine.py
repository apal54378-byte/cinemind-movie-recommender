"""
============================================================
CineMind — Recommendation Engine
============================================================

This module loads the EXISTING saved artifacts ONCE when the
backend starts and exposes the same recommendation logic that
was built in the Jupyter notebook:

    models/movie_embeddings.npy   <- (9828, 384) normalized embeddings
    models/faiss_index.bin          <- faiss.IndexFlatIP index
    models/movie_metadata.csv       <- movie details + Poster_Url

It provides:
    - find_movie(title)
    - get_movie_details(movie_id)
    - get_recommended_movie_details(title, n=10)

Do NOT retrain embeddings or rebuild FAISS per request.
Do NOT replace this with TF-IDF.
This IS the final Sentence Transformer + FAISS model.
============================================================
"""

from pathlib import Path
from collections import Counter
import re
import math
import threading
import numpy as np
import pandas as pd
import faiss

# ------------------------------------------------------------------
# 1. Robust path handling — locate models/ relative to this file
# ------------------------------------------------------------------
# Project layout:
#   cinemind-python/
#   ├── backend/
#   │   ├── recommendation_engine.py   <- this file
#   │   └── ...
#   └── models/
#       ├── movie_embeddings.npy
#       ├── faiss_index.bin
#       └── movie_metadata.csv
#
# Using __file__ avoids the fragile "../models/..." paths from the
# notebook and works no matter where you run `uvicorn` from.

# backend/ folder -> go up one level -> models/
_MODELS_DIR = Path(__file__).resolve().parent.parent / "models"

EMBEDDINGS_PATH = _MODELS_DIR / "movie_embeddings.npy"
FAISS_PATH = _MODELS_DIR / "faiss_index.bin"
METADATA_PATH = _MODELS_DIR / "movie_metadata.csv"

# These are the columns the notebook saved into movie_metadata.csv.
METADATA_COLUMNS = [
    "movie_id",
    "Title",
    "Release_Date",
    "Overview",
    "Popularity",
    "Vote_Count",
    "Vote_Average",
    "Original_Language",
    "Genre",
    "Poster_Url",
]


# ------------------------------------------------------------------
# 2. Load artifacts ONCE at import time (module-level singleton)
# ------------------------------------------------------------------
# These globals are created when the module is first imported.
# FastAPI imports this once at startup, so loading happens once.

def _check_artifacts_exist() -> None:
    """Raise a clear error if any artifact file is missing."""
    missing = [p for p in (EMBEDDINGS_PATH, FAISS_PATH, METADATA_PATH) if not p.exists()]
    if missing:
        names = "\n  - ".join(str(p) for p in missing)
        raise FileNotFoundError(
            "CineMind model artifacts not found. Please place these files "
            f"in the models/ folder:\n  - {names}"
        )


_check_artifacts_exist()

print("[CineMind] Loading movie_metadata.csv ...")
movie_metadata: pd.DataFrame = pd.read_csv(METADATA_PATH)

# Some notebooks save movie_id, some don't. If missing, create it from
# the DataFrame index so every row has a stable id (kept aligned with
# embeddings/FAISS row order — see INDEX ALIGNMENT note below).
if "movie_id" not in movie_metadata.columns:
    movie_metadata["movie_id"] = movie_metadata.index

# Keep only the documented metadata columns that actually exist, to
# avoid accidentally returning notebook-internal columns.
_keep = [c for c in METADATA_COLUMNS if c in movie_metadata.columns]
movie_metadata = movie_metadata[_keep].copy()

print(f"[CineMind] Loaded {len(movie_metadata)} movies from metadata.")

print("[CineMind] Loading movie_embeddings.npy ...")
loaded_movie_embeddings: np.ndarray = np.load(EMBEDDINGS_PATH)
# faiss expects float32
if loaded_movie_embeddings.dtype != np.float32:
    loaded_movie_embeddings = loaded_movie_embeddings.astype(np.float32)
print(f"[CineMind] Embeddings shape: {loaded_movie_embeddings.shape}")

print("[CineMind] Loading faiss_index.bin ...")
loaded_faiss_index = faiss.read_index(str(FAISS_PATH))
print(f"[CineMind] FAISS index total vectors: {loaded_faiss_index.ntotal}")

# ------------------------------------------------------------------
# INDEX ALIGNMENT — critical safety check
# ------------------------------------------------------------------
# The FAISS index row order, embeddings row order and metadata row
# order MUST all correspond to the same movies. Verify once at startup.
n_meta = len(movie_metadata)
n_emb = loaded_movie_embeddings.shape[0]
n_faiss = loaded_faiss_index.ntotal
if not (n_meta == n_emb == n_faiss):
    raise RuntimeError(
        "INDEX ALIGNMENT ERROR!\n"
        f"  metadata rows   : {n_meta}\n"
        f"  embeddings rows : {n_emb}\n"
        f"  FAISS vectors   : {n_faiss}\n"
        "These must be equal. Re-export your artifacts from the notebook "
        "without reordering or filtering rows."
    )
print(f"[CineMind] Index alignment OK ({n_meta} movies). Engine ready.\n")


# ------------------------------------------------------------------
# 3. Reusable recommendation functions (notebook logic preserved)
# ------------------------------------------------------------------

def find_movie(title: str):
    """
    Find the DataFrame index of a movie by exact title match
    (case-insensitive, whitespace-trimmed).

    Returns the index (int) or None if not found.
    This preserves the exact logic from the notebook.
    """
    matches = movie_metadata[
        movie_metadata["Title"].str.lower().str.strip()
        == str(title).lower().strip()
    ]
    if matches.empty:
        return None
    return matches.index[0]


def get_movie_details(movie_id):
    """
    Return a movie's details as a dict, looked up by movie_id.
    Returns None if not found.

    Accepts either a numeric or string id (the frontend always sends
    strings, but movie_id may be stored as an int column).

    Source: movie_metadata (local). Never calls any external API.
    """
    # try the value exactly as given first
    movie_row = movie_metadata[movie_metadata["movie_id"] == movie_id]
    if movie_row.empty:
        # coerce numeric-looking ids so "0" and 0 both match int (or float) columns
        for cast in (int, float):
            try:
                movie_row = movie_metadata[
                    movie_metadata["movie_id"] == cast(movie_id)
                ]
            except (ValueError, TypeError):
                movie_row = movie_metadata.iloc[0:0]
            if not movie_row.empty:
                break
    if movie_row.empty:
        return None
    return movie_row.iloc[0].to_dict()


def get_recommended_movie_details(title: str, n: int = 10):
    """
    PRIMARY production recommendation function.

    Steps:
      1. find_movie(title)  -> get the movie's DataFrame index
      2. Take its pre-saved embedding (row = index)
      3. FAISS IndexFlatIP search (inner product == cosine, since
         embeddings are normalized)
      4. Skip the query movie itself + any exact-title duplicates
      5. Return top-n recommendations with Semantic_Similarity score

    Returns:
        (selected_movie_details, recommended_movies)
        selected_movie_details : dict  (the query movie's info)
        recommended_movies     : list[dict]

    If the movie is not found, returns (None, []).
    """
    movie_index = find_movie(title)
    if movie_index is None:
        print(f"Movie '{title}' not found.")
        return None, []

    # The embedding for this movie is at row `movie_index`
    query_vector = np.asarray(
        loaded_movie_embeddings[movie_index], dtype="float32"
    ).reshape(1, -1)

    # Search a few extra to allow skipping the query movie / duplicates
    search_scores, search_indices = loaded_faiss_index.search(
        query_vector, n + 10
    )

    recommended_movies = []
    normalized_title = str(title).lower().strip()

    selected_movie_details = movie_metadata.iloc[movie_index].to_dict()

    for score, movie_idx in zip(search_scores[0], search_indices[0]):
        # safety: faiss may return -1 if fewer results
        if movie_idx < 0 or movie_idx >= len(movie_metadata):
            continue

        current_title = str(movie_metadata.iloc[movie_idx]["Title"]).lower().strip()

        # skip the query movie itself
        if movie_idx == movie_index:
            continue
        # skip exact-title duplicates
        if current_title == normalized_title:
            continue

        movie_details = movie_metadata.iloc[movie_idx].to_dict()
        movie_details["Semantic_Similarity"] = round(float(score), 4)
        movie_details["Reasons"] = build_reasons(selected_movie_details, movie_details)
        recommended_movies.append(movie_details)

        if len(recommended_movies) == n:
            break

    return selected_movie_details, recommended_movies


# ------------------------------------------------------------------
# 4. Small helper used by the search endpoint
# ------------------------------------------------------------------

def search_movies(query: str, limit: int = 10):
    """
    Simple title substring search over local metadata.
    Case-insensitive. Returns a list of dicts.
    """
    q = str(query).lower().strip()
    if not q:
        return []
    mask = movie_metadata["Title"].str.lower().str.contains(q, na=False, regex=False)
    results = movie_metadata[mask].head(limit)
    # convert to plain list[dict] for clean JSON
    return [row.to_dict() for _, row in results.iterrows()]


# =====================================================================
# 5.  New features built ON TOP of the existing engine
#     ─ all of these rely on the same FAISS index + embeddings.
#     ─ No new model is created. No existing function is removed.
# =====================================================================

# ---- Theme / keyword definitions (deterministic — never from LLM) ----

GENRE_SEP_RE = re.compile(r"\s*[,/|]\s*")


def genre_list(value) -> list:
    """Comma/slash/pipe-separated genre string → list[str], NaN-safe."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return []
    if isinstance(value, list):
        return [str(g).strip() for g in value if str(g).strip()]
    return [g.strip() for g in GENRE_SEP_RE.split(str(value)) if g.strip()]


THEME_WORDS: dict = {
    "action":    {"action", "fight", "battle", "war", "chase", "hero",
                  "mission", "combat", "shoot", "agent", "crime", "thriller"},
    "romance":   {"romance", "romantic", "love", "lovers", "affair",
                  "wedding", "passion", "date", "relationship", "heart"},
    "emotion":   {"emotional", "feelings", "grief", "loss", "heartbreak",
                  "tear", "family", "bond", "drama", "hope", "healing"},
    "scifi":     {"sci-fi", "scifi", "science fiction", "space", "alien",
                  "future", "time travel", "robot", "technology", "mars",
                  "galaxy", "dimension", "cyberpunk", "dystopia", "ai"},
    "comedy":    {"comedy", "funny", "humor", "laugh", "hilarious",
                  "parody", "joke", "quirky", "slapstick"},
    "seriousness": {"serious", "dark", "grim", "gritty", "political",
                    "biography", "history", "documentary", "mystery", "detective"},
}
ALL_THEME_WORDS = frozenset(
    {w for words in THEME_WORDS.values() for w in words}
)

# Explicit likes have substantially more influence than watchlist affinity.
PERSONALIZED_WEIGHTS = {
    "candidate_relevance": 0.40,
    "liked_similarity": 0.30,
    "preferred_genre": 0.15,
    "seed_genre": 0.10,
    "watchlist_similarity": 0.05,
}
PERSONALIZED_DIVERSITY_WEIGHT = 0.12
PERSONALIZED_MAX_PRIMARY_GENRE_SHARE = 0.50
_MAX_SIMILARITY_SEEDS = 3


def themes_in_text(text: str) -> list:
    t = (str(text) or "").lower()
    return [theme for theme, words in THEME_WORDS.items()
            if any(w in t for w in words)]


def find_movie_index_by_id(movie_id):
    """
    Resolve a movie_id to its DataFrame index.
    Accepts str, int, or float. Returns None if not found.
    """
    if movie_id is None:
        return None
    target = str(movie_id).strip()
    mask = movie_metadata["movie_id"].astype(str) == target
    if mask.any():
        return movie_metadata[mask].index[0]
    for cast in (int, float):
        try:
            if movie_metadata["movie_id"].eq(cast(movie_id)).any():
                return movie_metadata[movie_metadata["movie_id"] == cast(movie_id)].index[0]
        except (ValueError, TypeError):
            pass
    return None


# ---- Precomputed lowered text columns (built once at import) ----

_title_lower = movie_metadata["Title"].astype(str).str.lower().str.strip()
_overview_lower = movie_metadata["Overview"].astype(str).str.lower()
_genre_lower = movie_metadata["Genre"].astype(str).str.lower()
_popularity = movie_metadata["Popularity"].astype(float)
_rating = movie_metadata["Vote_Average"].astype(float)

# Combined text and parsed genres for the keyword discovery fallback, plus
# the popularity range, are precomputed once instead of per row / per query.
_search_text = _overview_lower + " " + _genre_lower + " " + _title_lower
_genres_lower = [
    [g.lower() for g in genre_list(value) if g]
    for value in movie_metadata["Genre"]
]
_popularity_values = _popularity.to_numpy()
if _popularity_values.size:
    _popularity_min = float(np.nanmin(_popularity_values))
    _popularity_max = float(np.nanmax(_popularity_values))
else:
    _popularity_min = _popularity_max = 0.0
_popularity_range = _popularity_max - _popularity_min


# ------------------------------------------------------------------
# Why Recommended — deterministic explanation builder
# ------------------------------------------------------------------

def build_reasons(query_movie: dict, candidate_movie: dict,
                  user_preferences=None) -> dict:
    """
    Return {factors: {...}, reasons: [...]} for one recommendation
    without calling any LLM.  User preferences are optional.
    """
    q_genres = set(genre_list(query_movie.get("Genre")))
    c_genres = set(genre_list(candidate_movie.get("Genre")))
    genre_overlap = sorted(q_genres & c_genres)

    q_overview = str(query_movie.get("Overview") or "").lower()
    c_overview = str(candidate_movie.get("Overview") or "").lower()
    shared_words = sorted(w for w in ALL_THEME_WORDS if w in q_overview and w in c_overview)

    q_rating = _safe_float(query_movie.get("Vote_Average"))
    c_rating = _safe_float(candidate_movie.get("Vote_Average"))
    rating_close = (q_rating is not None and c_rating is not None
                    and abs(q_rating - c_rating) <= 1.0)

    sim = _safe_float(candidate_movie.get("Semantic_Similarity"))
    strong_semantic = sim is not None and sim >= 0.50

    pref_match = False
    if user_preferences:
        p_genres = set(user_preferences.get("preferred_genres", []))
        if p_genres and bool(c_genres & p_genres):
            pref_match = True

    reasons = []
    factors = {
        "semantic":  round(sim, 4) if sim is not None else None,
        "genre_overlap": genre_overlap,
        "theme_overlap": shared_words,
        "rating_close": rating_close,
        "preference_match": pref_match,
    }

    if candidate_movie.get("Personalized_Ranking"):
        liked_similarity = _safe_float(candidate_movie.get("Liked_Similarity")) or 0.0
        preferred_genre = _safe_float(candidate_movie.get("Preferred_Genre_Affinity")) or 0.0
        seed_genre = _safe_float(candidate_movie.get("Seed_Genre_Match")) or 0.0
        watchlist_affinity = _safe_float(candidate_movie.get("Watchlist_Affinity")) or 0.0
        diversity_penalty = _safe_float(candidate_movie.get("Diversity_Penalty")) or 0.0
        diversity_protected = bool(candidate_movie.get("Diversity_Protected"))
        factors.update({
            "liked_similarity": round(liked_similarity, 4),
            "liked_movie_match": candidate_movie.get("Liked_Movie_Match"),
            "preferred_genre_affinity": round(preferred_genre, 4),
            "seed_genre_match": round(seed_genre, 4),
            "watchlist_affinity": round(watchlist_affinity, 4),
            "watchlist_movie_match": candidate_movie.get("Watchlist_Movie_Match"),
            "discovery_relevance": _safe_float(candidate_movie.get("Discovery_Relevance")),
            "ranking_relevance_type": candidate_movie.get("Ranking_Relevance_Type"),
            "diversity_penalty": round(diversity_penalty, 4),
            "diversity_protected": diversity_protected,
        })
        reasons = []
        ranking_type = candidate_movie.get("Ranking_Relevance_Type", "semantic")
        discovery_relevance = _safe_float(candidate_movie.get("Discovery_Relevance"))
        if ranking_type == "discovery_relevance" and discovery_relevance is not None and discovery_relevance > 0:
            reasons.append(f"Local discovery relevance contributes to this match ({discovery_relevance:.2f}).")
        elif sim is not None and sim > 0:
            reasons.append(f"Semantic similarity contributes to this match ({sim:.2f}).")
        if seed_genre > 0 and genre_overlap:
            reasons.append(f"Shares genres with your selected movie: {', '.join(genre_overlap)}.")
        if preferred_genre > 0:
            matched = sorted(c_genres & set((user_preferences or {}).get("preferred_genres", [])))
            if matched:
                reasons.append(f"Matches genres from your likes: {', '.join(matched)}.")
        if liked_similarity > 0:
            liked_title = str(candidate_movie.get("Liked_Movie_Match") or "").strip()
            suffix = f" such as {liked_title}" if liked_title else ""
            reasons.append(f"Similar to movies you've liked{suffix}.")
        if watchlist_affinity > 0:
            watch_title = str(candidate_movie.get("Watchlist_Movie_Match") or "").strip()
            suffix = f" such as {watch_title}" if watch_title else ""
            reasons.append(f"Similar to movies in your watchlist{suffix}.")
        if diversity_penalty > 0 or diversity_protected:
            reasons.append("Selected to keep this recommendation set varied.")
        if not reasons:
            reasons.append("Retained from the local candidate set for this request.")
        return {"factors": factors, "reasons": reasons}

    if strong_semantic:
        reasons.append(
            f"Semantically similar (cosine score {sim:.2f})."
        )
    elif sim is not None and sim > 0:
        reasons.append(
            f"Modest semantic similarity ({sim:.2f}) — a broader find."
        )
    if genre_overlap:
        reasons.append(f"Shares genres: {', '.join(genre_overlap)}.")
    if shared_words:
        reasons.append(f"Overlapping themes: {', '.join(shared_words[:3])}.")
    if rating_close:
        reasons.append(f"Similar audience ratings ({q_rating:.1f} vs {c_rating:.1f}).")
    if pref_match:
        reasons.append("Matches genres you've liked before.")
    if not reasons:
        reasons.append("Emerges from the engine's semantic neighbourhood.")
    return {"factors": factors, "reasons": reasons}


def build_discovery_reasons(query, candidate):
    q = str(query or "").strip()
    keywords = [kw for kw in _keywords_from(q) if len(kw) > 2]
    q_themes = themes_in_text(q)
    candidate_text = " ".join([
        str(candidate.get("Title") or ""),
        str(candidate.get("Overview") or ""),
        str(candidate.get("Genre") or ""),
    ]).lower()
    matched_keywords = sorted({kw for kw in keywords if kw in candidate_text})
    candidate_themes = themes_in_text(candidate.get("Overview") or "")
    theme_overlap = sorted(set(q_themes) & set(candidate_themes))
    genres = [str(g).strip() for g in genre_list(candidate.get("Genre")) if str(g).strip()]
    relevance = _safe_float(candidate.get("Relevance"))
    rating = _safe_float(candidate.get("Vote_Average"))

    reasons = []
    if matched_keywords:
        reasons.append(f"Matches your search terms: {', '.join(matched_keywords[:4])}.")
    if theme_overlap:
        reasons.append(f"Matches the {', '.join(theme_overlap[:3])} mood.")
    elif q_themes:
        reasons.append(f"Related to the {', '.join(q_themes[:2])} theme.")
    if genres:
        reasons.append(f"Fits the {genres[0]} genre.")
    if rating is not None and rating >= 7:
        reasons.append(f"Strong audience rating ({rating:.1f}).")
    if relevance is not None and relevance > 0:
        reasons.append(f"Discovery relevance {relevance:.2f}.")
    if not reasons:
        reasons.append("Chosen from the local catalogue for this request.")
    return {
        "factors": {
            "semantic": None,
            "relevance": relevance,
            "matched_keywords": matched_keywords,
            "theme_overlap": theme_overlap,
            "genres": genres,
            "rating": rating,
        },
        "reasons": reasons,
    }


def _safe_float(val):
    if val is None:
        return None
    try:
        f = float(val)
        return f if not math.isnan(f) else None
    except (ValueError, TypeError):
        return None


# ------------------------------------------------------------------
# More Like This — by movie_id (not just title string)
# ------------------------------------------------------------------

def more_like_this(movie_id, n: int = 8):
    """
    Same FAISS path as get_recommended_movie_details, but keyed on
    movie_id rather than a title string.  Returns (selected, recs).
    """
    movie_index = find_movie_index_by_id(movie_id)
    if movie_index is None:
        return None, []

    query_vector = np.asarray(
        loaded_movie_embeddings[movie_index], dtype="float32"
    ).reshape(1, -1)

    scores, indices = loaded_faiss_index.search(query_vector, n + 12)
    selected_movie = movie_metadata.iloc[movie_index].to_dict()
    normalized_title = str(selected_movie["Title"]).lower().strip()

    recs = []
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0 or idx >= len(movie_metadata):
            continue
        if idx == movie_index:
            continue
        current_title = str(movie_metadata.iloc[idx]["Title"]).lower().strip()
        if current_title == normalized_title:
            continue
        movie_details = movie_metadata.iloc[idx].to_dict()
        movie_details["Semantic_Similarity"] = round(float(score), 4)
        movie_details["Reasons"] = build_reasons(selected_movie, movie_details)
        recs.append(movie_details)
        if len(recs) >= n:
            break
    return selected_movie, recs


# ------------------------------------------------------------------
# Personalized ranking
# ------------------------------------------------------------------

def recommend_personalized(title: str, n: int = 10, user_preferences: dict = None):
    """FAISS retrieval followed by weighted, user-scoped taste ranking."""
    movie_index = find_movie(title)
    if movie_index is None:
        return None, []

    query_vector = np.asarray(
        loaded_movie_embeddings[movie_index], dtype="float32"
    ).reshape(1, -1)

    candidate_count = min(loaded_faiss_index.ntotal, max(n * 10, n + 40, 50))
    scores, indices = loaded_faiss_index.search(query_vector, candidate_count)
    selected_movie = movie_metadata.iloc[movie_index].to_dict()
    candidates = []
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0 or idx >= len(movie_metadata):
            continue
        if idx == movie_index:
            continue
        movie_details = movie_metadata.iloc[idx].to_dict()
        if str(movie_details.get("Title") or "").strip().casefold() == str(selected_movie.get("Title") or "").strip().casefold():
            continue
        movie_details["Semantic_Similarity"] = round(float(score), 4)
        movie_details["_Candidate_Index"] = int(idx)
        candidates.append(movie_details)

    recommendations = rerank_personalized_candidates(
        candidates, user_preferences=user_preferences, n=n,
        reference_movie=selected_movie,
    )
    for movie in recommendations:
        movie.pop("_Candidate_Index", None)
    return selected_movie, recommendations


def _entry_indices(entries) -> list[tuple[int, str]]:
    resolved = []
    seen = set()
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        movie_id = entry.get("movie_id")
        idx = find_movie_index_by_id(movie_id) if movie_id is not None else None
        if idx is None:
            title = entry.get("Title") or entry.get("title")
            idx = find_movie(title) if title else None
        if idx is None or idx in seen:
            continue
        seen.add(idx)
        resolved.append((int(idx), str(movie_metadata.iloc[idx].get("Title") or "")))
    return resolved


def _similarity_to_entries(candidate_index, entries) -> tuple[float, str | None]:
    if candidate_index is None or not entries:
        return 0.0, None
    try:
        candidate = np.asarray(loaded_movie_embeddings[int(candidate_index)], dtype=np.float32)
        source_indices = [idx for idx, _ in entries]
        source_vectors = np.asarray(loaded_movie_embeddings[source_indices], dtype=np.float32)
        similarities = np.clip(source_vectors @ candidate, 0.0, 1.0)
    except (IndexError, TypeError, ValueError):
        return 0.0, None
    order = np.argsort(similarities)[::-1]
    top = [float(similarities[i]) for i in order[:_MAX_SIMILARITY_SEEDS]]
    return (sum(top) / len(top), entries[int(order[0])][1]) if top else (0.0, None)


def _candidate_id(row: dict) -> str:
    value = row.get("movie_id")
    if value is None:
        return ""
    try:
        if isinstance(value, (float, np.floating)) and math.isnan(float(value)):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _diversify_recommendations(rows: list[dict], n: int) -> list[dict]:
    """Greedy genre/embedding diversity rerank over the local candidate pool."""
    remaining = list(rows)
    chosen = []
    genre_counts = Counter()
    genre_cap = max(1, int(math.ceil(max(n, 1) * PERSONALIZED_MAX_PRIMARY_GENRE_SHARE)))
    while remaining and len(chosen) < n:
        primary_genres = {
            id(row): (genre_list(row.get("Genre"))[:1] or [""])[0]
            for row in remaining
        }
        limited = [
            row for row in remaining
            if not primary_genres[id(row)] or genre_counts[primary_genres[id(row)]] < genre_cap
        ]
        protected = bool(limited and len(limited) < len(remaining))
        options = limited or remaining
        best_row = None
        best_rank = -float("inf")
        for row in options:
            row_genres = set(genre_list(row.get("Genre")))
            redundancy = 0.0
            candidate_idx = row.get("_Candidate_Index")
            for selected in chosen:
                overlap = _jaccard(row_genres, set(genre_list(selected.get("Genre"))))
                semantic_overlap = 0.0
                selected_idx = selected.get("_Candidate_Index")
                if candidate_idx is not None and selected_idx is not None:
                    try:
                        semantic_overlap = float(np.clip(np.dot(
                            loaded_movie_embeddings[int(candidate_idx)],
                            loaded_movie_embeddings[int(selected_idx)],
                        ), 0.0, 1.0))
                    except (IndexError, TypeError, ValueError):
                        semantic_overlap = 0.0
                redundancy = max(redundancy, 0.65 * semantic_overlap + 0.35 * overlap)
            penalty = PERSONALIZED_DIVERSITY_WEIGHT * redundancy
            rank_score = float(row.get("_Base_Personalized_Score", 0.0)) - penalty
            row["Diversity_Penalty"] = round(penalty, 4)
            row["Diversity_Protected"] = protected
            row["Score_Contributions"]["diversity"] = round(-penalty, 4)
            row["Final_Score"] = round(rank_score, 4)
            if rank_score > best_rank:
                best_rank, best_row = rank_score, row
        if best_row is None:
            break
        best_row["Reasons"] = build_reasons(
            best_row.get("_Reference_Movie") or {}, best_row,
            best_row.get("_User_Preferences") or {},
        )
        genre = primary_genres.get(id(best_row), "")
        if genre:
            genre_counts[genre] += 1
        chosen.append(best_row)
        remaining.remove(best_row)
    for row in chosen:
        row.pop("_Base_Personalized_Score", None)
        row.pop("_Reference_Movie", None)
        row.pop("_User_Preferences", None)
    return chosen


def rerank_personalized_candidates(candidates, user_preferences=None, n=10, reference_movie=None) -> list[dict]:
    """Apply user signals, hard exclusions, deterministic explanations, and diversity."""
    prefs = user_preferences if isinstance(user_preferences, dict) else {}
    likes = _entry_indices(prefs.get("liked_movies"))
    watchlist = _entry_indices(prefs.get("watchlist"))
    preferred_genres = {
        str(value).strip() for value in prefs.get("preferred_genres", [])
        if str(value).strip()
    }
    liked_ids = {_candidate_id(item) for item in prefs.get("liked_movies", []) if isinstance(item, dict)}
    disliked_ids = {_candidate_id(item) for item in prefs.get("disliked_movies", []) if isinstance(item, dict)}
    watchlist_ids = {_candidate_id(item) for item in prefs.get("watchlist", []) if isinstance(item, dict)}
    liked_titles = {str(item.get("Title") or item.get("title") or "").strip().casefold() for item in prefs.get("liked_movies", []) if isinstance(item, dict)}
    disliked_titles = {str(item.get("Title") or item.get("title") or "").strip().casefold() for item in prefs.get("disliked_movies", []) if isinstance(item, dict)}
    watchlist_titles = {str(item.get("Title") or item.get("title") or "").strip().casefold() for item in prefs.get("watchlist", []) if isinstance(item, dict)}
    reference = reference_movie if isinstance(reference_movie, dict) else {}
    reference_genres = set(genre_list(reference.get("Genre")))
    normalized_rows = []

    for item in candidates if isinstance(candidates, list) else []:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        row_id = _candidate_id(row)
        row_title = str(row.get("Title") or "").strip().casefold()
        candidate_idx = row.get("_Candidate_Index")
        if candidate_idx is None and row_id:
            candidate_idx = find_movie_index_by_id(row_id)
        if row_id in disliked_ids or row_title in disliked_titles:
            continue
        if row_id in liked_ids or row_id in watchlist_ids or row_title in liked_titles or row_title in watchlist_titles:
            continue
        candidate_genres = set(genre_list(row.get("Genre")))
        semantic_value = row.get("Semantic_Similarity")
        if semantic_value is None:
            semantic_value = row.get("Semantic_Score")
        relevance_type = "semantic" if semantic_value is not None else "discovery_relevance"
        if semantic_value is None:
            semantic_value = row.get("Relevance", 0.0)
        candidate_relevance = _safe_float(semantic_value) or 0.0
        candidate_relevance = min(max(candidate_relevance, 0.0), 1.0)
        seed_genre = len(candidate_genres & reference_genres) / len(candidate_genres) if candidate_genres and reference_genres else 0.0
        preferred_genre = len(candidate_genres & preferred_genres) / len(candidate_genres) if candidate_genres and preferred_genres else 0.0
        liked_similarity, liked_match = _similarity_to_entries(candidate_idx, likes)
        watchlist_similarity, watchlist_match = _similarity_to_entries(candidate_idx, watchlist)
        contributions = {
            "candidate_relevance": PERSONALIZED_WEIGHTS["candidate_relevance"] * candidate_relevance,
            "liked_similarity": PERSONALIZED_WEIGHTS["liked_similarity"] * liked_similarity,
            "preferred_genre": PERSONALIZED_WEIGHTS["preferred_genre"] * preferred_genre,
            "seed_genre": PERSONALIZED_WEIGHTS["seed_genre"] * seed_genre,
            "watchlist_similarity": PERSONALIZED_WEIGHTS["watchlist_similarity"] * watchlist_similarity,
        }
        row.update({
            "Semantic_Similarity": round(candidate_relevance, 4) if relevance_type == "semantic" else row.get("Semantic_Similarity"),
            "Discovery_Relevance": round(candidate_relevance, 4) if relevance_type == "discovery_relevance" else None,
            "Ranking_Relevance_Type": relevance_type,
            "Liked_Similarity": round(liked_similarity, 4),
            "Liked_Movie_Match": liked_match,
            "Preferred_Genre_Affinity": round(preferred_genre, 4),
            "Seed_Genre_Match": round(seed_genre, 4),
            "Genre_Match": round(seed_genre, 4),
            "Watchlist_Affinity": round(watchlist_similarity, 4),
            "Watchlist_Movie_Match": watchlist_match,
            "Preference_Match": round(preferred_genre, 4),
            "Score_Contributions": {key: round(value, 4) for key, value in contributions.items()},
            "Personalized_Ranking": True,
            "_Candidate_Index": candidate_idx,
            "_Base_Personalized_Score": sum(contributions.values()),
            "_Reference_Movie": reference,
            "_User_Preferences": prefs,
        })
        normalized_rows.append(row)
    return _diversify_recommendations(normalized_rows, max(0, int(n)))


def _jaccard(a: set, b: set) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 0.0


# ------------------------------------------------------------------
# What-If recommendations — attribute-weighted re-ranking
# ------------------------------------------------------------------

DIMENSION_MAP: dict = {
    "action":    "action",
    "romance":   "romance",
    "emotion":   "emotion",
    "scifi":     "scifi",
    "comedy":    "comedy",
    "seriousness": "seriousness",
}


def what_if_recommendations(title: str, weights: dict, n: int = 8):
    """
    Seed movie → FAISS neighbours → re-ranked by the weighted
    attribute score.  Weights are 0-100 for each dimension.
    """
    movie_index = find_movie(title)
    if movie_index is None:
        return None, []

    query_vector = np.asarray(
        loaded_movie_embeddings[movie_index], dtype="float32"
    ).reshape(1, -1)

    scores, indices = loaded_faiss_index.search(query_vector, max(n * 6, 30))
    selected_movie = movie_metadata.iloc[movie_index].to_dict()
    normalized_title = str(selected_movie["Title"]).lower().strip()

    normalised_weights = {k: max(0.0, min(100.0, weights.get(k, 0))) / 100.0
                          for k in DIMENSION_MAP}
    total_w = sum(normalised_weights.values())

    recs = []
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0 or idx >= len(movie_metadata):
            continue
        if idx == movie_index:
            continue
        current_title = str(movie_metadata.iloc[idx]["Title"]).lower().strip()
        if current_title == normalized_title:
            continue

        cand = movie_metadata.iloc[idx].to_dict()
        sem = float(score)
        attr_score = _attribute_score(cand, normalised_weights, total_w)
        final = 0.5 * sem + 0.5 * attr_score

        cand["Semantic_Similarity"] = round(sem, 4)
        cand["Attribute_Score"]     = round(attr_score, 4)
        cand["Final_Score"]         = round(final, 4)
        cand["Reasons"]             = build_reasons(selected_movie, cand)
        recs.append(cand)

    recs.sort(key=lambda r: r["Final_Score"], reverse=True)
    return selected_movie, recs[:n]


def _attribute_score(cand: dict, w: dict, total_w: float) -> float:
    """Simple keyword-hit ratio for each dimension, averaged by weights."""
    if total_w <= 0:
        return 0.0
    text = (
        " "
        .join([
            str(cand.get("Overview") or ""),
            str(cand.get("Genre") or ""),
        ])
    ).lower()
    score = 0.0
    for dim_key, dim_label in DIMENSION_MAP.items():
        dw = w.get(dim_key, 0.0)
        if dw <= 0:
            continue
        words = THEME_WORDS.get(dim_label, set())
        hits = sum(1 for wd in words if wd in text)
        score += dw * (hits / max(len(words), 1))
    return score / total_w


# ------------------------------------------------------------------
# AI Discovery — semantic + keyword grounding
#     When sentence-transformers IS available the query is embedded
#     with all-MiniLM-L6-v2 and searched via FAISS.  When it is
#     NOT available (the current runtime) a deterministic keyword /
#     theme + popularity ranking is used.
#     In every case only real movies from the local dataset appear.
# ------------------------------------------------------------------

_sent_model = None
_sent_available = None  # None = not attempted; False = failed; True = loaded
_sent_model_lock = threading.Lock()
_sent_model_cond = threading.Condition(_sent_model_lock)
_sent_model_loading = False


def _load_sentence_model():
    """Lazy-load all-MiniLM-L6-v2 (only used if installed).

    Only one thread performs the expensive import/initialization; other
    callers wait on a condition instead of holding the shared lock while
    the model downloads. A failed attempt is cached so it is not retried.
    """
    global _sent_model, _sent_available, _sent_model_loading

    with _sent_model_cond:
        if _sent_available is not None:
            return bool(_sent_available and _sent_model is not None)
        if _sent_model_loading:
            while _sent_model_loading:
                _sent_model_cond.wait()
            return bool(_sent_available and _sent_model is not None)
        _sent_model_loading = True

    model = None
    loaded = False
    try:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer("all-MiniLM-L6-v2")
        loaded = True
    except Exception as exc:
        print(f"[CineMind] WARNING: Sentence Transformer unavailable; AI Discovery will use keyword fallback ({type(exc).__name__}).")
    finally:
        with _sent_model_cond:
            _sent_model = model if loaded else None
            _sent_available = loaded
            _sent_model_loading = False
            _sent_model_cond.notify_all()
    return loaded


_STOPWORDS = frozenset({
    "the", "a", "an", "of", "to", "for", "and", "with", "like", "movies",
    "movie", "films", "film", "highly", "rated", "popular", "best", "give",
    "me", "suggest", "find", "some", "more", "that", "over", "night",
    "tonight", "i", "want", "need", "look", "show", "tell", "me",
})


def _keywords_from(text: str):
    tokens = re.findall(r"[a-zA-Z0-9']+", text.lower())
    return [t for t in tokens if t not in _STOPWORDS and len(t) >= 2]


def _normalised_population(idx: int) -> float:
    """Rank the popularity value relative to the dataset range."""
    if _popularity_values.size == 0:
        return 0.0
    if _popularity_range <= 0:
        return 0.5
    return float((_popularity_values[idx] - _popularity_min) / _popularity_range)


def _metadata_filter_mask(language=None, decade=None):
    """Boolean mask for metadata-level language/decade constraints."""
    mask = pd.Series(True, index=movie_metadata.index)
    if language:
        if "Original_Language" not in movie_metadata.columns:
            return None
        mask &= (
            movie_metadata["Original_Language"]
            .astype(str)
            .str.strip()
            .str.lower()
            .eq(str(language).strip().lower())
        )
    if decade:
        try:
            start_year = int(str(decade)[:4])
        except (TypeError, ValueError):
            return None
        years = pd.to_numeric(
            movie_metadata["Release_Date"].astype(str).str[:4], errors="coerce"
        )
        mask &= years.between(start_year, start_year + 9)
    return mask


def _fill_filtered_rows(query, mask, limit, exclude_indices):
    """Fill a short filtered result list with real catalogue rows.

    Used only when language/decade filters leave fewer semantic matches
    than requested. Rows still come from the local metadata; ranking is
    by audience rating + popularity, and reasons are generated from the
    query just like normal discovery.
    """
    if limit <= 0 or mask is None:
        return []
    frame = movie_metadata[mask]
    if frame.empty:
        return []
    frame = frame[~frame.index.isin(exclude_indices)]
    if frame.empty:
        return []
    rating = pd.to_numeric(frame["Vote_Average"], errors="coerce").fillna(0)
    popularity = pd.to_numeric(frame["Popularity"], errors="coerce").fillna(0)
    order = (rating.rank(pct=True) + popularity.rank(pct=True)).sort_values(
        ascending=False
    ).index
    results = []
    for idx in order[:limit]:
        row = movie_metadata.loc[idx].to_dict()
        row["Relevance"] = 0.0
        row["Reasons"] = build_discovery_reasons(query, row)
        results.append(row)
    return results


def discover_movies(query: str, limit: int = 12, language=None, decade=None) -> list:
    """
    Grounded movie discovery that never invents titles.

    - Embeds the query with all-MiniLM-L6-v2 if available.
    - Falls back to keyword/theme scoring otherwise.
    - Optionally boosts rating / popularity when the query implies it.
    - Optional ``language`` / ``decade`` hard filters narrow the local
      catalogue (metadata only); they never add movies.
    """
    q = query.strip()
    if not q:
        return []

    mask = (
        _metadata_filter_mask(language=language, decade=decade)
        if (language or decade) else None
    )
    if mask is not None and not bool(mask.any()):
        return []

    keywords = _keywords_from(q)
    wants_rating  = any(k in keywords for k in ("rated", "rating", "best", "great", "top"))
    wants_popular = any(k in keywords for k in ("popular", "trending", "famous", "hit"))

    # --- strategy 1: real semantic search via all-MiniLM-L6-v2 ---
    if _load_sentence_model():
        q_emb = _sent_model.encode([q], normalize_embeddings=True).astype("float32")
        search_k = limit * 4
        if mask is not None:
            search_k = min(len(movie_metadata), max(limit * 40, 400))
        scores, indices = loaded_faiss_index.search(q_emb, search_k)

        results = []
        seen = set()
        for score, idx in zip(scores[0], indices[0]):
            if idx < 0 or idx >= len(movie_metadata):
                continue
            if mask is not None and not bool(mask.iloc[idx]):
                continue
            sem = float(score)
            popularity_boost = 0.15 * _normalised_population(idx) if wants_popular else 0
            rating_boost = 0.15 * (_rating.iloc[idx] / 10.0 if not math.isnan(_rating.iloc[idx]) else 0) if wants_rating else 0
            final = sem + popularity_boost + rating_boost
            row = movie_metadata.iloc[idx].to_dict()
            row["Relevance"] = round(final, 4)
            row["Semantic_Score"] = round(sem, 4)
            row["Reasons"] = build_discovery_reasons(q, row)
            results.append(row)
            seen.add(idx)
            if len(results) >= limit:
                break
        if mask is not None and len(results) < limit:
            results.extend(
                _fill_filtered_rows(q, mask, limit - len(results), seen)
            )
        results.sort(key=lambda r: r["Relevance"], reverse=True)
        return results[:limit]

    # --- strategy 2 (fallback): keyword / theme + popularity ranking ---
    q_themes = themes_in_text(q)
    q_lower = q.lower()

    # score = kw_hits + theme_hits*2 + genre_hint*3 + popular_boost*1.5
    scored = []
    for i, overview_text in enumerate(_search_text):
        if mask is not None and not bool(mask.iloc[i]):
            continue
        kw_hits = sum(1 for kw in keywords if kw in overview_text)
        theme_hits = sum(1 for th in q_themes if th in overview_text)
        genre_hint_hits = sum(1 for g in _genres_lower[i]
                              if g in q_lower or q_lower in g)
        if kw_hits == 0 and theme_hits == 0 and genre_hint_hits == 0:
            continue
        raw = kw_hits + theme_hits * 2.0 + genre_hint_hits * 3.0
        if wants_popular:
            raw += _normalised_population(i) * 1.5
        if wants_rating:
            raw += (_rating.iloc[i] / 10.0) * 1.2
        scored.append((raw, i))
    if not scored:
        return _fill_filtered_rows(q, mask, limit, set()) if mask is not None else []
    scored.sort(key=lambda t: t[0], reverse=True)
    top_raw = scored[0][0]
    results = []
    used = set()
    for raw, i in scored[:limit]:
        row = movie_metadata.iloc[i].to_dict()
        row["Relevance"] = round(raw / top_raw, 4) if top_raw > 0 else 0
        row["Reasons"] = build_discovery_reasons(q, row)
        results.append(row)
        used.add(i)
    if mask is not None and len(results) < limit:
        results.extend(_fill_filtered_rows(q, mask, limit - len(results), used))
    return results


def filter_candidates(rows, language=None, decade=None) -> list:
    """Hard-filter already-retrieved candidates.

    Only narrows the local candidate list; it never adds or invents
    movies. ``language`` is an ISO-ish metadata code (``en``, ``hi``,
    ``ko`` ...) and ``decade`` is the starting year (e.g. ``1990``).
    """
    if not language and not decade:
        return list(rows or [])
    wanted_language = str(language or "").strip().lower()
    start_year = None
    if decade:
        try:
            start_year = int(str(decade)[:4])
        except (TypeError, ValueError):
            start_year = None

    filtered = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if wanted_language:
            code = str(row.get("Original_Language") or "").strip().lower()
            if code != wanted_language:
                continue
        if start_year is not None:
            try:
                year = int(str(row.get("Release_Date") or "")[:4])
            except (TypeError, ValueError):
                continue
            if not (start_year <= year <= start_year + 9):
                continue
        filtered.append(row)
    return filtered

