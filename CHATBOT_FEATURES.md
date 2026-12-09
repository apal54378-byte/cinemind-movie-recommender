# CineMind Chatbot — Features & Implementation Guide

> **Status date:** 2026-12-09  
> **Scope:** `backend/chatbot.py`, `backend/mood_detector.py`, `backend/recommendation_engine.py`, `backend/app.py`, `frontend/js/app.js`, `frontend/js/api.js`, `frontend/index.html`  
> **Design rule (never break this):** the LLM **sirf reply likhta hai**. Har movie local FAISS/metadata engine se aati hai. Chatbot kabhi movie invent nahi karega.

---

## 0. TL;DR — sabse pehle kya banao

Agar time kam hai, is order me karo:

1. **Phase 0 (foundation) — DONE ✅:** response contract + `last_recommendations` context + input caps/rate limit + intent logging.
2. **Phase 1 (differentiator):** Occasion/company slots + clarifying question + "Why this?" ko properly surface karna.
3. **Phase 2 (retention):** chat se like/dislike + watchlist add + cold-start onboarding.
4. **Phase 3 (wow):** hidden gems/regional/decade, group compare, voice, spoiler-safe mode.

Ye doc har feature ke liye batata hai: **abhi kya hai**, **kya badalna hai**, **kaunsa file/function**, **code sketch**, **acceptance criteria**, aur **test**.

---

## 1. Current system (as-is)

### 1.1 Request flow

```
User message
   │
   ▼
POST /chat  (backend/app.py → chat())
   │  • optional user + DB context set via user_context.set_user_context()
   │  • personalized=true requires login
   ▼
chatbot.chat(user_message, history, exclude_titles, personalized)
   │
   ├─ 1. watchlist intent?      → _watchlist_chat()
   ├─ 2. explain intent?        → _explain_chat()
   ├─ 3. taste intent?          → _taste_profile_chat()
   ├─ 4. preference intent?     → _preference_recommend_chat()
   ├─ 5. refinement intent?     → _refinement_chat()
   ├─ 6. title match?           → engine.get_recommended_movie_details()
   │                              (or engine.recommend_personalized())
   ├─ 7. mood / seed-free?      → engine.discover_movies()
   └─ 8. fallback               → _ai_general_reply()
   │
   ▼
LLM (Groq) sirf reply phrase karta hai
   │
   ▼
{ reply, source_movie, recommendations }
   │
   ▼
app.py logs activity → _clean() → JSON response
```

### 1.2 Jo cheezein already kaam kar rahi hain

| Capability | Kahan | Notes |
|---|---|---|
| Movie title + count extraction | `chatbot._extract_title`, `_extract_count` | "5 movies like Interstellar" |
| Mood detection (Hinglish + Hindi) | `backend/mood_detector.py` | fun, relaxed, scary, emotional, mind-bending, motivational, action, romantic, suspenseful |
| Seed-free discovery | `chatbot._seed_free_chat` → `engine.discover_movies` | Mood → local FAISS search |
| Multi-turn refinement | `chatbot._refinement_chat`, `parse_whatif_phrase` | "more action", "another one" |
| "Why this movie?" | `chatbot._explain_chat`, `engine.build_discovery_reasons` | Frontend cards me **sirf pehla** reason dikhta hai |
| Personalization | `recommend_personalized`, `rerank_personalized_candidates` | Like/dislike + genres/themes |
| Taste profile | `preferences.build_taste_profile` | "Mera taste kya hai?" |
| Watchlist intents | `chatbot._watchlist_chat` | list / count / summary / filter / recommend / check |
| Language | `_detect_language` | english / hinglish / hindi |
| Grounded replies | `_ai_summarize` | LLM ko sirf real results diye jaate hain |
| Authenticated context | `user_context.UserContext` | PostgreSQL-backed preferences + watchlist |

### 1.3 Abhi ke gaps

- Occasion/company/time/energy samajh me nahi aate ("family ke saath", "GF ke saath", "2 ghante hai").
- Jab intent clear na ho to bot guess karta hai; ek clarifying question nahi poochhta.
- "Isko like karo" / "watchlist me daalo" jaisa **action** nahi hota.
- Chat ke cards se direct like/dislike/watchlist nahi hota.
- Naye user ke paas data nahi hota, bot ke paas onboarding flow nahi.
- Regional/decade/hidden-gem intent explicit nahi hai.
- Voice, group compare, spoiler-safe mode missing.
- `/chat` public + unbounded input → Groq cost abuse ka risk.
- Intent analytics nahi hai (kaunse sawaal aate hain, kya fail hota hai).

---

## 2. Design guardrails (inhe mat todna)

1. **Movies sirf engine se.** LLM ko candidate list ke bahar ka title likhne ka permission nahi.
2. **LLM optional hai.** Groq down ho to har feature ka deterministic fallback chalna chahiye.
3. **Chat = discovery, search box = exact title.** Chat ko general-knowledge bot mat banao.
4. **Reply chhota.** 1–3 lines + movie cards. Long essay nahi.
5. **Action user ke naam par.** Like/watchlist sirf explicit intent par, silently nahi.
6. **PII/secret log nahi.** API key, DB URL, email, password kabhi log/response me nahi.
7. **Guest state shared hai.** Guest features ko account data jaisa mat treat karo (known issue).

---

## 3. Feature catalog

Priority: **P0** = abhi, **P1** = next, **P2** = later.  
Effort: **S** = 1–2 din, **M** = 3–5 din, **L** = 1–2 hafte.

| # | Feature | User value | Effort | Status |
|---|---|---|---|---|
| F1 | Occasion / company / time concierge | "Family ke saath kya dekhu?" | M | Partial (mood only) |
| F2 | Clarifying question | Guess kam, quality zyada | S | New |
| F3 | "Why this movie?" upgrade | Trust + demo impact | S | Partial |
| F4 | Multi-turn refinement upgrade | "Horror nahi chahiye", "90s wali" | M | Partial |
| F5 | Chat se like/dislike | Frictionless feedback | S | New |
| F6 | Chat se watchlist add/remove | Saved data actionable | S | New |
| F7 | Cold-start onboarding | Day-1 personalization | M | New |
| F8 | Taste coach upgrade | Retention + insight | S | Partial |
| F9 | Watchlist planning / marathon | "Weekend plan banao" | M | Partial |
| F10 | Hidden gems / regional / decade | Catalog ka poora use | M | New |
| F11 | Group / compare in chat | Real-life decision | M | New |
| F12 | Spoiler-safe mode | Movie domain me important | S | New |
| F13 | Voice input/output | Accessibility + wow | M | New |
| F14 | Guardrails / polite refusal | Hallucination se bachao | S | Partial |
| F15 | Input caps + rate limit | Cost/DoS protection | S | Done (Phase 0) |
| F16 | Intent logging / analytics | Product decisions | S | Done (Phase 0) |

---

## 4. Shared foundation (Phase 0 — ✅ implemented 2026-12-09)

Ye 6 cheezein baaki sab features ka base hain. Inke bina har feature alag-alag hack lagega.

> **Status:** section 4.1–4.6 code me ship ho chuka hai. Jo baaki hai wo sirf **feature wiring** hai — e.g. slots ko discovery query me jodna (F1), `actions` ko like/watchlist intents se bharna (F5/F6). Neeche code sketches reference ke liye hain, exact shipped version ke liye files dekho.

### 4.1 Extended chat response contract

