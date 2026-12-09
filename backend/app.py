"""
============================================================
CineMind — FastAPI Application
============================================================
Endpoints:
    GET  /                 -> health check + basic info
    GET  /search?q=...     -> search movies by title (local)
    POST /recommend        -> get recommendations for a movie
    GET  /movie/{movie_id} -> full movie details (local)
    POST /chat             -> chatbot (calls local engine + AI reply)
============================================================
"""

import os
import re
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from typing import Optional

# Load env vars from .env if python-dotenv is available (optional).
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # .env loading is optional; user can export vars manually

# Import the local recommendation engine (loads artifacts ONCE at import).
from . import recommendation_engine as engine
from . import chatbot as chatbot_module
from . import watchlist as watchlist_mod
from . import preferences as prefs_mod
from . import insights as insights_mod
from . import user_data
from . import rate_limit
from .chatbot import parse_whatif_phrase
from .auth import (
    get_optional_db,
    get_optional_user,
    require_csrf,
    router as auth_router,
)
from .profile import router as profile_router
from .models import User
from .user_context import (
    reset_user_context,
    set_user_context,
)

# ------------------------------------------------------------------
# CORS / origin configuration
# ------------------------------------------------------------------
_DEFAULT_ORIGINS = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "http://127.0.0.1:5500",
    "http://localhost:5500",
    "http://localhost:3000",
]


def _allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "").strip()
    if not raw:
        return list(_DEFAULT_ORIGINS)
    values = []
    for item in raw.split(","):
        value = item.strip().rstrip("/")
        if value and value != "*":
            values.append(value)
    return values or list(_DEFAULT_ORIGINS)


def _dev_origin_regex() -> str | None:
    if os.getenv("ENV", "development").strip().lower() == "production":
        return None
    return r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"


def _origin_is_allowed(origin: str | None) -> bool:
    if not origin:
        return True
    value = origin.strip().rstrip("/")
    if value in _allowed_origins():
        return True
    regex = _dev_origin_regex()
    return bool(regex and re.match(regex, value))


# ------------------------------------------------------------------
# App setup
# ------------------------------------------------------------------
app = FastAPI(
    title="CineMind",
    description=(
        "Semantic movie recommendation system using Sentence Transformer + "
        "FAISS. Movie data and posters come from local metadata only. "
        "Only the chatbot uses an external AI API."
    ),
    version="1.0.0",
)

# Serve the static frontend (HTML/CSS/JS) from /frontend at the root.
_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if _FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(_FRONTEND_DIR)), name="static")
    # Also serve CSS/JS at their plain relative paths so the same index.html
    # works both from FastAPI (http://127.0.0.1:8000/) and from a plain static
    # preview of the frontend/ folder (IDE live preview, Live Server, etc.).
    _CSS_DIR = _FRONTEND_DIR / "css"
    _JS_DIR = _FRONTEND_DIR / "js"
    _ASSETS_DIR = _FRONTEND_DIR / "assets"
    if _CSS_DIR.exists():
        app.mount("/css", StaticFiles(directory=str(_CSS_DIR)), name="css")
    if _JS_DIR.exists():
        app.mount("/js", StaticFiles(directory=str(_JS_DIR)), name="js")
    if _ASSETS_DIR.exists():
        app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="assets")

# Allow cross-origin requests from the approved frontend origins.
# Credentialed requests (session cookies) cannot use a wildcard origin,
# so development uses explicit localhost/127.0.0.1 origins plus a
# localhost-only regex; production uses ALLOWED_ORIGINS exclusively.
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_origin_regex=_dev_origin_regex(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "Authorization",
        "X-CSRF-Token",
        "X-Requested-With",
    ],
)


@app.middleware("http")
async def _origin_guard(request: Request, call_next):
    """Reject state-changing browser requests from unapproved origins.

    Non-browser clients (and the test client) do not send an Origin
    header, so they are unaffected. This complements SameSite=Lax and
    the CSRF token check for cookie-authenticated mutations.
    """
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("origin")
        if origin and not _origin_is_allowed(origin):
            return JSONResponse(
                status_code=403, content={"detail": "Origin not allowed."}
            )
    return await call_next(request)


app.include_router(auth_router)
app.include_router(profile_router)


