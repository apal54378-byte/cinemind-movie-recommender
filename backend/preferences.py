"""
============================================================
CineMind — User preferences & feedback (local JSON)
============================================================
Likes / dislikes are stored in data/user_preferences.json:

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


def build_taste_profile(prefs=None) -> dict:
    data = prefs if isinstance(prefs, dict) else get_preferences()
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
    genre_items = [{"name": g, "count": c} for g, c in genres.most_common(8)]
    theme_items = [{"name": t, "count": c} for t, c in themes.most_common(8)]
    return {
        "total_likes": len([e for e in liked if isinstance(e, dict)]),
        "total_dislikes": len([e for e in disliked if isinstance(e, dict)]),
        "liked_titles": liked_titles[:8],
        "disliked_titles": disliked_titles[:8],
        "genres": genre_items,
        "themes": theme_items,
        "has_data": bool(liked_titles or disliked_titles or genre_items or theme_items),
    }


def get_preferences() -> dict:
    """Current preferences with a few derived stats for the UI."""
    prefs = _load()
    stats = {
        "total_likes": len(prefs.get("liked_movies", [])),
        "total_dislikes": len(prefs.get("disliked_movies", [])),
        "preferred_genre_count": len(prefs.get("preferred_genres", [])),
    }
    return {**prefs, "stats": stats}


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