**File:** `backend/chatbot.py` (return dicts), `backend/app.py` (`/chat` response)

Abhi response sirf 3 keys ka hai. Naya contract:

```python
{
    "reply": "Aaj ke liye ye 3 light-hearted picks...",
    "source_movie": {...} | None,
    "recommendations": [ {...}, ... ],

    # new, optional (backward compatible)
    "intent": "mood_recommend",          # mood_recommend | title_recommend | refine |
                                          # taste | watchlist | explain | onboarding |
                                          # feedback | compare | clarify | general
    "suggestions": ["Family ke saath", "Light comedy", "Kuch intense"],  # chips
    "actions": [                          # frontend/app executes after confirmation
        {"type": "like", "movie_id": "123"},
        {"type": "watchlist_add", "movie_id": "123"}
    ],
    "context": {                          # agle turn ke liye
        "last_recommendations": [{"movie_id": "123", "title": "Arrival"}],
        "mood": "relaxed",
        "slots": {"occasion": "family", "energy": "light"}
    }
}
```

Rules:
- `intent`, `suggestions`, `actions`, `context` **optional** hain — purana frontend bina change ke chalega.
- `actions` sirf tab bhejo jab user ne clearly bola ho ("isko like karo"). Confirmation UI frontend dikhaye.
- `_clean()` already nested dict/list handle karta hai, isliye app.py me extra kaam nahi.

**Acceptance**
- Existing tests pass.
- Response me naye keys tab hi aayein jab relevant ho.
- `recommendations` ka shape na badle.

---

### 4.2 Session context: `last_recommendations`

**Problem:** "isko like karo", "iski watchlist me daalo", "why this?" me "isko" resolve nahi hota. Abhi history sirf raw user messages hai.

**Files:** `backend/app.py` (`ChatRequest`), `backend/chatbot.py` (`chat()`), `frontend/js/api.js`, `frontend/js/app.js`

**Backend model**

```python
class ChatRequest(BaseModel):
    message: str
    history: list[str] = []
    exclude_titles: list[str] = []
    personalized: bool = False
    last_recommendations: list[dict] = []   # [{movie_id, title}]
```

**chatbot signature**

```python
def chat(user_message, history=None, exclude_titles=None,
         personalized=False, last_recommendations=None):
    last_recommendations = [
        item for item in (last_recommendations or []) if isinstance(item, dict)
    ][:10]
```

**Frontend**

```js
// app.js
this.chatLastRecommendations = [];

// sendChat()
const data = await API.chat(
  msg, this.chatHistory, this.chatExcludeTitles,
  personalized, this.chatLastRecommendations
);
if (data.recommendations?.length) {
  this.chatLastRecommendations = data.recommendations
    .slice(0, 10)
    .map(m => ({ movie_id: m.movie_id, title: m.Title }));
}
```

**Acceptance**
- "isko like karo" last shown movie par apply ho.
- Last recommendations na ho to bot poochhe: "Kaunsi movie? Title bataiye."

---

### 4.3 Slot extraction module

**New file:** `backend/chat_slots.py`

Ye module mood ke saath **occasion, company, time, energy, language, decade** nikaalega. Isse chatbot.py clean rahega.

```python
"""Lightweight slot extraction for the CineMind chatbot (no ML)."""
import re

OCCASION_PATTERNS = {
    "date": re.compile(
        r"\b(?:date|gf|bf|girlfriend|boyfriend|wife|husband|patni|pati|"
        r"romantic\s+night|anniversary)\b", re.I
    ),
    "family": re.compile(
        r"\b(?:family|parents|mummy|papa|mom|dad|bachch[eo]n?|kids?|"
        r"ghar\s+wale|gharwal[eo]n?)\b", re.I
    ),
    "friends": re.compile(
        r"\b(?:friends?|dost|yaar|buddies|group\s+me|sab\s+ke\s+saath)\b", re.I
    ),
    "alone": re.compile(
        r"\b(?:alone|akela|akeli|by\s+myself|me\s+time)\b", re.I
    ),
}

TIME_PATTERNS = {
    "short": re.compile(
        r"\b(?:short|quick|1\s*(?:ghanta|hour)|2\s*(?:ghante|hours?)|"
        r"time\s+kam|jaldi)\b", re.I
    ),
    "long": re.compile(
        r"\b(?:long|epic|3\s*(?:ghante|hours?)|poora\s+din|weekend)\b", re.I
    ),
}

ENERGY_PATTERNS = {
    "light": re.compile(
        r"\b(?:light|halka|halki|chill|easy|mindless|timepass|relax)\b", re.I
    ),
    "intense": re.compile(
        r"\b(?:intense|dark|serious|mind[-\s]?bending|zabardast|"
        r"dhamakedaar|heavy)\b", re.I
    ),
}

LANGUAGE_CODES = {
    "hindi": "hi", "bollywood": "hi",
    "korean": "ko", "k-drama": "ko",
    "tamil": "ta", "telugu": "te",
    "japanese": "ja", "anime": "ja",
    "french": "fr", "spanish": "es",
    "english": "en", "hollywood": "en",
}

DECADE_RE = re.compile(r"\b(19[5-9]0|20[0-2]0)\s*'?s\b", re.I)


def _first_match(text, patterns):
    for label, pattern in patterns.items():
        if pattern.search(text):
            return label
    return None


def extract_slots(text: str) -> dict:
    value = str(text or "")
    slots = {
        "occasion": _first_match(value, OCCASION_PATTERNS),
        "time": _first_match(value, TIME_PATTERNS),
        "energy": _first_match(value, ENERGY_PATTERNS),
        "language": None,
        "decade": None,
    }
    low = value.lower()
    for word, code in LANGUAGE_CODES.items():
        if re.search(rf"\b{re.escape(word)}\b", low):
            slots["language"] = code
            break
    decade = DECADE_RE.search(value)
    if decade:
        slots["decade"] = decade.group(1)
    return slots


def build_discovery_query(mood_query: str, slots: dict) -> str:
    """Mood query + occasion hints ko ek discovery query me milao."""
    terms = [str(mood_query or "").strip()]

    occasion_terms = {
        "date": "romantic light-hearted",
        "family": "family friendly animation comedy",
        "friends": "comedy action thriller",
        "alone": "emotional character driven",
    }
    energy_terms = {
        "light": "light-hearted feel-good",
        "intense": "intense dark gripping",
    }

    occasion = slots.get("occasion")
    if occasion in occasion_terms:
        terms.append(occasion_terms[occasion])
    energy = slots.get("energy")
    if energy in energy_terms:
        terms.append(energy_terms[energy])

    return " ".join(t for t in terms if t)[:300]
```

**Note:** Dataset me `Runtime` column **nahi** hai. Isliye "2 ghante hai" ko exact runtime filter nahi bana sakte — use pace hint (`light`/`intense`) ki tarah treat karo. Agar future me runtime chahiye to metadata me column add karna padega.

**Acceptance**
- `extract_slots("family ke saath light comedy")` → `occasion=family, energy=light`.
- `extract_slots("korean thriller")` → `language=ko`.
- `extract_slots("90s wali movie")` → `decade=1990`.

---

### 4.4 Action execution (like / watchlist)

**Problem:** chatbot ke paas DB session nahi hai. Isliye chatbot **action return kare**, execute `app.py` kare.

**New helper in `backend/app.py`**