# ------------------------------------------------------------------
# Request / response models
# ------------------------------------------------------------------
class RecommendRequest(BaseModel):
    movie: str          # movie title
    n: int = 5          # number of recommendations
    personalized: bool = False   # blend preference-based ranking (additive)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    history: list[str] = Field(default_factory=list, max_length=10)
    exclude_titles: list[str] = Field(default_factory=list, max_length=20)
    personalized: bool = False
    # Small, client-supplied references to the last shown cards. Lets
    # follow-ups like "isko like karo" resolve without server state.
    last_recommendations: list[dict] = Field(default_factory=list, max_length=10)


class WatchlistAddRequest(BaseModel):
    movie_id: str | int   # accept numeric ids from the JSON payload too


class FeedbackRequest(BaseModel):
    movie_id: str | int   # accept numeric ids from the JSON payload too
    action: str         # "like" | "dislike"


class CompareRequest(BaseModel):
    movies: list        # 2-3 movies, each a movie_id (or resolvable title)


class WhatIfRequest(BaseModel):
    movie: str = ""                  # seed movie title
    n: int = 8
    action: int = 0
    romance: int = 0
    emotion: int = 0
    scifi: int = 0
    comedy: int = 0
    seriousness: int = 0
    phrase: Optional[str] = None     # optional NLP slider phrase


class AIDiscoveryRequest(BaseModel):
    query: str
    n: int = 12


# ------------------------------------------------------------------
# Helper: clean NaN / numpy types before sending JSON
# ------------------------------------------------------------------
def _clean(obj):
    """Convert pandas/numpy values to plain JSON-friendly types."""
    import math
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    if isinstance(obj, (int,)):
        return obj
    if isinstance(obj, float):
        if math.isnan(obj):
            return None
        return obj
    if hasattr(obj, "item"):  # numpy scalar
        return _clean(obj.item())
    return obj


def _as_user(value) -> User | None:
    """Normalise FastAPI's ``Depends`` default for direct unit-test calls."""
    return value if isinstance(value, User) else None



# ------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------

@app.get("/")
def root():
    """
    Serve the frontend HTML directly at the root.
    This way the preview panel (which opens http://localhost:3000/)
    shows the website, not JSON.
    """
    index_file = _FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"app": "CineMind", "status": "running", "note": "frontend not found"}


@app.get("/api")
def api_info():
    """Health check + basic catalogue info (moved to /api so / shows the UI)."""
    return {
        "app": "CineMind",
        "status": "running",
        "movies_indexed": len(engine.movie_metadata),
        "embedding_dim": int(engine.loaded_movie_embeddings.shape[1]),
        "endpoints": [
            "GET  /api               (this health check)",
            "POST /auth/change-password  / GET /auth/sessions",
            "POST /auth/logout-all  / POST /auth/delete-account",
            "GET  /movies?limit&offset&sort_by",
            "GET  /search?q=TITLE",
            "POST /recommend  {movie, n, personalized}",
            "GET  /movie/{movie_id}",
            "GET  /recently-viewed",
            "POST /chat       {message}",
            "GET  /watchlist  / POST /watchlist/add  / DELETE /watchlist/remove/{id}",
            "GET  /profile  / PATCH /profile (authenticated profile)",
            "POST /auth/verify-email/confirm  / POST /auth/verify-email/resend",
            "POST /auth/password-reset/request  / POST /auth/password-reset/confirm",
            "POST /preferences/feedback   +  POST /preferences/reset",
            "GET  /insights",
            "POST /compare  {movies:[...]}",
            "POST /what-if   {movie, action, romance, ...}",
            "POST /ai-discovery {query}",
        ],
    }


