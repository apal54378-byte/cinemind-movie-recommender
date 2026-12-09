"""
============================================================
CineMind — User preferences & feedback
============================================================
Guest likes/dislikes use shared guest state after import (or
the legacy JSON fallback); signed-in feedback is account-scoped
in PostgreSQL. Both expose the same preference document shape:

    {
        "liked_movies": [...],
        "disliked_movies": [...],
        "preferred_genres": [...],
        "preferred_themes": [...]
    }

preferred_genres and preferred_themes are *derived* from the
liked movies every time feedback is applied (never from an ML
re-train). They are persisted so the personalized ranking can
read them directly on the next request.
============================================================
"""

from collections import Counter

from .storage import load_json, save_json, update_json, now_iso
from . import recommendation_engine as engine

PREFS_FILE = "user_preferences.json"
PREFS_DEFAULT = {
    "liked_movies": [],
    "disliked_movies": [],
    "preferred_genres": [],
    "preferred_themes": [],
}
FEEDBACK_ACTIONS = ("like", "dislike")


def _load() -> dict:
    data = load_json(PREFS_FILE, PREFS_DEFAULT)
    base = dict(PREFS_DEFAULT)
    base.update(data or {})
    for key in ("liked_movies", "disliked_movies", "preferred_genres", "preferred_themes"):
        if not isinstance(base.get(key), list):
            base[key] = []
    return base


def _save(prefs: dict) -> None:
    save_json(PREFS_FILE, prefs)


def _recompute_tags(prefs: dict) -> dict:
    """
    Re-derive preferred genres & themes from the liked movies list.
    Uses the real dataset genres so we never invent categories.
    """
    genre_counts = {}
    theme_counts = {}
    for liked in prefs.get("liked_movies", []):
        row = engine.get_movie_details(liked.get("movie_id"))
        if not row:
            continue
        for genre in engine.genre_list(row.get("Genre")):
            genre_counts[genre] = genre_counts.get(genre, 0) + 1
        for theme in _themes_of(row.get("Overview")):
            theme_counts[theme] = theme_counts.get(theme, 0) + 1

    prefs["preferred_genres"] = sorted(genre_counts, key=lambda g: genre_counts[g], reverse=True)
    prefs["preferred_themes"] = sorted(theme_counts, key=lambda t: theme_counts[t], reverse=True)
    prefs["favorite_genres"] = [
        {"genre": g, "count": c}
        for g, c in sorted(genre_counts.items(), key=lambda kv: kv[1], reverse=True)
    ]
    return prefs


def _themes_of(overview: str) -> list:
    """Theme labels present in an overview text (see engine.THEME_WORDS)."""
    return engine.themes_in_text(overview or "")


def _profile_titles(entries) -> list:
    titles = []
    for entry in entries:
        title = ""
        if isinstance(entry, dict):
            title = str(entry.get("title") or entry.get("Title") or "").strip()
            if not title and entry.get("movie_id") is not None:
                row = engine.get_movie_details(entry.get("movie_id"))
                if row:
                    title = str(row.get("Title") or "").strip()
        elif entry is not None:
            title = str(entry).strip()
        if title:
            titles.append(title)
    return list(dict.fromkeys(titles))


def _profile_counts(entries, kind: str) -> Counter:
    counts = Counter()
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("movie_id") is None:
            continue
        row = engine.get_movie_details(entry.get("movie_id"))
        if not row:
            continue
        if kind == "genre":
            values = engine.genre_list(row.get("Genre"))
        else:
            values = engine.themes_in_text(row.get("Overview") or "")
        for value in values:
            value = str(value).strip()
            if value:
                counts[value] += 1
    return counts


def build_taste_profile(prefs=None, watchlist=None) -> dict:
    """Derive an explainable taste summary from current interaction records.

    Likes and dislikes remain explicit feedback. Watchlist genres are
    reported separately as softer interest so saving a movie cannot be
    mistaken for rating it positively.
    """
    if isinstance(prefs, dict):
        data = prefs
    else:
        data = get_preferences()
    # Keep the original one-argument API compatible with guest callers.
    # Authenticated callers may supply their already-scoped watchlist.
    watchlist = watchlist if isinstance(watchlist, list) else []
    liked = data.get("liked_movies", [])
    disliked = data.get("disliked_movies", [])
    liked = liked if isinstance(liked, list) else []
    disliked = disliked if isinstance(disliked, list) else []

    genres = _profile_counts(liked, "genre")
    themes = _profile_counts(liked, "theme")
    if not genres:
        for value in data.get("preferred_genres", []):
            value = str(value).strip()
            if value:
                genres[value] += 0
    if not themes:
        for value in data.get("preferred_themes", []):
            value = str(value).strip()
            if value:
                themes[value] += 0
    for item in data.get("favorite_genres", []):
        if not isinstance(item, dict):
            continue
        value = str(item.get("genre") or "").strip()
        if value and value not in genres:
            count = item.get("count")
            genres[value] = int(count) if isinstance(count, (int, float)) else 0

    liked_titles = _profile_titles(liked)
    disliked_titles = _profile_titles(disliked)
    disliked_genres = _profile_counts(disliked, "genre")
    disliked_themes = _profile_counts(disliked, "theme")
    genre_items = _distribution_items(genres)
    theme_items = _distribution_items(themes)
    avoided_genre_items = _distribution_items(disliked_genres)
    avoided_theme_items = _distribution_items(disliked_themes)
    watchlist_genres = _profile_counts(watchlist, "genre")
    watchlist_genre_items = _distribution_items(watchlist_genres)
    most_liked_movies = _profile_movie_summaries(liked)
    disliked_movies = _profile_movie_summaries(disliked)

    clauses = []
    if genre_items:
        clauses.append(
            "You tend to like " + ", ".join(item["name"] for item in genre_items[:3])
        )
    if avoided_genre_items:
        clauses.append(
            "you have disliked " + ", ".join(item["name"] for item in avoided_genre_items[:2])
        )
    if not clauses and (liked or disliked):
        clauses.append("Your profile reflects your movie ratings")
    if watchlist_genre_items:
        clauses.append(
            "your watchlist leans toward "
            + ", ".join(item["name"] for item in watchlist_genre_items[:2])
        )
    summary = "; ".join(clauses) + "." if clauses else (
        "Rate a few movies or add films to your watchlist to build your taste profile."
    )

    return {
        "total_likes": len([e for e in liked if isinstance(e, dict)]),
        "total_dislikes": len([e for e in disliked if isinstance(e, dict)]),
        "total_watchlist": len([e for e in watchlist if isinstance(e, dict)]),
        "liked_titles": liked_titles[:8],
        "disliked_titles": disliked_titles[:8],
        "most_liked_movies": most_liked_movies,
        "disliked_movies": disliked_movies,
        "genres": genre_items,
        "themes": theme_items,
        "avoided_genres": avoided_genre_items,
        "avoided_themes": avoided_theme_items,
        "watchlist_genres": watchlist_genre_items,
        "summary": summary,
        "has_data": bool(
            liked_titles or disliked_titles or genre_items or theme_items
            or watchlist_genre_items or watchlist
        ),
    }