```python
def _execute_chat_actions(actions, current_user, db):
    """Run explicit user-requested actions after the chatbot reply."""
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
            if current_user is not None:
                if kind in {"like", "dislike"}:
                    user_data.add_feedback(db, current_user.id, movie_id, kind)
                elif kind == "watchlist_add":
                    user_data.add_to_watchlist(db, current_user.id, movie_id)
                else:
                    user_data.remove_from_watchlist(db, current_user.id, movie_id)
            else:
                if kind in {"like", "dislike"}:
                    preferences.add_feedback(movie_id, kind)
                elif kind == "watchlist_add":
                    watchlist_mod.add_to_watchlist(movie_id)
                else:
                    watchlist_mod.remove_from_watchlist(movie_id)
            results.append({**action, "ok": True})
        except Exception as exc:
            print(f"[CineMind] Chat action failed: {exc}")
            results.append({**action, "ok": False})
    return results
```

`/chat` me `result = chatbot_module.chat(...)` ke baad:

```python
action_results = _execute_chat_actions(
    result.get("actions"), current_user, db
)
payload = _clean(result)
if action_results:
    payload["action_results"] = _clean(action_results)
return payload
```

**Acceptance**
- Guest like → `data/user_preferences.json` update.
- Logged-in like → PostgreSQL row update.
- Invalid movie id → reply friendly error, 500 nahi.

---

### 4.5 Input caps + rate limit

**Files:** `backend/app.py`, `backend/rate_limit.py`

Abhi `/chat` par koi length cap/rate limit nahi hai. Minimum:

```python
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    history: list[str] = Field(default_factory=list, max_length=10)
    exclude_titles: list[str] = Field(default_factory=list, max_length=20)
    personalized: bool = False
    last_recommendations: list[dict] = Field(default_factory=list, max_length=10)
```

Aur endpoint par per-IP + per-user limit (Phase 0 me shipped):

```python
CHAT_RATE_LIMIT = 30          # requests, env: RATE_LIMIT_CHAT_LIMIT
CHAT_RATE_WINDOW_SECONDS = 60 # env: RATE_LIMIT_CHAT_WINDOW_SECONDS

@app.post("/chat")
def chat(...):
    key = _chat_rate_key(request, current_user)   # "user:<id>" ya client IP
    wait = _enforce_chat_rate_limit(key)
    if wait:
        raise HTTPException(
            status_code=429,
            detail="Too many chat requests. Please try again shortly.",
            headers={"Retry-After": str(wait)},
        )
```

> Sanity check (2026-12-09): `CHAT_RATE_LIMIT = 30` per minute, `RATE_LIMIT_CHAT_LIMIT` / `RATE_LIMIT_CHAT_WINDOW_SECONDS` se override hota hai.

> `rate_limit.client_key()` abhi `X-Forwarded-For` par bharosa karta hai. Review me ye issue tha — proxy config fix karo ya trusted proxy list use karo.

**Acceptance**
- 501-char message → 422.
- 31st request/minute → 429.
- Guest aur logged-in dono cover.

---

### 4.6 Intent logging (product analytics)

**Files:** `backend/chatbot.py`, `backend/app.py`, `backend/insights.py` / `user_data.py`

Har chat turn par lightweight event:

```python
# app.py, after chatbot returns
log_fields = {
    "intent": result.get("intent", "unknown"),
    "message_len": len(message),
    "recommendation_count": len(result.get("recommendations", [])),
    "has_source": bool(result.get("source_movie")),
    "language": result.get("context", {}).get("language", "unknown"),
}
if current_user is not None:
    user_data.log_event(db, current_user.id, "chat_turn", **log_fields)
else:
    insights_mod.log_event("chat_turn", **log_fields)
```

Isse aap measure kar sakte ho:
- kaunse intents zyada aate hain,
- kitne turns me zero recommendations (failure),
- mood vs title vs action ratio.

**Acceptance**
- `/insights` me chat counts dikhein (ya kam se kam DB/JSON me events hon).
- Logging fail ho to chat fail na ho (best-effort).

---

## 5. Feature-by-feature implementation

Har feature ka template: **Kyun → Abhi → Kya badlo → Code → Acceptance → Test**.

---

### F1. Mood + Occasion / Company / Time Concierge  `P0`

**Kyun:** Search box "mood" nahi samajhta. Chat ka sabse bada differentiator yahi hai.

**Abhi:** `mood_detector.detect()` mood nikaalta hai; `_seed_free_chat()` sirf `mood["query"]` se `discover_movies()` call karta hai. Occasion/company nahi.

**Kya badlo:**
1. `backend/chat_slots.py` banao (section 4.3).
2. `chatbot._seed_free_chat()` me slots add karo.
3. `chatbot.chat()` me `slots = chat_slots.extract_slots(user_message)`.
4. Engine me optional hard filters add karo (language/decade).
5. Reply me occasion mention karo: "Family ke saath ke liye ye picks..."

**Engine change — `backend/recommendation_engine.py`**

```python
def filter_candidates(rows, language=None, decade=None):
    """Hard-filter already-retrieved rows. Never invents movies."""
    out = []
    for row in rows or []:
        if language:
            code = str(row.get("Original_Language") or "").lower()
            if code != str(language).lower():
                continue
        if decade:
            try:
                year = int(str(row.get("Release_Date") or "")[:4])
                start = int(decade)
            except (TypeError, ValueError):
                continue
            if not (start <= year <= start + 9):
                continue
        out.append(row)
    return out
```

**Chatbot change**

```python
def _seed_free_chat(mood, requested_n, language, query=None,
                    exclude_titles=None, preference=None, slots=None):
    slots = slots or {}
    base_query = chat_slots.build_discovery_query(
        query or mood["query"], slots
    )
    limit = min(30, (requested_n + len(exclude_titles or [])) * 3)
    try:
        recommendations = engine.discover_movies(base_query, limit)
    except Exception as exc:
        print(f"[CineMind] Discovery failed: {exc}")
        recommendations = []

    recommendations = engine.filter_candidates(
        recommendations,
        language=slots.get("language"),
        decade=slots.get("decade"),
    )
    recommendations = _filter_recommendations(recommendations, exclude_titles)
    recommendations = _personalize_results(recommendations, preference)[:requested_n]

    reply = _local_recommendation_reply(
        mood["label"], recommendations, language, slots=slots
    )
    return {
        "reply": reply,
        "source_movie": None,
        "recommendations": recommendations,
        "intent": "mood_recommend",
        "context": {"mood": mood.get("mood"), "slots": slots},
    }
```

> `_local_recommendation_reply()` ka signature `(label, recommendations, language, seed=None)` hai — isme `slots=None` parameter add karo aur reply me occasion mention karo (e.g. "Family ke saath ke liye…").

**`chat()` dispatch me**

```python
slots = chat_slots.extract_slots(user_message)
...
mood = _seed_free_query(user_message)
if mood:
    return _seed_free_chat(
        mood, requested_n, language,
        exclude_titles=exclude_titles,
        preference=preference,
        slots=slots,
    )
```

**Occasion mapping (recommended)**

| Occasion | Query hints | Avoid |
|---|---|---|
| date | romantic, light-hearted, character driven | horror, gore |
| family | family friendly, animation, comedy | horror, adult |
| friends | comedy, action, thriller, party | slow drama |
| alone | emotional, mind-bending, slow burn | — |

**Acceptance**
- "Family ke saath kya dekhu?" → family-friendly cards + reply me "family" ka zikr.
- "Korean thriller" → `Original_Language == ko` wale results (ya honest "is language me limited results").
- "90s comedy" → decade filter ya honest fallback.
- Slots na mile to purana behaviour exactly same.

