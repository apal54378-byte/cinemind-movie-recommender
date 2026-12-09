"""
============================================================
CineMind — PostgreSQL-backed user data
============================================================
Every function here is scoped to one ``user_id`` and uses the
existing Stage 5 ORM models. Guests never call this module:
they keep using the legacy JSON storage untouched.

Design notes:
- Watchlist/preferences return the exact shapes the frontend
  already consumes, so the UI needs no data-shape changes.
- Activity events are best-effort: a logging failure never
  rolls back a successful watchlist/preference action.
- Derived preference tags reuse the pure helpers in
  ``backend.preferences`` so guest and user data stay consistent.
============================================================
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from . import insights as insights_mod
from . import preferences as prefs_mod
from . import recommendation_engine as engine
from .models import ActivityEvent, Preference, Watchlist
from .user_context import UserContext

_MAX_ACTIVITY_ROWS = 500


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _movie_row(movie_id) -> tuple[str, str]:
    """Resolve a movie id to ``(stored_id, title)`` or raise LookupError."""
    index = engine.find_movie_index_by_id(movie_id)
    if index is None:
        raise LookupError(f"movie_id '{movie_id}' not found.")
    row = engine.movie_metadata.iloc[index]
    return str(row["movie_id"]), str(row["Title"])


def _watchlist_entry(row: Watchlist) -> dict:
    entry = {
        "movie_id": str(row.movie_id),
        "title": str(row.title),
        "added_at": _iso(row.added_at),
    }
    details = engine.get_movie_details(row.movie_id)
    if details:
        entry.update(details)
    return entry


# ------------------------------------------------------------------
# Watchlist
# ------------------------------------------------------------------
def get_watchlist(db: Session, user_id: int) -> list:
    rows = db.scalars(
        select(Watchlist)
        .where(Watchlist.user_id == user_id)
        .order_by(Watchlist.added_at.asc(), Watchlist.movie_id.asc())
    ).all()
    return [_watchlist_entry(row) for row in rows]


def is_in_watchlist(db: Session, user_id: int, movie_id) -> bool:
    key = str(movie_id)
    found = db.scalar(
        select(Watchlist.movie_id).where(
            Watchlist.user_id == user_id,
            Watchlist.movie_id == key,
        )
    )
    return found is not None


def add_to_watchlist(db: Session, user_id: int, movie_id) -> dict:
    stored_id, title = _movie_row(movie_id)
    existing = db.get(Watchlist, {"user_id": user_id, "movie_id": stored_id})
    if existing is not None:
        return {**_watchlist_entry(existing), "added": False}

    row = Watchlist(user_id=user_id, movie_id=stored_id, title=title)
    db.add(row)
    try:
        db.commit()
        db.refresh(row)
        return {**_watchlist_entry(row), "added": True}
    except IntegrityError:
        # A concurrent insert won the race; return the stored row.
        db.rollback()
        existing = db.get(Watchlist, {"user_id": user_id, "movie_id": stored_id})
        if existing is None:
            raise
        return {**_watchlist_entry(existing), "added": False}
    except SQLAlchemyError:
        db.rollback()
        raise


def remove_from_watchlist(db: Session, user_id: int, movie_id) -> bool:
    result = db.execute(
        delete(Watchlist).where(
            Watchlist.user_id == user_id,
            Watchlist.movie_id == str(movie_id),
        )
    )
    db.commit()
    return bool(result.rowcount)


# ------------------------------------------------------------------
# Preferences / feedback
# ------------------------------------------------------------------
def _preference_entries(db: Session, user_id: int) -> tuple[list, list]:
    rows = db.scalars(
        select(Preference)
        .where(Preference.user_id == user_id)
        .order_by(Preference.created_at.asc(), Preference.movie_id.asc())
    ).all()
    liked = [
        {"movie_id": str(row.movie_id), "added_at": _iso(row.created_at)}
        for row in rows
        if row.action == "like"
    ]
    disliked = [
        {"movie_id": str(row.movie_id), "added_at": _iso(row.created_at)}
        for row in rows
        if row.action == "dislike"
    ]
    return liked, disliked


def get_preferences(db: Session, user_id: int) -> dict:
    liked, disliked = _preference_entries(db, user_id)
    return prefs_mod.with_stats(prefs_mod.make_preferences(liked, disliked))


def add_feedback(db: Session, user_id: int, movie_id, action: str) -> dict:
    if action not in prefs_mod.FEEDBACK_ACTIONS:
        raise ValueError(f"action must be one of {prefs_mod.FEEDBACK_ACTIONS}")
    stored_id, _ = _movie_row(movie_id)

    try:
        db.execute(
            delete(Preference).where(
                Preference.user_id == user_id,
                Preference.movie_id == stored_id,
            )
        )
        db.add(Preference(user_id=user_id, movie_id=stored_id, action=action))
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return get_preferences(db, user_id)


def clear_preferences(db: Session, user_id: int) -> dict:
    db.execute(delete(Preference).where(Preference.user_id == user_id))
    db.commit()
    return get_preferences(db, user_id)


# ------------------------------------------------------------------
# Activity / insights
# ------------------------------------------------------------------
def _json_safe(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return str(value)


def log_event(db: Session, user_id: int, event_type: str, **fields) -> None:
    """Append one activity event. Best-effort; never raises."""
    try:
        query = fields.pop("query", None)
        selected_movie = fields.pop("selected_movie", None)
        recommendations = fields.pop("recommendations", None)
        event = ActivityEvent(
            user_id=user_id,
            event_type=str(event_type)[:32],
            query=str(query)[:2000] if query is not None else None,
            selected_movie=(
                str(selected_movie)[:512] if selected_movie is not None else None
            ),
            recommendations=(
                _json_safe(list(recommendations))
                if isinstance(recommendations, (list, tuple))
                else None
            ),
            event_metadata=_json_safe(fields) if fields else None,
        )
        db.add(event)
        db.commit()
    except Exception:
        # Activity history is never allowed to break a user action.
        try:
            db.rollback()
        except Exception:
            pass


def log_search(db: Session, user_id: int, query: str, kind: str = "search") -> None:
    log_event(db, user_id, kind, query=str(query)[:200])


def log_view(db: Session, user_id: int, movie_id, title: str) -> None:
    """Record a movie detail view for one account (best-effort)."""
    log_event(
        db,
        user_id,
        "view",
        movie_id=str(movie_id)[:32],
        title=str(title)[:512],
    )


def get_recently_viewed(db: Session, user_id: int, limit: int = 12) -> list:
    """Distinct, newest-first recently viewed movies for one account."""
    rows = db.scalars(
        select(ActivityEvent)
        .where(
            ActivityEvent.user_id == user_id,
            ActivityEvent.event_type == "view",
        )
        .order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc())
        .limit(max(1, int(limit)) * 4)
    ).all()
    entries = [_activity_entry(row) for row in rows]
    return insights_mod.build_recently_viewed(entries, limit)


def log_recommendation(
    db: Session,
    user_id: int,
    selected_movie: str,
    recommendations: list,
    kind: str = "recommend",
) -> None:
    titles = [str(item.get("Title") or item) for item in recommendations][:20]
    log_event(
        db,
        user_id,
        kind,
        selected_movie=str(selected_movie)[:200],
        recommendations=titles,
    )


def _activity_entry(row: ActivityEvent) -> dict:
    entry = {
        "type": row.event_type,
        "timestamp": _iso(row.created_at),
    }
    if row.query is not None:
        entry["query"] = row.query
    if row.selected_movie is not None:
        entry["selected_movie"] = row.selected_movie
    if isinstance(row.recommendations, list):
        entry["recommendations"] = row.recommendations
    if isinstance(row.event_metadata, dict):
        entry.update(row.event_metadata)
    return entry


def get_insights(db: Session, user_id: int) -> dict:
    rows = db.scalars(
        select(ActivityEvent)
        .where(ActivityEvent.user_id == user_id)
        .order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc())
        .limit(_MAX_ACTIVITY_ROWS)
    ).all()
    entries = [_activity_entry(row) for row in reversed(rows)]
    return insights_mod.build_insights(
        entries,
        get_watchlist(db, user_id),
        get_preferences(db, user_id),
    )


# ------------------------------------------------------------------
# Chatbot request context
# ------------------------------------------------------------------
def get_chat_context(db: Session, user_id: int) -> UserContext:
    return UserContext(
        user_id=user_id,
        preferences=get_preferences(db, user_id),
        watchlist=get_watchlist(db, user_id),
    )