@app.get("/movies")
def list_movies(
    limit: int = Query(50, description="Number of movies to return"),
    offset: int = Query(0, ge=0, description="Skip this many movies (pagination)"),
    sort_by: str = Query(
        "popularity",
        description=(
            "Sort order: popularity, rating, title, newest (by release date), "
            "favorites (most votes) or gems (high rating + low popularity)."
        ),
    ),
    genre: Optional[str] = Query(None, description="Genre filter (case-insensitive substring)"),
    lang: Optional[str] = Query(None, description="Keep only movies of this original language code"),
    not_lang: Optional[str] = Query(None, description="Exclude movies of this original language code"),
    min_votes: int = Query(0, description="Minimum Vote_Count required"),
):
    """
    Return a batch of movies from local metadata.

    Powers every home-page card row ("Trending Now", "Top Rated", plus the
    curated rows: New Releases, Hidden Gems, Fan Favorites, Around the World
    and genre rows) and is fully local — no external movie API.
    """
    # cap to avoid huge payloads
    limit = max(1, min(limit, 200))
    df = engine.movie_metadata.copy()

    # optional genre filter (case-insensitive substring, NaN-safe)
    if genre:
        g = str(genre).strip().lower()
        if g:
            df = df[df["Genre"].astype(str).str.lower().str.contains(g, na=False, regex=False)]
            if df.empty:
                return {"results": []}

    # optional language filters
    if lang:
        df = df[df["Original_Language"].astype(str).str.lower() == str(lang).strip().lower()]
        if df.empty:
            return {"results": []}
    if not_lang:
        df = df[df["Original_Language"].astype(str).str.lower() != str(not_lang).strip().lower()]
        if df.empty:
            return {"results": []}

    # optional minimum vote count (quality filter for curated rows)
    if min_votes > 0:
        df = df[df["Vote_Count"].astype(float) >= float(min_votes)]
        if df.empty:
            return {"results": []}

    if sort_by == "rating":
        results = df.sort_values("Vote_Average", ascending=False)
    elif sort_by == "title":
        results = df.sort_values("Title")
    elif sort_by == "newest":
        # Release_Date is stored as YYYY-MM-DD strings; lexicographic sort
        # matches chronological order, with any junk rows sinking to the end.
        results = df.sort_values("Release_Date", ascending=False)
    elif sort_by == "favorites":
        results = df.sort_values("Vote_Count", ascending=False)
    elif sort_by == "gems":
        # Hidden gems = highly rated films people may have missed.
        # score = rating − 0.6 × normalised popularity (popularity drags it down).
        pop = df["Popularity"].astype(float)
        pop_range = (pop.max() - pop.min()) + 1e-9
        norm_pop = (pop - pop.min()) / pop_range
        df = df.copy()
        df["_gem_score"] = df["Vote_Average"].astype(float) - 0.6 * norm_pop
        results = df.sort_values("_gem_score", ascending=False)
        results = results.drop(columns=["_gem_score"])
    else:  # default: popularity
        results = df.sort_values("Popularity", ascending=False)

    total = int(len(results))
    page = results.iloc[offset:offset + limit]
    return {
        "results": _clean([row.to_dict() for _, row in page.iterrows()]),
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(page) < total,
    }


@app.get("/search")
def search_movies(
    q: str = Query(..., description="Movie title to search"),
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
):
    """
    Search movies by title using local metadata.
    Returns a list of matching movies (substring match, case-insensitive).
    """
    q = q.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Query 'q' is required.")
    results = engine.search_movies(q, limit=10)
    current_user = _as_user(user)
    if current_user is not None:
        user_data.log_search(db, current_user.id, q, kind="search")
    else:
        insights_mod.log_search(q, kind="search")
    return {"query": q, "results": _clean(results)}


@app.post("/recommend")
def recommend(
    req: RecommendRequest,
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
    _csrf: None = Depends(require_csrf),
):
    """
    Get recommendations for a movie title using the local
    Sentence Transformer + FAISS engine.

    Calls engine.get_recommended_movie_details(title, n).
    """
    title = req.movie.strip()
    n = req.n
    if not title:
        raise HTTPException(status_code=400, detail="Field 'movie' is required.")
    if not (1 <= n <= 20):
        raise HTTPException(status_code=400, detail="'n' must be between 1 and 20.")

    current_user = _as_user(user)
    if req.personalized and current_user is None:
        raise HTTPException(
            status_code=401,
            detail="Sign in to use personalized recommendations.",
        )

    if req.personalized:
        preferences = (
            user_data.get_preferences(db, current_user.id)
            if current_user is not None
            else prefs_mod.get_preferences()
        )
        if current_user is not None:
            # The current account's watchlist is a softer taste signal.
            preferences["watchlist"] = user_data.get_watchlist(db, current_user.id)
        selected, recommendations = engine.recommend_personalized(
            title, n, preferences
        )
    else:
        selected, recommendations = engine.get_recommended_movie_details(title, n)

    if selected is None:
        raise HTTPException(status_code=404, detail=f"Movie '{title}' not found.")

    if current_user is not None:
        user_data.log_recommendation(
            db, current_user.id, title, recommendations, kind="recommend"
        )
    else:
        insights_mod.log_recommendation(title, recommendations, kind="recommend")

    return {
        "selected_movie": _clean(selected),
        "recommendations": _clean(recommendations),
        "personalized": req.personalized,
    }