**Tests (`tests/test_chat_slots.py` + existing chat tests)**
- `extract_slots` unit tests (family/date/korean/90s).
- `chat("family ke saath light comedy")` → intent `mood_recommend`, 0 < len(recs) <= n.
- Language filter test with monkeypatched rows.

---

### F2. Clarifying Question  `P0`

**Kyun:** Vague input ("kuch batao", "movie suggest karo") par guess karne se quality gir jaati hai. Ek sawaal poochhna better hai.

**Abhi:** `_ai_general_reply()` vague input par greeting/fallback deta hai, lekin structured clarifying question nahi.

**Kya badlo:** `_needs_clarification()` helper add karo; dispatch me general reply se pehle check karo.

```python
_CLARIFY_TRIGGERS = re.compile(
    r"^\s*(?:hi|hello|hey|namaste|"
    r"(?:kuch|koi|something|anything)(?:\s+(?:batao|bataiye|suggest|recommend|de|do|dikhao))?|"
    r"(?:movie|movies|film|films)(?:\s+(?:suggest|recommend|batao|chahiye))?|"
    r"(?:suggest|recommend)(?:\s+(?:me|karo|kardo))?\s*)[!?.,\s]*$",
    re.I,
)

def _needs_clarification(user_message, history, preference):
    text = str(user_message or "").strip()
    if not text:
        return True
    if _CLARIFY_TRIGGERS.search(text):
        return True
    # "kuch batao" / "suggest karo" but no mood/title
    if (_is_generic_candidate(text) and not _seed_free_query(text)
            and not history and not preference):
        return True
    return False


def _clarify_reply(language):
    replies = {
        "english": ("Sure — what's the vibe? Pick one: family, date night, "
                    "friends, or solo; and light vs intense."),
        "hinglish": ("Bilkul — mood kya hai? Family, date night, friends, ya "
                     "akela? Aur light ya intense?"),
        "hindi": ("ज़रूर — मूड क्या है? फ़ैमिली, डेट नाइट, दोस्त, या अकेले? "
                  "और हल्का या इंटेंस?"),
    }
    return {
        "reply": replies.get(language, replies["english"]),
        "source_movie": None,
        "recommendations": [],
        "intent": "clarify",
        "suggestions": [
            "Family ke saath", "Date night", "Friends ke saath",
            "Akela hoon", "Light comedy", "Intense thriller",
        ],
    }
```

Dispatch (after mood/title checks fail, before `_ai_general_reply`):

```python
if _needs_clarification(user_message, history, preference):
    return _clarify_reply(language)
```

**Acceptance**
- "hi" / "kuch batao" → 3–4 chips + ek sawaal, movies nahi.
- "Suggest something funny" → direct recommendations (clarify nahi).
- Clarifying turn ke baad user chip click kare → normal flow.

**Tests**
- Parametrized vague inputs → `intent == "clarify"`.
- Specific inputs → no clarify.

---

### F3. "Why this movie?" Upgrade  `P0`

**Kyun:** Trust + demo me sabse zyada impress karta hai. Engine reasons already banata hai.

**Abhi:** `_explain_chat()` kaam karta hai. Frontend `_addChatMovies()` sirf `Reasons.reasons[0]` dikhata hai. "Why this?" quick chip maujood hai.

**Kya badlo:**
1. Har card par chhota **"Why?"** button.
2. Click → `_explain_chat` jaisa reply ya inline expand with 2–3 reasons.
3. Personalized reasons add karo: "Aapne Interstellar like kiya tha", "Aapke top genre Sci-Fi se match".

**Backend — personalized reason**

```python
# chatbot._explain_chat() ke andar, reasons banane ke baad
if preference:
    matched_genres = sorted(_genre_set(row) & preference["genres"])
    if matched_genres:
        reasons["reasons"].insert(
            0,
            f"Matches genres you've liked before: {', '.join(matched_genres[:3])}."
        )

    raw = preference.get("raw", {})
    liked_entries = raw.get("liked_movies", []) if isinstance(raw, dict) else []
    liked_titles = []
    for entry in liked_entries[:5]:
        if not isinstance(entry, dict):
            continue
        liked_row = engine.get_movie_details(entry.get("movie_id"))
        if liked_row and liked_row.get("Title"):
            liked_titles.append(str(liked_row["Title"]))
    if liked_titles:
        reasons["reasons"].append(
            f"Similar to movies you liked: {', '.join(liked_titles[:2])}."
        )
```

**Frontend — `frontend/js/app.js`**

```js
// _addChatMovies() ke card me
if (m.Reasons?.reasons?.length) {
  const why = document.createElement('button');
  why.type = 'button';
  why.className = 'cm-why-btn';
  why.textContent = 'Why this?';
  why.addEventListener('click', (event) => {
    event.stopPropagation();          // card open na ho
    const lines = m.Reasons.reasons.slice(0, 3);
    this._addChatMessage('bot', `Why ${m.Title}: ${lines.join(' ')}`, 'insight explain');
  });
  card.appendChild(why);
}
```

**CSS:** `.cm-why-btn` — chhota pill, card ke andar, `pointer-events: auto`.

**Acceptance**
- Har card par "Why this?" dikhe.
- Click par 2–3 spoiler-free reasons.
- Reasons na hon to deterministic fallback (`build_discovery_reasons`).

**Tests**
- `test_chat_intelligence.py` me explanation test extend karo.
- Frontend contract test: `cm-why-btn` / reasons string present.

---

### F4. Multi-turn Refinement Upgrade  `P0/P1`

**Kyun:** User ek query me perfect nahi likh paata. Chat ka real power iteration hai.

**Abhi:** `parse_whatif_phrase` + `_refinement_chat` "more action", "less serious", "another" handle karta hai. History last 5 messages. Negative constraints (except what-if dimensions), decade/language refinement, "ye skip karo" missing.

**Kya badlo:**
1. **Negative constraints** extract karo: "horror nahi chahiye", "no romance", "comedy mat do".
2. **Decade/language** refinement: "90s wali", "Korean me karo".
3. **Pagination**: "aur dikhao" → `exclude_titles` badhao (already frontend karta hai).
4. **Replace vs add**: "horror hatao" current list se hatao, naya search na karo.

**New helper**

```python
_NEGATIVE_RE = re.compile(
    r"\b(?:no|not|without|avoid|except|mat|nahi|nahin|chhod|chhod\s+do|"
    r"hatao|hata\s+do)\s+([a-z\s]{2,30})",
    re.I,
)

def _negative_terms(text):
    terms = []
    for match in _NEGATIVE_RE.finditer(str(text or "")):
        chunk = match.group(1).lower()
        for genre in ("horror", "comedy", "romance", "action", "thriller",
                      "drama", "animation", "documentary"):
            if genre in chunk:
                terms.append(genre)
    return list(dict.fromkeys(terms))
```

`_seed_free_chat()` me retrieval ke baad:

```python
negative = set(slots.get("exclude_genres") or [])
if negative:
    recommendations = [
        row for row in recommendations
        if not (set(g.lower() for g in engine.genre_list(row.get("Genre")))
                & negative)
    ]
```

`extract_slots()` me `exclude_genres` add karo.

**Acceptance**
- "Horror nahi chahiye" → horror cards nahi.
- "Aur dikhao" → pehle wale titles repeat nahi.
- "90s wali" → decade filter.
- "Korean me" → language filter.

