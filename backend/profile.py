"""Authenticated profile dashboard and safe profile editing endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from . import preferences, security, user_data
from .auth import get_current_user, require_csrf
from .db import get_db
from .models import User

AvatarKey = Literal["film", "star", "moon", "comet", "heart", "popcorn"]

router = APIRouter(tags=["profile"])


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    username: str | None = Field(default=None, min_length=3, max_length=50)
    bio: str | None = Field(default=None, max_length=500)
    avatar_key: AvatarKey | None = None

    @field_validator("full_name")
    @classmethod
    def _clean_full_name(cls, value: str | None) -> str | None:
        value = value.strip() if value is not None else None
        if value == "":
            return None
        if value and any(ord(char) < 32 for char in value):
            raise ValueError("Full name cannot contain control characters.")
        return value

    @field_validator("username")
    @classmethod
    def _clean_username(cls, value: str | None) -> str | None:
        return security.validate_username(value) if value is not None else None

    @field_validator("bio")
    @classmethod
    def _clean_bio(cls, value: str | None) -> str | None:
        value = value.strip() if value is not None else None
        if value == "":
            return None
        if value and any(ord(char) < 32 and char not in "\n\t" for char in value):
            raise ValueError("Bio contains unsupported control characters.")
        return value


def _dashboard_payload(db: Session, user: User) -> dict:
    prefs = user_data.get_preferences(db, user.id)
    watchlist = user_data.get_watchlist(db, user.id)
    insights = user_data.get_insights(db, user.id)
    taste = preferences.build_taste_profile(prefs, watchlist)
    return {
        "id": user.id,
        "full_name": user.full_name,
        "username": user.username,
        "email": user.email,
        "email_verified": user.email_verified,
        "bio": user.bio,
        "avatar_key": user.avatar_key or "film",
        "account_type": "Registered",
        "created_at": user.created_at,
        "last_login_at": user.last_login_at,
        "total_liked": prefs.get("stats", {}).get("total_likes", 0),
        "total_disliked": prefs.get("stats", {}).get("total_dislikes", 0),
        "total_watchlist": insights.get("watchlist_count", 0),
        "favorite_genres": prefs.get("favorite_genres", []),
        "taste_summary": taste,
        "recent_recommendations": insights.get("recently_recommended", [])[:8],
        "recently_viewed": user_data.get_recently_viewed(db, user.id, 8),
    }


@router.get("/profile")
def get_profile(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return only the authenticated account's profile and derived stats."""
    try:
        current = db.get(User, user.id)
        if current is None:
            raise HTTPException(status_code=401, detail="Authentication required.")
        return _dashboard_payload(db, current)
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Profile is temporarily unavailable.",
        ) from exc


@router.patch("/profile")
def update_profile(
    payload: ProfileUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _csrf: None = Depends(require_csrf),
):
    """Update profile fields for the current session's account only."""
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="No profile changes were provided.")

    current = db.get(User, user.id)
    if current is None:
        raise HTTPException(status_code=401, detail="Authentication required.")

    username = changes.get("username")
    if username:
        conflict = db.scalar(
            select(User.id).where(
                func.lower(User.username) == security.username_key(username),
                User.id != current.id,
            )
        )
        if conflict:
            raise HTTPException(status_code=409, detail="Username is already in use.")

    for field in ("full_name", "bio"):
        if field in changes:
            setattr(current, field, changes[field])
    if username:
        current.username = username
    if "avatar_key" in changes:
        current.avatar_key = changes["avatar_key"] or "film"

    try:
        db.commit()
        db.refresh(current)
        return _dashboard_payload(db, current)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Profile conflicts with another account.") from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Profile could not be updated right now.",
        ) from exc