@app.get("/movie/{movie_id}")
def movie_details(
    movie_id: str,
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
):
    """
    Get full details of a movie by its movie_id (from local metadata).

    The engine coerces both string and numeric ids, so "123" and 123 both
    resolve to the same movie. Opening these details also records a
    best-effort "view" event so the Recently Viewed row can be built.
    """
    details = engine.get_movie_details(movie_id)
    if details is None:
        raise HTTPException(status_code=404, detail=f"movie_id '{movie_id}' not found.")

    current_user = _as_user(user)
    title = details.get("Title", "")
    if current_user is not None:
        user_data.log_view(db, current_user.id, movie_id, title)
    else:
        insights_mod.log_view(movie_id, title)
    return _clean(details)


# ------------------------------------------------------------------
# Chat helpers: rate limiting, explicit actions, intent analytics
# ------------------------------------------------------------------
CHAT_RATE_LIMIT = 30          # requests
CHAT_RATE_WINDOW_SECONDS = 60


def _chat_rate_key(request: Request | None, current_user: User | None) -> str | None:
    if current_user is not None:
        return f"user:{current_user.id}"
    if request is None:
        return None
    return rate_limit.client_key(request)


def _enforce_chat_rate_limit(key: str | None) -> int:
    """Return seconds to wait when limited, else 0 (and record the hit)."""
    if not key:
        return 0
    wait = rate_limit.retry_after(
        "chat", key, CHAT_RATE_LIMIT, CHAT_RATE_WINDOW_SECONDS
    )
    if wait:
        return wait
    rate_limit.record("chat", key, CHAT_RATE_WINDOW_SECONDS)
    return 0


def _execute_chat_actions(actions, current_user: User | None, db: Session | None):
    """Run explicit user-requested actions after the chatbot reply.

    The chatbot never touches storage directly. It only returns action
    intents; this request-scoped helper performs them with the correct
    guest/account backend.
    """
    results = []
    for action in actions or []:
        if not isinstance(action, dict):
            continue
        kind = action.get("type")
        movie_id = action.get("movie_id")
        if kind not in {"like", "dislike", "watchlist_add", "watchlist_remove"}:
            continue
        if movie_id is None:
            continue
        try:
            if current_user is not None and db is not None:
                if kind in {"like", "dislike"}:
                    user_data.add_feedback(db, current_user.id, movie_id, kind)
                elif kind == "watchlist_add":
                    user_data.add_to_watchlist(db, current_user.id, movie_id)
                else:
                    user_data.remove_from_watchlist(db, current_user.id, movie_id)
            else:
                if kind in {"like", "dislike"}:
                    prefs_mod.add_feedback(movie_id, kind)
                elif kind == "watchlist_add":
                    watchlist_mod.add_to_watchlist(movie_id)
                else:
                    watchlist_mod.remove_from_watchlist(movie_id)
            results.append({**action, "ok": True})
        except Exception as exc:
            print(f"[CineMind] Chat action failed ({kind}): {exc}")
            results.append({**action, "ok": False})
    return results


def _log_chat_turn(result, message, current_user, db) -> None:
    """Best-effort product analytics; never breaks a chat request."""
    try:
        context = result.get("context") if isinstance(result, dict) else {}
        context = context if isinstance(context, dict) else {}
        fields = {
            "intent": result.get("intent", "unknown") if isinstance(result, dict) else "unknown",
            "message_len": len(message or ""),
            "recommendation_count": len(result.get("recommendations") or [])
            if isinstance(result, dict) else 0,
            "has_source": bool(result.get("source_movie"))
            if isinstance(result, dict) else False,
            "language": context.get("language", "unknown"),
            "slots": context.get("slots", {}),
        }
        if current_user is not None and db is not None:
            user_data.log_event(db, current_user.id, "chat_turn", **fields)
        else:
            insights_mod.log_event("chat_turn", **fields)
    except Exception as exc:
        print(f"[CineMind] Chat analytics skipped: {exc}")


