"""
============================================================
CineMind — Watchlist (local JSON storage)
============================================================
Stores {movie_id, title, added_at} entries in
data/watchlist.json. The full movie details (poster, genres…)
are joined from the real dataset when the watchlist is read,
so the file itself stays small and the source of truth for
movie data is always models/movie_metadata.csv.
============================================================
"""

from .storage import load_json, save_json, update_json, now_iso
from . import recommendation_engine as engine

WATCHLIST_FILE = "watchlist.json"
WATCHLIST_DEFAULT = {"watchlist": []}


def _load() -> list:
    data = load_json(WATCHLIST_FILE, WATCHLIST_DEFAULT)
    entries = data.get("watchlist", []) if isinstance(data, dict) else []
    if not isinstance(entries, list):
        return []
    results = []
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("movie_id") or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        results.append(entry)
    return results


def _save(entries: list) -> None:
    save_json(WATCHLIST_FILE, {"watchlist": entries})


def is_in_watchlist(movie_id) -> bool:
    movie_id = str(movie_id)
    return any(str(e.get("movie_id")) == movie_id for e in _load())


def add_to_watchlist(movie_id) -> dict:
    """
    Add a movie (by id or title-ish id) to the watchlist.

    Returns the saved entry with `added=True` if it was inserted,
    or the existing one with `added=False` on a duplicate.
    Raises LookupError if the movie is not in the dataset.
    """
    movie_index = engine.find_movie_index_by_id(movie_id)
    if movie_index is None:
        raise LookupError(f"movie_id '{movie_id}' not found.")

    title = str(engine.movie_metadata.iloc[movie_index]["Title"])
    movie_id_key = str(engine.movie_metadata.iloc[movie_index]["movie_id"])

    def add(data):
        entries = data.get("watchlist", []) if isinstance(data, dict) else []
        if not isinstance(entries, list):
            entries = []
        for existing in entries:
            if isinstance(existing, dict) and str(existing.get("movie_id")) == movie_id_key:
                return {"watchlist": entries}, {**existing, "added": False}
        entry = {"movie_id": movie_id_key, "title": title, "added_at": now_iso()}
        entries.append(entry)
        return {"watchlist": entries}, {**entry, "added": True}

    return update_json(WATCHLIST_FILE, WATCHLIST_DEFAULT, add)


def remove_from_watchlist(movie_id) -> bool:
    """Remove a movie. Returns True if something was removed."""
    movie_id = str(movie_id)
    def remove(data):
        entries = data.get("watchlist", []) if isinstance(data, dict) else []
        if not isinstance(entries, list):
            entries = []
        remaining = [
            e for e in entries
            if not isinstance(e, dict) or str(e.get("movie_id")) != movie_id
        ]
        return {"watchlist": remaining}, len(remaining) != len(entries)

    return update_json(WATCHLIST_FILE, WATCHLIST_DEFAULT, remove)


def get_watchlist() -> list:
    """Full watchlist, enriched with live movie details from metadata."""
    entries = _load()
    results = []
    for entry in entries:
        row = engine.get_movie_details(entry.get("movie_id"))
        item = dict(entry)
        if row:
            item.update(row)
        results.append(item)
    return results


def filter_entries(entries, genre=None, theme=None) -> list:
    wanted_genre = str(genre or "").strip().lower()
    wanted_theme = str(theme or "").strip().lower()
    results = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if wanted_genre:
            genres = {str(g).strip().lower() for g in engine.genre_list(entry.get("Genre"))}
            if not any(wanted_genre in g or g in wanted_genre for g in genres if g):
                continue
        if wanted_theme:
            themes = {
                str(t).strip().lower()
                for t in engine.themes_in_text(entry.get("Overview") or "")
            }
            if not any(wanted_theme in t or t in wanted_theme for t in themes if t):
                continue
        results.append(entry)
    return results


def watchlist_count() -> int:
    return len(_load())