**Tests**
- Negative genre unit tests.
- Multi-turn: turn 1 mood, turn 2 "horror nahi" → no horror.
- Exclusions respected across 3 turns.

---

### F5. Chat se Like / Dislike  `P1`

**Kyun:** Button dhoondhna friction hai. "Ye wali pasand nahi aayi" natural feedback hai aur preference data badhata hai.

**Abhi:** No action support. Like/dislike sirf movie modal se.

**Kya badlo:**
1. Intent regex: `like`, `dislike`, `pasand`, `bakwas`, `acchi lagi`, `nahi lagi`.
2. Target resolve: explicit title → `_best_title_match`; warna `last_recommendations[0]`.
3. Reply me **confirm** karo, phir action return karo.
4. `app.py` `_execute_chat_actions()` (section 4.4) se execute.

```python
_LIKE_RE = re.compile(
    r"\b(?:i\s+liked?|i\s+love|loved|"
    r"pasand\s+(?:aayi|aaya|hai|thi)|acchi\s+(?:thi|lagi)|achi\s+(?:thi|lagi)|"
    r"mazaa\s+aaya|like\s+(?:kar|karo|kardo|mark))\b",
    re.I,
)
_DISLIKE_RE = re.compile(
    r"\b(?:dislike|hate|nahi\s+pasand|nahin\s+pasand|bakwas|bekar|"
    r"faltu|nahi\s+acchi|nahin\s+achi)\b", re.I
)

def _feedback_intent(text):
    value = str(text or "")
    # "movies like Interstellar" ek recommendation hai, feedback nahi.
    if re.search(r"\b(?:movies?|films?|something)\s+like\b", value, re.I):
        return None
    if _DISLIKE_RE.search(value):
        return "dislike"
    if _LIKE_RE.search(value):
        return "like"
    return None

def _feedback_chat(action, user_message, last_recommendations, language):
    target = None
    candidate = _extract_title(user_message)
    if candidate and not _is_generic_candidate(candidate):
        target = _best_title_match(candidate)
    if not target and last_recommendations:
        target = last_recommendations[0].get("title")

    if not target:
        replies = {
            "english": "Which movie should I mark? Tell me the title.",
            "hinglish": "Kaunsi movie mark karu? Title bataiye.",
            "hindi": "कौन सी फ़िल्म मार्क करूँ? टाइटल बताइए।",
        }
        return {"reply": replies.get(language, replies["english"]),
                "source_movie": None, "recommendations": []}

    idx = engine.find_movie(target)
    if idx is None:
        return {"reply": _movie_not_found_reply(target, language),
                "source_movie": None, "recommendations": []}
    movie_id = str(engine.movie_metadata.iloc[idx]["movie_id"])

    if language == "hinglish":
        reply = (f"Theek hai, {target} ko like mark kar diya." if action == "like"
                 else f"Samajh gaya, {target} ko dislike mark kar diya.")
    elif language == "hindi":
        reply = (f"ठीक है, {target} को लाइक मार्क कर दिया।" if action == "like"
                 else f"समझ गया, {target} को डिसलाइक मार्क कर दिया।")
    else:
        reply = (f"Done — marked {target} as liked." if action == "like"
                 else f"Got it — marked {target} as disliked.")

    return {
        "reply": reply,
        "source_movie": None,
        "recommendations": [],
        "intent": "feedback",
        "actions": [{"type": action, "movie_id": movie_id}],
    }
```

Dispatch order: **watchlist/explain/taste se pehle** feedback check karo, warna "like Interstellar" title intent ban jaayega.

**Acceptance**
- "Interstellar pasand aayi" → `actions=[{type: like}]`, reply confirm.
- "Ye wali bakwas thi" after cards → last recommendation dislike.
- Conflicting "like" + "recommend movies like X" → recommendation intent wins (regex ko strict rakho).

**Tests**
- Like/dislike dispatch tests.
- Guest preference file update (temp dir).
- Logged-in user_data path (mock DB).

---

### F6. Chat se Watchlist Add / Remove  `P1`

**Kyun:** "Isko watchlist me daalo" sabse natural action hai.

**Abhi:** `_watchlist_chat` list/count/summary/filter/recommend/check karta hai, **add/remove nahi**.

**Kya badlo:**
1. `_watchlist_intent()` me add/remove actions.
2. Target: explicit title ya `last_recommendations[0]`.
3. `actions` return karo; `app.py` execute kare.

```python
_WATCHLIST_ADD_RE = re.compile(
    r"\b(?:add|save|daal|dal|rakh|rakho|save\s+kar)\b.{0,40}"
    r"\b(?:watchlist|watch[-\s]?list|list)\b"
    r"|\b(?:watchlist|watch[-\s]?list)\b.{0,40}\b(?:add|save|daal|dal|rakh)\b",
    re.I,
)
_WATCHLIST_REMOVE_RE = re.compile(
    r"\b(?:remove|delete|hata|hatao|nikal|nikalo)\b.{0,40}"
    r"\b(?:watchlist|watch[-\s]?list|list)\b"
    r"|\b(?:watchlist|watch[-\s]?list)\b.{0,40}\b(?:remove|delete|hata|nikal)\b",
    re.I,
)
```

`_watchlist_intent` me:

```python
if _WATCHLIST_ADD_RE.search(value):
    return {"action": "add", "target": _watchlist_target(value)}
if _WATCHLIST_REMOVE_RE.search(value):
    return {"action": "remove", "target": _watchlist_target(value)}
```

`_watchlist_chat` me add/remove handling (resolve title → movie_id → action return). Note: `_watchlist_target()` abhi "add X to watchlist" phrase ke liye perfect nahi hai, isliye generic `_extract_title` + fallback `last_recommendations` use karo.

**Frontend:** card par bookmark button bhi add karo (same `actions` path use kar sakta hai, ya direct `API.watchlistAdd`).

**Acceptance**
- "Argo watchlist me daalo" → saved + confirm reply.
- "Ye hata do watchlist se" after cards → removed.
- Duplicate add → "already in watchlist" friendly reply.
- Guest vs logged-in dono.

**Tests**
- `_watchlist_intent` add/remove cases.
- Duplicate add / missing movie.
- Guest JSON + user_data paths.

---

### F7. Cold-Start Onboarding  `P1`

**Kyun:** Naye user ke paas likes/watchlist nahi hote. 2–3 sawaal se day-1 personalization mil sakti hai.

**Abhi:** `has_data == False` par taste/watchlist replies "like a few movies" bolte hain. Koi structured onboarding nahi.

**Kya badlo:**
1. Naya intent: `onboarding` (trigger: first chat open, ya "new here", ya empty preference + vague message).
2. 3-step flow:
   - Q1: "Last movie you loved?" → title → like action.
   - Q2: "Mood: light / intense / emotional?" → mood.
   - Q3: "Language: Hindi / English / Korean / Any?" → language slot.
3. Answers se `actions` + preferences update; phir 3 picks.
4. Frontend chips se flow chalao; skip option do.

**Backend sketch**