@app.post("/chat")
def chat(
    req: ChatRequest,
    request: Request = None,
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
    _csrf: None = Depends(require_csrf),
):
    """
    Chatbot endpoint. The chatbot:
      1. Extracts movie title + count from the message.
      2. Calls the LOCAL recommendation engine.
      3. Uses the external AI ONLY to write a friendly reply.
    It NEVER invents movies.
    """
    message = req.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Field 'message' is required.")

    current_user = _as_user(user)
    if req.personalized and current_user is None:
        raise HTTPException(
            status_code=401,
            detail="Sign in to use personalized chat.",
        )

    wait = _enforce_chat_rate_limit(_chat_rate_key(request, current_user))
    if wait:
        raise HTTPException(
            status_code=429,
            detail="Too many chat requests. Please try again shortly.",
            headers={"Retry-After": str(wait)},
        )

    context_token = None
    if current_user is not None:
        try:
            context_token = set_user_context(
                user_data.get_chat_context(db, current_user.id)
            )
        except SQLAlchemyError:
            raise HTTPException(
                status_code=503,
                detail="Chat context is temporarily unavailable.",
            )

    try:
        result = chatbot_module.chat(
            message,
            history=req.history,
            exclude_titles=req.exclude_titles,
            personalized=req.personalized,
            last_recommendations=req.last_recommendations,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Chatbot error: {e}")
    finally:
        if context_token is not None:
            reset_user_context(context_token)

    _log_chat_turn(result, message, current_user, db)
    action_results = _execute_chat_actions(
        result.get("actions") if isinstance(result, dict) else None,
        current_user,
        db,
    )

    # log the interaction if a movie was actually recommended
    src = result.get("source_movie")
    recs = result.get("recommendations", [])
    if current_user is not None:
        if src and recs:
            user_data.log_recommendation(
                db, current_user.id, src.get("Title", "unknown"), recs,
                kind="recommend",
            )
        else:
            user_data.log_search(
                db, current_user.id, message, kind="search"
            )
    elif src and recs:
        insights_mod.log_recommendation(
            src.get("Title", "unknown"), recs, kind="recommend"
        )
    else:
        insights_mod.log_search(message, kind="search")

    payload = _clean(result)
    if action_results and isinstance(payload, dict):
        payload["action_results"] = _clean(action_results)
    return payload


# ------------------------------------------------------------------
# Watchlist
# ------------------------------------------------------------------

@app.get("/watchlist")
def get_watchlist(
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
):
    """All watchlist movies, enriched with live metadata."""
    current_user = _as_user(user)
    items = (
        user_data.get_watchlist(db, current_user.id)
        if current_user is not None
        else watchlist_mod.get_watchlist()
    )
    return {"results": _clean(items), "count": len(items)}


@app.post("/watchlist/add")
def watchlist_add(
    req: WatchlistAddRequest,
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
    _csrf: None = Depends(require_csrf),
):
    """Add a movie to the watchlist. Duplicates are ignored (returns added=False)."""
    current_user = _as_user(user)
    try:
        if current_user is not None:
            entry = user_data.add_to_watchlist(db, current_user.id, req.movie_id)
        else:
            entry = watchlist_mod.add_to_watchlist(req.movie_id)
    except LookupError:
        raise HTTPException(status_code=404, detail=f"movie_id '{req.movie_id}' not found.")
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Watchlist is temporarily unavailable.")
    return _clean(entry)


@app.delete("/watchlist/remove/{movie_id}")
def watchlist_remove(
    movie_id: str,
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
    _csrf: None = Depends(require_csrf),
):
    """Remove a movie from the watchlist."""
    current_user = _as_user(user)
    if current_user is not None:
        try:
            removed = user_data.remove_from_watchlist(db, current_user.id, movie_id)
        except SQLAlchemyError:
            db.rollback()
            raise HTTPException(
                status_code=503, detail="Watchlist is temporarily unavailable."
            )
    else:
        removed = watchlist_mod.remove_from_watchlist(movie_id)
    return {"removed": removed, "movie_id": movie_id, "in_watchlist": False}


@app.get("/watchlist/check/{movie_id}")
def watchlist_check(
    movie_id: str,
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
):
    """Is this movie already in the watchlist?"""
    current_user = _as_user(user)
    present = (
        user_data.is_in_watchlist(db, current_user.id, movie_id)
        if current_user is not None
        else watchlist_mod.is_in_watchlist(movie_id)
    )
    return {"movie_id": movie_id, "in_watchlist": present}


# ------------------------------------------------------------------
# Preferences & feedback
# ------------------------------------------------------------------

@app.get("/preferences")
def get_preferences(
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
):
    """Current user preferences (likes, dislikes, genres, themes)."""
    current_user = _as_user(user)
    prefs = (
        user_data.get_preferences(db, current_user.id)
        if current_user is not None
        else prefs_mod.get_preferences()
    )
    return _clean(prefs)


@app.post("/preferences/feedback")
def preferences_feedback(
    req: FeedbackRequest,
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
    _csrf: None = Depends(require_csrf),
):
    """Record a like / dislike for a movie."""
    action = req.action.lower()
    if action not in prefs_mod.FEEDBACK_ACTIONS:
        raise HTTPException(status_code=400, detail=f"action must be one of {prefs_mod.FEEDBACK_ACTIONS}")

    current_user = _as_user(user)
    try:
        if current_user is not None:
            prefs = user_data.add_feedback(db, current_user.id, req.movie_id, action)
        else:
            prefs = prefs_mod.add_feedback(req.movie_id, action)
    except LookupError:
        raise HTTPException(status_code=404, detail=f"movie_id '{req.movie_id}' not found.")
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503, detail="Preferences are temporarily unavailable."
        )

    title = "unknown"
    row = engine.get_movie_details(req.movie_id)
    if row:
        title = row.get("Title", "unknown")
    if current_user is not None:
        user_data.log_event(
            db, current_user.id, "feedback",
            action=action, movie_id=str(req.movie_id), title=title,
        )
    else:
        insights_mod.log_event(
            "feedback", action=action, movie_id=str(req.movie_id), title=title
        )
    return _clean({"ok": True, "action": action, "preferences": prefs})


