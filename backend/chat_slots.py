"""
============================================================
CineMind — Chatbot slot extraction (Phase 0)
============================================================

Lightweight, dependency-free extraction of the non-movie context a
user mentions: occasion, company size, available time, energy, audio
language and decade. The chatbot uses these slots to build a richer
local discovery query.

Nothing here invents movies or calls the LLM. The recommendation
engine still owns every title.
"""

from __future__ import annotations

import re

OCCASION_PATTERNS = {
    "date": re.compile(
        r"\b(?:date|gf|bf|girlfriend|boyfriend|wife|husband|patni|pati|"
        r"romantic\s+night|anniversary)\b",
        re.I,
    ),
    "family": re.compile(
        r"\b(?:family|parents|mummy|papa|mom|dad|bachch[eo]n?|kids?|"
        r"ghar\s+wale|gharwal[eo]n?)\b",
        re.I,
    ),
    "friends": re.compile(
        r"\b(?:friends?|dost|yaar|buddies|group\s+me|sab\s+ke\s+saath)\b",
        re.I,
    ),
    "alone": re.compile(
        r"\b(?:alone|akela|akeli|by\s+myself|me\s+time)\b",
        re.I,
    ),
}

TIME_PATTERNS = {
    "short": re.compile(
        r"\b(?:short|quick|1\s*(?:ghanta|hour)|2\s*(?:ghante|hours?)|"
        r"time\s+kam|jaldi)\b",
        re.I,
    ),
    "long": re.compile(
        r"\b(?:long|epic|3\s*(?:ghante|hours?)|poora\s+din|weekend)\b",
        re.I,
    ),
}

ENERGY_PATTERNS = {
    "light": re.compile(
        r"\b(?:light|halka|halki|chill|easy|mindless|timepass|relax)\b",
        re.I,
    ),
    "intense": re.compile(
        r"\b(?:intense|dark|serious|mind[-\s]?bending|zabardast|"
        r"dhamakedaar|heavy)\b",
        re.I,
    ),
}

LANGUAGE_CODES = {
    "hindi": "hi",
    "bollywood": "hi",
    "korean": "ko",
    "k-drama": "ko",
    "tamil": "ta",
    "telugu": "te",
    "malayalam": "ml",
    "kannada": "kn",
    "japanese": "ja",
    "anime": "ja",
    "french": "fr",
    "spanish": "es",
    "english": "en",
    "hollywood": "en",
}

LANGUAGE_NAMES = {
    "hi": "Hindi",
    "ko": "Korean",
    "ta": "Tamil",
    "te": "Telugu",
    "ml": "Malayalam",
    "kn": "Kannada",
    "ja": "Japanese",
    "fr": "French",
    "es": "Spanish",
    "en": "English",
}

GENRES = (
    "horror",
    "comedy",
    "romance",
    "romantic",
    "action",
    "thriller",
    "drama",
    "animation",
    "documentary",
    "sci-fi",
    "fantasy",
    "musical",
)

_NEGATION_WORDS = re.compile(
    r"\b(?:no|not|without|avoid|except|mat|nahi|nahin|na|"
    r"don'?t|doesn'?t|didn'?t|isn'?t|"
    r"hatao|hata|hata\s+do|chhod|chhodo|chhod\s+do|skip)\b",
    re.I,
)

DECADE_RE = re.compile(
    r"\b(?:(19[5-9]0|20[0-2]0)(?:'?s)?|'?(50|60|70|80|90|00|10|20)s)\b",
    re.I,
)


def _first_match(text: str, patterns: dict) -> str | None:
    for label, pattern in patterns.items():
        if pattern.search(text):
            return label
    return None


def _extract_decade(text: str) -> str | None:
    match = DECADE_RE.search(text)
    if not match:
        return None
    if match.group(1):
        return match.group(1)
    two_digit = int(match.group(2))
    if two_digit >= 30:
        return str(1900 + two_digit)
    return str(2000 + two_digit)


def _extract_excluded_genres(text: str) -> list[str]:
    """Find genres the user explicitly rejected ("horror nahi chahiye")."""
    low = str(text or "").lower()
    excluded = []
    for genre in GENRES:
        for match in re.finditer(rf"\b{re.escape(genre)}\b", low):
            start = max(0, match.start() - 40)
            end = min(len(low), match.end() + 40)
            window = low[start:end]
            if _NEGATION_WORDS.search(window):
                excluded.append("romance" if genre == "romantic" else genre)
                break
    return list(dict.fromkeys(excluded))


def extract_slots(text: str) -> dict:
    """Return the non-movie context mentioned in a chat message.

    Keys are always present so callers can safely do ``slots.get(...)``::

        {
            "occasion": "family" | "date" | "friends" | "alone" | None,
            "time": "short" | "long" | None,
            "energy": "light" | "intense" | None,
            "language": "hi" | "ko" | ... | None,
            "decade": "1990" | "2020" | ... | None,
            "exclude_genres": ["horror", ...],
        }
    """
    value = str(text or "")
    slots = {
        "occasion": _first_match(value, OCCASION_PATTERNS),
        "time": _first_match(value, TIME_PATTERNS),
        "energy": _first_match(value, ENERGY_PATTERNS),
        "language": None,
        "decade": _extract_decade(value),
        "exclude_genres": _extract_excluded_genres(value),
    }

    low = value.lower()
    for word, code in LANGUAGE_CODES.items():
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", low):
            slots["language"] = code
            break
    return slots


def _word_overlap(term: str, base: str) -> int:
    base_words = set(re.findall(r"[a-z0-9]+", base.lower()))
    term_words = set(re.findall(r"[a-z0-9]+", term.lower()))
    return len(term_words & base_words)


def build_discovery_query(mood_query: str, slots: dict | None = None) -> str:
    """Blend the mood query with occasion/energy hints for discovery."""
    slots = slots or {}
    base = str(mood_query or "").strip()
    terms = [base]

    occasion_terms = {
        "date": "romantic light-hearted character driven",
        "family": "family friendly animation comedy",
        "friends": "comedy action thriller",
        "alone": "emotional character driven",
    }
    energy_terms = {
        "light": "light-hearted feel-good",
        "intense": "intense dark gripping",
    }
    time_terms = {
        "short": "fast paced",
        "long": "epic slow burn",
    }

    for key, mapping in (
        ("occasion", occasion_terms),
        ("energy", energy_terms),
        ("time", time_terms),
    ):
        value = slots.get(key)
        if value in mapping:
            term = mapping[value]
            # If the mood query already covers this hint (e.g. "light" →
            # "light-hearted"), don't append a redundant duplicate.
            if base and _word_overlap(term, base) >= 2:
                continue
            terms.append(term)

    return " ".join(term for term in terms if term)[:300]