```python
_ONBOARDING_RE = re.compile(
    r"\b(?:new\s+here|first\s+time|naya\s+hoon|nayi\s+hoon|"
    r"start|shuru|onboard|guide\s+me)\b", re.I
)

def _onboarding_chat(language):
    replies = {
        "english": ("Welcome! 3 quick questions. 1) Name one movie you loved. "
                    "2) Light, intense, or emotional? 3) Hindi, English, Korean, or any language?"),
        "hinglish": ("Welcome! 3 chhote sawaal. 1) Ek movie batao jo aapko pasand thi. "
                     "2) Light, intense, ya emotional? 3) Hindi, English, Korean, ya koi bhi?"),
        "hindi": ("स्वागत है! 3 छोटे सवाल. 1) एक फ़िल्म बताइए जो आपको पसंद थी. "
                  "2) हल्की, इंटेंस, या भावुक? 3) हिंदी, अंग्रेज़ी, कोरियन, या कोई भी?"),
    }
    return {
        "reply": replies.get(language, replies["english"]),
        "source_movie": None,
        "recommendations": [],
        "intent": "onboarding",
        "suggestions": ["Interstellar", "Light", "Intense", "Hindi", "English"],
    }
```

**Frontend:** `_welcomeChat()` ko replace/append karo — agar `Auth.user` aur preferences empty → onboarding prompt. Chips click → normal `sendChat()`.

**Acceptance**
- Naya user pehli baar chat khole → onboarding sawaal.
- Purana user (likes/watchlist hai) → normal welcome.
- Skip → general clarify flow.

**Tests**
- Empty preference → `intent == "onboarding"`.
- With data → no onboarding.

---

### F8. Taste Coach Upgrade  `P1`

**Kyun:** Retention feature. User ko apna taste samajh aata hai aur naya explore karta hai.

**Abhi:** `_taste_profile_chat()` genres/themes/liked/disliked/watchlist summary deta hai. "Blind spots" aur "what to explore" nahi.

**Kya badlo:**
1. **Blind spots:** jo top genres nahi hain un me se 1–2 explore suggestions.
2. **Taste summary + next step:** "Aap Sci-Fi + emotional pasand karte ho; Korean thriller try karo."
3. **Actionable:** suggestions ke saath 2–3 real movies (engine se, invent nahi).
4. Frontend me taste insight card.

**Backend sketch**

```python
def _taste_coach_chat(language, preference):
    profile = prefs.build_taste_profile(...)
    if not profile.get("has_data"):
        return _taste_profile_chat(language)

    genres = [item["name"] for item in profile.get("genres", [])[:3]]
    avoided = [item["name"] for item in profile.get("avoided_genres", [])[:2]]
    blend = " + ".join(genres) or "your liked movies"

    explore_query = "hidden gem " + " ".join(genres[:2])
    try:
        picks = engine.discover_movies(explore_query, 3)
    except Exception:
        picks = []

    reply = f"Your taste leans toward {blend}."
    if avoided:
        reply += f" You tend to avoid {', '.join(avoided)}."
    reply += " Want to explore something adjacent?"
    return {
        "reply": reply,
        "source_movie": None,
        "recommendations": picks,
        "intent": "taste",
        "suggestions": ["Explore something new", "Korean thriller", "Hidden gems"],
    }
```

**Acceptance**
- "Mera taste kya hai?" → summary + 2–3 explore picks.
- Data na ho → onboarding/empty message.
- Avoided genres clearly mention hon.

**Tests**
- Existing `test_taste_profile.py` extend.
- No-data path.

---

### F9. Watchlist Planning / Marathon  `P1/P2`

**Kyun:** Saved movies ko actionable banana. "Weekend plan banao" real use case hai.

**Abhi:** Watchlist list/filter/recommend hai; planning/marathon nahi.

**Kya badlo:** Naya action `plan`:

```python
_PLAN_RE = re.compile(
    r"\b(?:plan|marathon|weekend|aaj\s+raat|tonight|3\s+movie|"
    r"movie\s+night|order|sequence)\b", re.I
)
```

`_watchlist_chat` me:

```python
if intent.get("action") == "plan":
    picks = filtered[:requested_n]
    # light → intense ordering
    def energy(row):
        genres = {g.lower() for g in engine.genre_list(row.get("Genre"))}
        if genres & {"horror", "thriller", "action"}:
            return 1
        return 0
    picks = sorted(picks, key=energy)
    names = ", ".join(_watchlist_entry_title(e) for e in picks)
    reply = f"Your {len(picks)}-movie plan: {names}. Start light, end intense."
    return {"reply": reply, "recommendations": picks, ...}
```

**Acceptance**
- "Weekend ke liye 3 movie plan banao" → ordered list.
- Watchlist empty → friendly message.
- Requested count respect ho.

**Tests**
- Plan intent + ordering.
- Empty watchlist.

---

### F10. Hidden Gems / Regional / Decade  `P2`

**Kyun:** Catalog 9,828 movies ka hai, par log same popular titles dekhte hain.

**Abhi:** Home page `gems`, `notLang=en` rows use karta hai. Chat me explicit intent nahi.

**Kya badlo:**
1. Intent regex: hidden/underrated/gem, regional language names, decade.
2. `discover_movies` query me hints + hard filters.
3. Metadata me **Original_Language** hai, **country nahi**. Isliye "South Indian" ko language-based (ta/te/ml/kn) treat karo, country claim mat karo.
4. **No runtime column** — "short" ko pace hint banao.

```python
_HIDDEN_RE = re.compile(
    r"\b(?:hidden\s+gems?|underrated|underrrated|lesser[-\s]?known|"
    r"obscure|gem)\b", re.I
)

# discovery query
query = "underrated hidden gem " + (mood_query or "")
# ranking boost: lower popularity + decent rating
```

Engine me optional `discover_movies(query, limit, hidden_gems=True)` param add karo:

```python
if hidden_gems:
    final = sem + 0.10 * (1 - _normalised_population(idx)) \
                 + 0.10 * (_rating.iloc[idx] / 10.0)
```

**Acceptance**
- "Underrated sci-fi" → lower-popularity, good-rating titles.
- "Korean movies" → `Original_Language=ko`.
- "90s movies" → decade filter.
- Honest fallback agar filter ke baad results kam hon.

**Tests**
- Language/decade filter row-level tests.
- Hidden-gem ranking unit test (monkeypatched rows).

---

### F11. Group / Compare in Chat  `P2`

**Kyun:** "Hum dono ko kya common pasand aayega?" real decision help hai.

**Abhi:** `/compare` endpoint hai (2–3 movies, pairwise similarity), chat me nahi.

**Kya badlo:**
1. Compare logic ko `app.py` se `recommendation_engine.py` me move karo (`pairwise_similarity`, `compare_movies`), taaki chat bhi use kare.
2. Chat intent: "compare X and Y", "X vs Y", "dono me common".
3. Group: 2 users ke preferences common genres → shared picks (signed-in only; guest shared state risky hai).

```python
def compare_movies(identifiers):
    rows = []
    for value in identifiers[:3]:
        idx = find_movie_index_by_id(value)
        if idx is None:
            idx = find_movie(value)
        if idx is None:
            continue
        rows.append(movie_metadata.iloc[idx].to_dict())
    if len(rows) < 2:
        return None
    if len(rows) == 2:
        sim = pairwise_similarity(rows[0], rows[1])
        rows[0]["Pair_Similarity"] = rows[1]["Pair_Similarity"] = sim
    return rows
```

Reply: common genres/themes + similarity + "kaunsi kis mood ke liye better".

**Acceptance**
- "Compare Interstellar and Arrival" → 2 cards + common genres + similarity.
- 1 movie → "2 titles chahiye".
- 3+ → max 3.

**Tests**
- Compare helper unit tests.
- Chat intent routing.

---

### F12. Spoiler-Safe Mode  `P2`