@app.post("/preferences/reset")
def preferences_reset(
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
    _csrf: None = Depends(require_csrf),
):
    """Clear all preferences and feedback."""
    current_user = _as_user(user)
    if current_user is not None:
        try:
            prefs = user_data.clear_preferences(db, current_user.id)
        except SQLAlchemyError:
            db.rollback()
            raise HTTPException(
                status_code=503, detail="Preferences are temporarily unavailable."
            )
        user_data.log_event(db, current_user.id, "preferences", reset=True)
    else:
        insights_mod.log_event("preferences", reset=True)
        prefs = prefs_mod.clear_preferences()
    return _clean({"ok": True, "preferences": prefs})


# ------------------------------------------------------------------
# Insights
# ------------------------------------------------------------------

@app.get("/insights")
def insights(
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
):
    """Aggregate stats built from the local activity log."""
    current_user = _as_user(user)
    data = (
        user_data.get_insights(db, current_user.id)
        if current_user is not None
        else insights_mod.get_insights()
    )
    return _clean(data)


@app.get("/recently-viewed")
def recently_viewed(
    limit: int = Query(12, ge=1, le=50),
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
):
    """Distinct movies the visitor opened, newest first (account- or guest-scoped)."""
    current_user = _as_user(user)
    items = (
        user_data.get_recently_viewed(db, current_user.id, limit)
        if current_user is not None
        else insights_mod.get_recently_viewed(limit)
    )
    return {"results": _clean(items), "count": len(items)}


# ------------------------------------------------------------------
# Compare 2-3 movies
# ------------------------------------------------------------------