def _distribution_items(counts: Counter) -> list:
    """Return deterministic genre/theme counts and share of tagged entries."""
    total = sum(counts.values())
    if not total:
        return []
    return [
        {
            "name": name,
            "count": count,
            "share": round(count * 100.0 / total, 1),
        }
        for name, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:8]
    ]


def _profile_movie_summaries(entries: list) -> list:
    """Return recent explicit movie ratings with metadata from the local catalogue."""
    movies = []
    seen = set()
    for entry in reversed(entries):
        if not isinstance(entry, dict) or entry.get("movie_id") is None:
            continue
        movie_id = str(entry["movie_id"])
        if movie_id in seen:
            continue
        seen.add(movie_id)
        row = engine.get_movie_details(movie_id)
        if not row:
            continue
        movies.append({
            "movie_id": movie_id,
            "title": str(row.get("Title") or ""),
            "genres": engine.genre_list(row.get("Genre")),
        })
        if len(movies) >= 8:
            break
    return movies


def make_preferences(liked_movies=None, disliked_movies=None) -> dict:
    """Build a preferences payload from explicit liked/disliked entries.

    This is the same shape as the JSON storage files and is reused by the
    PostgreSQL-backed user data layer, so derived genres/themes never drift
    between guest and authenticated storage.
    """
    prefs = dict(PREFS_DEFAULT)
    prefs["liked_movies"] = [
        dict(entry) for entry in (liked_movies or []) if isinstance(entry, dict)
    ]
    prefs["disliked_movies"] = [
        dict(entry) for entry in (disliked_movies or []) if isinstance(entry, dict)
    ]
    _recompute_tags(prefs)
    return prefs


def with_stats(prefs: dict) -> dict:
    """Attach the small derived counters the UI reads."""
    data = dict(prefs or {})
    stats = {
        "total_likes": len(data.get("liked_movies", [])),
        "total_dislikes": len(data.get("disliked_movies", [])),
        "preferred_genre_count": len(data.get("preferred_genres", [])),
    }
    return {**data, "stats": stats}


def get_preferences() -> dict:
    """Current preferences with a few derived stats for the UI."""
    return with_stats(_load())


def add_feedback(movie_id, action: str) -> dict:
    """
    Register a like or dislike for a movie.

    Raises LookupError if the movie is not in the dataset, and
    ValueError for an unknown action. Liking a movie also removes
    it from dislikes (and vice-versa).
    """
    if action not in FEEDBACK_ACTIONS:
        raise ValueError(f"action must be one of {FEEDBACK_ACTIONS}")

    if engine.find_movie_index_by_id(movie_id) is None:
        raise LookupError(f"movie_id '{movie_id}' not found.")

    movie_id = str(movie_id)

    def apply_feedback(data):
        prefs = dict(PREFS_DEFAULT)
        prefs.update(data if isinstance(data, dict) else {})
        for key in ("liked_movies", "disliked_movies", "preferred_genres", "preferred_themes"):
            if not isinstance(prefs.get(key), list):
                prefs[key] = []
        liked = [m for m in prefs["liked_movies"] if str(m.get("movie_id")) != movie_id]
        disliked = [m for m in prefs["disliked_movies"] if str(m.get("movie_id")) != movie_id]
        if action == "like":
            liked.append({"movie_id": movie_id, "added_at": now_iso()})
        else:
            disliked.append({"movie_id": movie_id, "added_at": now_iso()})
        prefs["liked_movies"] = liked
        prefs["disliked_movies"] = disliked
        _recompute_tags(prefs)
        return prefs, prefs

    return update_json(PREFS_FILE, PREFS_DEFAULT, apply_feedback)


def clear_preferences() -> dict:
    """Reset every preference and re-save the default shape."""
    _save(dict(PREFS_DEFAULT))
    return get_preferences()