**Kyun:** Movie domain me spoilers sabse badi problem hai.

**Abhi:** Reasons spoiler-free hain, par user-controlled mode nahi.

**Kya badlo:**
1. Chat request me `spoiler_free: bool = True` (default safe).
2. Reply/reasons me plot twists, endings, "dies", "killer is" filter.
3. LLM prompt me explicit instruction.

```python
SPOILER_WORDS = re.compile(
    r"\b(?:ending|ending\s+me|twist|dies?|death|killer|reveals?|"
    r"secretly|actually\s+is|plot\s+twist)\b", re.I
)

def _spoiler_safe(text):
    sentences = re.split(r"(?<=[.!?])\s+", str(text or ""))
    return " ".join(s for s in sentences if not SPOILER_WORDS.search(s))
```

LLM system prompt me:

```
Never reveal endings, twists, deaths, or the identity of a mystery
character. Keep all explanations spoiler-free.
```

**Acceptance**
- Reasons me ending/twist nahi.
- Mode off kare to bhi explicit spoiler request par warning.

**Tests**
- Spoiler filter unit tests.
- Explain reply contains no spoiler terms.

---

### F13. Voice Input / Output  `P2`

**Kyun:** Accessibility + demo wow. Hindi/Hinglish voice se chat natural lagta hai.

**Abhi:** Kuch nahi.

**Kya badlo (frontend-only, no backend change):**
1. Web Speech API (`SpeechRecognition`) se input.
2. `speechSynthesis` se reply (optional toggle).
3. Mic button chat input ke andar.
4. Unsupported browser → button hide.

```js
_startVoiceInput() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) return;
  const recognition = new SpeechRecognition();
  recognition.lang = this.chatVoiceLang || 'hi-IN';   // toggle en-IN / hi-IN
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;
  recognition.onresult = (event) => {
    this.chatInput.value = event.results[0][0].transcript;
    this.sendChat();
  };
  recognition.onerror = () => this._addChatMessage('bot', 'Voice input samajh nahi aaya. Dobara try karein.');
  recognition.start();
}

_speak(text) {
  if (!this.chatVoiceOutput || !window.speechSynthesis) return;
  const utter = new SpeechSynthesisUtterance(text);
  utter.lang = this.chatVoiceLang || 'hi-IN';
  speechSynthesis.speak(utter);
}
```

**Acceptance**
- Chrome/Edge me mic kaam kare.
- Firefox/Safari unsupported → gracefully hide.
- Voice output opt-in (default off, autoplay issues).

**Tests**
- Frontend contract test: mic button + `SpeechRecognition` guard.
- No backend test needed.

---

### F14. Guardrails / Polite Refusal  `P0`

**Kyun:** General knowledge poochhne par LLM hallucinate karega. User ko clear boundary chahiye.

**Abhi:** `_ai_general_reply` friendly hai, lekin trivia/box-office/cast requests ko explicitly redirect nahi karta.

**Kya badlo:** Refusal intent:

```python
_TRIVIA_RE = re.compile(
    r"\b(?:box\s+office|budget|awards?|oscar|cast|actor|actress|"
    r"director|release\s+date|imdb|rating\s+kitni|kitna\s+kamaya)\b",
    re.I,
)

def _trivia_reply(language):
    replies = {
        "english": ("I'm a movie discovery assistant — I don't do trivia. "
                    "Open the movie card for cast/details, or tell me a mood "
                    "and I'll recommend something."),
        "hinglish": ("Main movie discovery assistant hoon, trivia nahi batata. "
                     "Cast/details ke liye movie card kholo, ya mood batao "
                     "main recommendation dunga."),
        "hindi": ("मैं मूवी डिस्कवरी असिस्टेंट हूँ, ट्रिविया नहीं बताता। "
                  "कास्ट/डिटेल्स के लिए मूवी कार्ड खोलें, या मूड बताएं।"),
    }
    return {"reply": replies.get(language, replies["english"]),
            "source_movie": None, "recommendations": [], "intent": "general"}
```

Dispatch: title/mood se pehle trivia check (kyunki "Interstellar cast" me title bhi hai).

**Acceptance**
- "Interstellar ka cast kaun hai?" → polite redirect, no hallucinated cast.
- "Interstellar jaisi movies" → recommendation (not refusal).

**Tests**
- Trivia vs recommendation classification.
- No LLM call on trivia path (mock).

---

## 6. Frontend work

**Files:** `frontend/js/app.js`, `frontend/js/api.js`, `frontend/index.html`, `frontend/css/style.css`, `frontend/css/responsive.css`

### 6.1 API client

```js
// api.js
async chat(message, history = [], excludeTitles = [], personalized = true,
           lastRecommendations = []) {
  return this._fetch('/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message,
      history,
      exclude_titles: excludeTitles,
      personalized,
      last_recommendations: lastRecommendations,
    }),
  });
}
```

### 6.2 Dynamic suggestion chips

Backend `suggestions` return kare to static chips ki jagah render karo:

```js
_renderChatSuggestions(items) {
  const wrap = document.getElementById('chatSuggestions');
  if (!items?.length) return;
  wrap.innerHTML = '';
  items.slice(0, 6).forEach(text => {
    const btn = document.createElement('button');
    btn.className = 'quick-reply';
    btn.type = 'button';
    btn.textContent = text;
    btn.addEventListener('click', () => {
      this.chatInput.value = text;
      this.sendChat();
    });
    wrap.appendChild(btn);
  });
}
```

`sendChat()` me:

```js
if (data.suggestions?.length) this._renderChatSuggestions(data.suggestions);
```

### 6.3 Action buttons on cards

`_addChatMovies()` me like/dislike/watchlist/why buttons. Sab `event.stopPropagation()` use karein taaki card modal na khule. Actions optimistic update dikhao, error par revert.

### 6.4 Onboarding

`_welcomeChat()`:

```js
const hasTaste = (this.preferences?.stats?.total_likes || 0)
              || (this.watchlist?.length || 0);
if (!hasTaste && window.Auth?.user) {
  this._addChatMessage('bot',
    "Welcome! 3 quick sawaal se main aapke liye perfect picks laa sakta hoon. " +
    "Ek movie batao jo aapko pasand thi?");
}
```

### 6.5 Mobile / accessibility

- Chips horizontal scroll, `overflow-x: auto`.
- Action buttons min 44×44px touch target.
- `aria-live="polite"` already status par hai — reply region par bhi rakho.
- Reduced motion respect karo (already mascot.css me hai).

---

## 7. API changes summary

| Endpoint | Change | Backward compatible |
|---|---|---|
| `POST /chat` | `last_recommendations: list[dict] = []` | Yes |
| `POST /chat` | response me optional `intent`, `suggestions`, `actions`, `context`, `action_results` | Yes |
| `POST /chat` | `message` max 500, `history` max 10, `exclude_titles` max 20 | Yes (only rejects abuse) |
| `POST /chat` | rate limit 20/min per user/IP | Yes |
| `GET /preferences` | no change | — |
| `GET /watchlist` | no change | — |
| `POST /compare` | logic engine me move (internal) | Yes |

---

## 8. Data / storage changes

Koi DB migration zaroori nahi for Phase 0–2. Sirf:

- `recommendation_history.json` / `ActivityEvent` me naya `chat_turn` event type.
- `user_preferences.json` shape same rahega (`liked_movies`, `disliked_movies`, genres/themes).
- Watchlist shape same (`movie_id`, `title`, `added_at`).
- Future (Phase 3): chat session table agar server-side conversation memory chahiye. Abhi client-supplied context kaafi hai.