@app.post("/compare")
def compare(req: CompareRequest):
    """Compare 2-3 movies side by side (by id or title)."""
    movies = [str(m).strip() for m in req.movies if str(m).strip()]
    if len(movies) < 2:
        raise HTTPException(status_code=400, detail="Provide at least 2 movies to compare.")
    if len(movies) > 3:
        raise HTTPException(status_code=400, detail="Compare supports at most 3 movies.")

    details = []
    for movie in movies:
        # try id first, then a title match
        idx = engine.find_movie_index_by_id(movie)
        if idx is None:
            idx = engine.find_movie(movie)
        if idx is None:
            raise HTTPException(status_code=404, detail=f"Movie '{movie}' not found.")
        chart = {"query": movie}
        chart.update(engine.movie_metadata.iloc[idx].to_dict())
        details.append(chart)

    # similarity between movies (same embedding space) when >2 are given
    if len(details) == 2:
        sim = _pairwise_similarity(details[0], details[1])
        if sim is not None:
            details[0]["Pair_Similarity"] = sim
            details[1]["Pair_Similarity"] = sim

    return {"results": _clean(details)}


def _pairwise_similarity(a: dict, b: dict):
    """Cosine similarity between two movies using the existing embeddings."""
    ia = engine.find_movie_index_by_id(a.get("movie_id"))
    ib = engine.find_movie_index_by_id(b.get("movie_id"))
    if ia is None or ib is None:
        return None
    import numpy as np
    va = engine.loaded_movie_embeddings[ia]
    vb = engine.loaded_movie_embeddings[ib]
    return round(float(np.dot(va, vb)), 4)


# ------------------------------------------------------------------
# What-If recommendations (sliders + optional NLP phrase)
# ------------------------------------------------------------------

@app.post("/what-if")
def what_if(
    req: WhatIfRequest,
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
    _csrf: None = Depends(require_csrf),
):
    """Attribute-weighted re-ranking of the existing FAISS neighbourhood."""
    if not (1 <= req.n <= 20):
        raise HTTPException(status_code=400, detail="'n' must be between 1 and 20.")

    movie_title = req.movie.strip()
    weights = {
        "action": req.action,
        "romance": req.romance,
        "emotion": req.emotion,
        "scifi": req.scifi,
        "comedy": req.comedy,
        "seriousness": req.seriousness,
    }

    if req.phrase:
        parsed = parse_whatif_phrase(req.phrase)
        for dim, delta in parsed["adjustments"].items():
            weights[dim] = max(0, min(100, weights.get(dim, 0) + delta))
        if not movie_title and parsed["seed"]:
            movie_title = parsed["seed"]

    if not movie_title:
        raise HTTPException(
            status_code=400,
            detail="Provide a seed movie (or a phrase like 'like Interstellar but more action').",
        )

    selected, recommendations = engine.what_if_recommendations(movie_title, weights, req.n)
    if selected is None:
        raise HTTPException(status_code=404, detail=f"Movie '{movie_title}' not found.")

    current_user = _as_user(user)
    if current_user is not None:
        user_data.log_recommendation(
            db, current_user.id, movie_title, recommendations, kind="whatif"
        )
    else:
        insights_mod.log_recommendation(movie_title, recommendations, kind="whatif")
    return {
        "selected_movie": _clean(selected),
        "weights": {k: weights[k] for k in ("action", "romance", "emotion", "scifi", "comedy", "seriousness")},
        "recommendations": _clean(recommendations),
    }


# ------------------------------------------------------------------
# AI Discovery (grounded in the local dataset only)
# ------------------------------------------------------------------

@app.post("/ai-discovery")
def ai_discovery(
    req: AIDiscoveryRequest,
    user: User | None = Depends(get_optional_user),
    db: Session | None = Depends(get_optional_db),
    _csrf: None = Depends(require_csrf),
):
    """Discover movies from a natural-language query (never invents titles)."""
    query = req.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Field 'query' is required.")
    n = max(1, min(req.n, 24))
    results = engine.discover_movies(query, n)
    current_user = _as_user(user)
    if current_user is not None:
        user_data.log_search(db, current_user.id, query, kind="discovery")
    else:
        insights_mod.log_search(query, kind="discovery")
    return {"query": query, "results": _clean(results)}


# ------------------------------------------------------------------
# Run directly:  python -m backend.app
# or:            uvicorn backend.app:app --reload --port 8000
# ------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("backend.app:app", host=host, port=port, reload=True)