---

## 9. Testing plan

Test runner **unittest** hai (pytest nahi):

```powershell
python -m unittest discover -s tests -t tests
```

### 9.1 New test files

| File | Covers |
|---|---|
| `tests/test_chat_slots.py` | occasion/time/energy/language/decade extraction |
| `tests/test_chat_actions.py` | like/dislike/watchlist add-remove action execution |
| `tests/test_chat_clarify.py` | vague input → clarify, specific → no clarify |
| `tests/test_chat_onboarding.py` | empty vs populated preference |
| `tests/test_chat_guardrails.py` | trivia refusal, spoiler filter |
| `tests/test_chat_intent_logging.py` | chat_turn event written, failure doesn't break |

### 9.2 Existing tests to extend

- `tests/test_chat_seed_free.py` — occasion/language/decade.
- `tests/test_chat_phase2.py` — refinement negatives.
- `tests/test_chat_personalization.py` — feedback actions.
- `tests/test_chat_intelligence.py` — explain reasons.
- `tests/test_authorization.py` — personalized chat 401.
- `tests/test_guest_behavior.py` — guest chat still works.

### 9.3 Test rules

- Har feature ka **no-data / engine-failure fallback** test.
- LLM ko mock karo; tests network par depend na karein.
- Temp data dir use karo (`db_support.py` patterns follow karo).
- Frontend contract tests source-string based hain, isliye naye IDs/classes add karne par update karo.

### 9.4 Manual smoke checklist

```powershell
uvicorn backend.app:app --reload
```

- [ ] "Aaj kuch funny dikhao" → cards + reason
- [ ] "Family ke saath light comedy" → family-safe picks
- [ ] "Horror nahi chahiye" → no horror
- [ ] "Why this?" → reasons
- [ ] "Isko like karo" → preference updated
- [ ] "Argo watchlist me daalo" → watchlist updated
- [ ] "Mera taste kya hai?" → profile
- [ ] "Compare Interstellar and Arrival" → comparison
- [ ] "Interstellar ka cast?" → polite refusal
- [ ] Groq key hata ke → sab deterministic fallback chale

---

## 10. Roadmap (recommended phases)

### Phase 0 — Foundation ✅ (implemented 2026-12-09)
- [x] Extended response contract (`intent`, `suggestions`, `actions`, `context`)
- [x] `ChatRequest.last_recommendations` + frontend wiring
- [x] `backend/chat_slots.py`
- [x] Input caps + rate limit
- [x] `chat_turn` logging
- [x] Tests for all above

**Phase 0 me actually kya ship hua**

| Cheez | File |
|---|---|
| `chat()` naya signature `last_recommendations` + `_finalize_chat_result()` | `backend/chatbot.py` |
| Slot extraction + discovery query builder | `backend/chat_slots.py` (new) |
| `engine.filter_candidates(rows, language, decade)` | `backend/recommendation_engine.py` |
| `ChatRequest` caps (`message` 500, `history` 10, `exclude_titles` 20, `last_recommendations` 10) | `backend/app.py` |
| `chat` rate limit (30/min per user/IP, `Retry-After`) | `backend/app.py` |
| `_execute_chat_actions()` + optional `action_results` | `backend/app.py` |
| `_log_chat_turn()` best-effort analytics | `backend/app.py` |
| Client context + dynamic chips | `frontend/js/api.js`, `frontend/js/app.js` |
| Phase 0 tests | `tests/test_chat_phase0.py` (new) |

> **Note:** abhi `chat_slots` sirf response `context.slots` me jaata hai. Discovery query me occasion hints jodna **F1** ka kaam hai (Phase 1). `actions` contract ready hai, lekin like/watchlist intents **F5/F6** me add honge.

### Phase 1 — Differentiator (4–6 din)
- [ ] F1 occasion concierge
- [ ] F2 clarifying question
- [ ] F3 "Why this?" upgrade
- [ ] F4 negative/decade/language refinement
- [ ] F14 guardrails

### Phase 2 — Retention (4–6 din)
- [ ] F5 chat feedback actions
- [ ] F6 watchlist add/remove
- [ ] F7 onboarding
- [ ] F8 taste coach upgrade
- [ ] F9 watchlist plan

### Phase 3 — Wow (1–2 hafte)
- [ ] F10 hidden gems / regional / decade
- [ ] F11 compare / group
- [ ] F12 spoiler-safe mode
- [ ] F13 voice I/O

---

## 11. Metrics (kya measure karna hai)

| Metric | Kaise | Target |
|---|---|---|
| Chat → recommendation success | `recommendation_count > 0` / total turns | > 70% |
| Clarify rate | `intent == "clarify"` share | 10–25% (healthy) |
| Action conversion | chat feedback/watchlist actions / recommendation turns | > 8% |
| Refinement usage | refinement intent / sessions | > 20% |
| Zero-result rate | turns with 0 recs (non-refusal) | < 10% |
| LLM failure fallback rate | local fallback count / total | monitor |
| Avg response time | `/chat` latency | < 1.5s (LLM off) |
| Retention | users returning to chat within 7 days | rising |

Logging se weekly report banao; `insights` me top intents + failed queries dikhao.

---

## 12. Non-goals / risks

**Non-goals**
- General ChatGPT-style knowledge bot.
- Exact-title search replacement (search box better hai).
- Movie trivia/cast/box-office answers.
- LLM-generated movie titles.

**Risks**
- **Guest state shared hai** — feedback/watchlist actions guest mode me doosre visitors ko affect kar sakte hain. Actions ko account-only karna safer hai, ya guest state ko per-session karna padega.
- **Rate limit bypass** — `X-Forwarded-For` trust issue; proxy config fix karo.
- **Offline semantic model** — `discover_movies` fallback keyword mode deta hai; occasion/language filters ke saath results kam ho sakte hain. Honest fallback message rakho.
- **Runtime filter** — metadata me runtime nahi hai; time-based promise mat karo.
- **Country filter** — sirf `Original_Language` hai; "South Indian" ko language-based treat karo.
- **LLM latency/cost** — reply short rakho, `max_tokens` cap, rate limit.
- **Spoiler filter false positives** — "death" jaise words serious drama ke overview me bhi hote hain; reasons par apply karo, poori movie description par nahi.

---

## 13. Quick reference

| Kaam | File |
|---|---|
| Intent dispatch | `backend/chatbot.py` → `chat()` |
| Mood patterns | `backend/mood_detector.py` |
| New slots | `backend/chat_slots.py` (new) |
| Discovery / ranking | `backend/recommendation_engine.py` |
| Chat endpoint | `backend/app.py` → `chat()` |
| Request model | `backend/app.py` → `ChatRequest` |
| LLM wrapper | `backend/llm.py` |
| Preferences | `backend/preferences.py` |
| Watchlist | `backend/watchlist.py` |
| Account data | `backend/user_data.py` |
| Frontend chat | `frontend/js/app.js` → `sendChat()`, `_addChatMovies()` |
| API client | `frontend/js/api.js` → `chat()` |
| Chat markup | `frontend/index.html` → `#chatPanel` |
| Chat styles | `frontend/css/style.css` |

**Run tests**

```powershell
python -m unittest discover -s tests -t tests
```

**Run app**

```powershell
uvicorn backend.app:app --reload
```

---

*Ye document living hai — feature ship hone par status/checkbox update karte rehna.*
