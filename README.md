# CineMind

A **semantic movie recommendation platform** built on Sentence Transformer embeddings and FAISS similarity search, wrapped in a FastAPI backend with a lightweight, dependency-free HTML/CSS/JS frontend.

CineMind recommends films based on the *meaningful content* of a movie's plot description — not just genre keywords. When you search for a movie, the system retrieves conceptually similar titles from a local catalogue of **9,828 movies** using **384-dimensional** vector embeddings.

> **Design principle — local-first.** Every search result, recommendation, movie detail, poster, and home-page row comes from local artifacts in `models/`. The only outbound AI call is the optional chatbot, which merely phrases a natural-language reply around results the local engine already produced. The chatbot is never a source of movie data.

---

## Table of Contents

- [Key Features](#key-features)
- [How It Works](#how-it-works)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [Configuration](#configuration)
- [API Reference](#api-reference)
- [Usage Guide](#usage-guide)
- [Backend Modules](#backend-modules)
- [Frontend](#frontend)
- [Design Principles & Constraints](#design-principles--constraints)
- [Testing](#testing)
- [Troubleshooting](#troubleshooting)
- [Documentation](#documentation)
- [License](#license)

---

## Key Features

| Feature | Description |
|---------|-------------|
| Semantic search & recommendations | FAISS nearest-neighbour retrieval with cosine similarity scores |
| Curated home page | Hero carousel, Trending Now, Top Rated, New Releases, Hidden Gems, Around the World, Fan Favorites, and daily-rotating genre rows |
| Personalized recommendations | Re-ranks local FAISS candidates using liked-movie embeddings, preferred genres, weaker watchlist affinity, hard dislike exclusions, and genre/semantic diversity |
| Personalized "Made for You" row | Uses account or guest preferences and skips already rated or saved movies |
| Movie detail modal | Full local metadata with Like / Dislike, Watchlist, Compare, More Like This, and deterministic "why recommended" explanations |
| Compare tool | Side-by-side comparison of 2–3 movies with pairwise cosine similarity |
| Recommendation Lab | Six tools in one workspace: AI Discovery, What-If, Watchlist, Preferences, Insights, History |
| What-If re-ranking | Adjust attribute sliders (action, romance, emotion, sci-fi, comedy, seriousness) or type a phrase such as *"like Inception but more action"* |
| Chatbot | Extracts intent from plain language, queries the local engine, and optionally phrases the reply via the Groq API |
| User profile | Private taste dashboard with feedback counts, genre distributions, liked/disliked summaries, watchlist interests, account dates, recent recommendations, and editable profile details |
| Local persistence | Shared guest state in PostgreSQL after migration; original JSON remains in `data/` as a recovery copy |

---

## How It Works

```
Movie overviews (text)
        │
        ▼
Sentence Transformer  (all-MiniLM-L6-v2, 384 dims, normalized)
        │
        ▼
movie_embeddings.npy  ──►  faiss_index.bin (IndexFlatIP)
        │
        ▼
FAISS similarity search  (inner product == cosine similarity on normalized vectors)
        │
        ▼
Recommendations with Semantic_Similarity score + deterministic reasons
```

The Jupyter notebook (`notebook/CineMind.ipynb`) documents the full modelling journey: a TF-IDF baseline, a genre-weighted TF-IDF variant, a hybrid ranking approach, and the final Sentence Transformer + FAISS model. The notebook also exports the three runtime artifacts below.

### The three model artifacts

| Artifact | Description |
|----------|-------------|
| `models/movie_embeddings.npy` | `(9828, 384)` float32 array; row *i* is the embedding for the movie at row *i* of the metadata CSV |
| `models/faiss_index.bin` | Serialized `faiss.IndexFlatIP` index built from the same normalized embeddings |
| `models/movie_metadata.csv` | Movie catalogue with columns `movie_id, Title, Release_Date, Overview, Popularity, Vote_Count, Vote_Average, Original_Language, Genre, Poster_Url` |

All three artifacts share the same row order. On startup the engine verifies alignment (`metadata rows == embeddings rows == FAISS vectors`) and refuses to start on mismatch.

### The core recommendation lookup

1. `find_movie("Interstellar")` — exact, case-insensitive title match → DataFrame index.
2. Use that movie's pre-saved embedding row as the query vector.
3. `faiss_index.search(query, n + 10)` — nearest neighbours by inner product.
4. Skip the query movie itself and any exact-title duplicates.
5. Return the top **n** with a `Semantic_Similarity` score (≈0–1) and a deterministic `Reasons` block.

---

## Architecture

```
 Browser
   │   fetch()  (same-origin; else falls back to http://127.0.0.1:8000)
   ▼
┌──────────────────────────── FastAPI (uvicorn, port 8000) ───────────────────────────┐
│  GET  /                     serves the frontend (index.html)                        │
│  /static  /css  /js         static mounts → frontend/                               │
│  GET  /api                  health check + catalogue stats                          │
│  GET  /movies               catalogue batches (sort, genre, language filters)       │
│  GET  /search?q=            local title search                                      │
│  POST /recommend            FAISS recommendations                                   │
│  GET  /movie/{id}           full local details                                      │
│  POST /chat                 chatbot orchestration                                   │
│  …  /watchlist, /preferences, /insights, /compare, /what-if, /ai-discovery          │
│                                                                                     │
│  backend/recommendation_engine.py   loads .npy / .bin / .csv once, FAISS logic      │
│  backend/chatbot.py                 intent extraction, AI reply orchestration       │
│  backend/storage.py                 shared guest state adapter (PostgreSQL / JSON)  │
└──────────────────────────────────────────────────────────────────────────────────────┘
        │
        ▼
 models/  (movie_embeddings.npy, faiss_index.bin, movie_metadata.csv)
```

### Request flow (happy path)

1. The user searches **"Interstellar"** → frontend calls `GET /search?q=Interstellar`.
2. The backend runs a local, case-insensitive title search.
3. If exactly one result matches, the frontend calls `POST /recommend` with that title.
4. The engine executes the FAISS lookup and returns the selected movie plus recommendations, each with a similarity score and a deterministic reasons block.
5. The frontend renders a hero for the selected movie and its similar-movie cards.
6. Clicking a card opens the detail modal via `GET /movie/{id}` with Watchlist, Like/Dislike, Compare, and More Like This actions.

For the full internal walkthrough — sequence diagrams, startup/fallback paths and request tracing — see [`PROJECT_STRUCTURE.md`](PROJECT_STRUCTURE.md).

---

## Tech Stack

| Layer | Technology |
|-------|------------|
| Backend | Python 3.9+, FastAPI, Uvicorn |
| ML / retrieval | Sentence Transformers (`all-MiniLM-L6-v2`), FAISS, NumPy, pandas |
| Frontend | Plain HTML, CSS, JavaScript (no build step, no bundler) |
| Chatbot | Groq API via the official `groq` Python SDK (`openai/gpt-oss-120b`) |
| Storage | PostgreSQL 18 for accounts and shared guest state; original guest JSON is retained as a backup |

> **Note:** The core recommendation engine loads pre-computed embeddings from disk and does not need `sentence-transformers`. AI Discovery uses `sentence-transformers` to embed query text when available; if the package or model cannot load, it falls back to the deterministic keyword/theme ranker. The dependency is included in `requirements.txt` for the semantic path.

---

## Project Structure

```
CineMind/
├── backend/
│   ├── app.py                    # FastAPI application, endpoints, CORS, static serving
│   ├── recommendation_engine.py  # Loads artifacts once; FAISS search & ranking logic
│   ├── chatbot.py                # Intent extraction, Groq reply orchestration, NLP parser
│   ├── llm.py                    # Centralized Groq client, model config and error mapping
│   ├── watchlist.py              # Watchlist persistence
│   ├── preferences.py            # Like/dislike → derived genres & themes
│   ├── insights.py               # Activity log and aggregated statistics
│   ├── storage.py                # PostgreSQL shared guest-state adapter + JSON fallback
│   ├── db.py                     # SQLAlchemy engine, sessions, declarative base
│   ├── models.py                 # PostgreSQL ORM models (users, sessions, ...)
│   ├── init_db.py                # Safe schema creation / checks for dev + test DBs
│   ├── migrate_guest_data.py     # One-time shared guest JSON → PostgreSQL import
│   ├── security.py               # Argon2 hashing, tokens, CSRF, policy checks
│   ├── auth.py                   # /auth API, session dependencies, CSRF guard
│   ├── profile.py                # authenticated profile dashboard + editing API
│   ├── user_context.py           # Request-scoped chatbot context (ContextVar)
│   ├── user_data.py              # User-scoped watchlist/preferences/activity
│   └── __init__.py
├── frontend/
│   ├── index.html                # Application shell
│   ├── css/
│   │   ├── style.css             # Main theme
│   │   └── responsive.css        # Mobile / tablet breakpoints
│   └── js/
│       ├── api.js                # Central fetch wrapper (single API access point)
│       ├── auth.js               # Sign in / register / sign out UI
│       ├── app.js                # UI logic: search, rows, modal, compare, lab, chat
│       ├── utils.js              # Formatters and safe HTML escaping
│       └── notifications.js      # Toast notifications
├── models/                       # ML artifacts (gitignored; place manually)
│   ├── movie_embeddings.npy
│   ├── faiss_index.bin
│   └── movie_metadata.csv
├── data/                         # Runtime user data (gitignored; auto-created)
│   ├── watchlist.json
│   ├── user_preferences.json
│   └── recommendation_history.json
├── notebook/
│   └── CineMind.ipynb            # Training + artifact export pipeline
├── tests/
│   ├── test_chatbot_groq.py      # Groq provider, client lifecycle, chatbot fallbacks
│   ├── test_targeted_fixes.py    # Sentence-model loading, discovery paths, storage locking
│   ├── test_auth.py              # Registration, login, sessions, cookies, CSRF
│   ├── test_account_security.py  # Password rotation, session revocation, deletion
│   ├── test_authorization.py     # Cross-user isolation and authorization
│   ├── test_user_data.py         # PostgreSQL user-data service behaviour
│   ├── test_profile.py           # Profile privacy, validation, taste dashboard, and scoped recommendation context
│   ├── test_taste_profile.py     # Request-time taste analysis for likes/dislikes/watchlist
│   ├── test_personalized_recommendations.py # Ranking, dislike filtering, weights, diversity, standard-path compatibility
│   ├── test_profile_frontend.py  # Profile UI/API contract and safe dynamic rendering
│   ├── test_guest_behavior.py    # Guest JSON paths stay isolated from accounts
│   └── db_support.py             # Test-only DB guard, engine override, cleanup
├── .env.example                  # Environment variable template
├── .env                          # Local configuration (gitignored)
├── requirements.txt
├── README.md                     # This file
└── PROJECT_STRUCTURE.md          # Internal architecture & workflow documentation
```

---

## Getting Started

### Prerequisites

- **Python 3.9+** (3.10 or 3.11 recommended)
- **PostgreSQL 18** for accounts and per-user data (guests do not need it)
- The three model artifacts in `models/` (see [The three model artifacts](#the-three-model-artifacts))

> **Important:** `.gitignore` excludes `models/`, `data/`, and `.env`, so these are never committed. Copy the artifacts into `models/` locally after cloning.

### 1. Place the model artifacts

Copy the three exported files from the notebook into `models/`:

```
models/movie_embeddings.npy
models/faiss_index.bin
models/movie_metadata.csv
```

### 2. Create a virtual environment

```bash
# Windows
python -m venv venv
venv\Scripts\activate

# macOS / Linux
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment (optional)

```bash
cp .env.example .env
```

The backend auto-loads `.env` on startup via `python-dotenv`; `.env` is ignored by Git and should stay local. In PowerShell:

```powershell
Copy-Item .env.example .env
notepad .env
```

Set `GROQ_API_KEY` there (never commit or share the file). Alternatively, set the key only for the current PowerShell session:

```powershell
$env:GROQ_API_KEY = "gsk_your_key_here"
python -m backend.app
```

### 5. Start the server

```bash
uvicorn backend.app:app --reload --port 8000
```

or, to honour `HOST` / `PORT` from `.env`:

```bash
python -m backend.app
```

A healthy startup logs an index-alignment check:

```
[CineMind] Loading movie_metadata.csv ...
[CineMind] Loaded 9828 movies from metadata.
[CineMind] Embeddings shape: (9828, 384)
[CineMind] FAISS index total vectors: 9828
[CineMind] Index alignment OK (9828 movies). Engine ready.

INFO:     Uvicorn running on http://127.0.0.1:8000
```

### 6. Open the application

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. FastAPI serves the entire frontend at the root; the static assets are additionally mounted under `/static`, `/css`, and `/js` for IDE live-preview support.

---

## Configuration

Environment variables (`.env`):

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | *(required for accounts and migrated guest state)* | PostgreSQL URL used by the app (e.g. `postgresql+psycopg://.../cinemind`) |
| `TEST_DATABASE_URL` | *(required for DB tests)* | Separate test database; must end in `_test` |
| `SESSION_COOKIE_NAME` | `cinemind_session` | HttpOnly session cookie name |
| `SESSION_MAX_AGE_SECONDS` | `604800` | Server-side session lifetime (7 days) |
| `COOKIE_SECURE` | `false` in development; always `true` in production | Local HTTP setting; production cookies are forced Secure |
| `CSRF_SECRET` / `SECRET_KEY` | *(random per process)* | Stable key for CSRF token derivation; set it in production |
| `GUEST_STORAGE_BACKEND` | `auto` | `auto` uses PostgreSQL after all guest documents are imported; `postgres` requires the migration to be complete |
| `ALLOWED_ORIGINS` | local hosts | Comma-separated CORS origins (credentials are enabled) |
| `GROQ_API_KEY` | *(empty — fallback replies)* | Groq API key for the chatbot |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq-hosted chat model id |
| `GROQ_BASE_URL` | *(Groq SDK default)* | Optional API base URL override (proxy / gateway) |
| `GROQ_TIMEOUT` | `30` | Per-request timeout in seconds |
| `HOST` | `127.0.0.1` | Bind host (used with `python -m backend.app`) |
| `PORT` | `8000` | Bind port |
| `PUBLIC_BASE_URL` | `http://127.0.0.1:8000` | Absolute URL used to build verification/reset links in email |
| `SMTP_HOST` | *(empty)* | SMTP relay; when empty, development logs links instead of mailing |
| `SMTP_PORT` | `587` | SMTP port |
| `SMTP_USER` / `SMTP_PASSWORD` | *(empty)* | SMTP credentials (login is skipped when the user is empty) |
| `SMTP_FROM` | `SMTP_USER` | From address for transactional mail |
| `SMTP_STARTTLS` / `SMTP_SSL` | `true` / `false` | TLS mode for the SMTP connection |
| `RATE_LIMIT_<SCOPE>_LIMIT` | see `.env.example` | Sliding-window attempt ceiling per scope |
| `RATE_LIMIT_<SCOPE>_WINDOW_SECONDS` | see `.env.example` | Window length for that scope |

### Database setup (accounts)

Browsing, search, recommendations and the chatbot work without an account. Creating an account or saving a watchlist/preferences while signed in uses PostgreSQL.

```bash
# Create tables + case-insensitive unique indexes (safe to re-run)
python -m backend.init_db

# Import the shared guest JSON documents after checking their contents
python -m backend.migrate_guest_data

# Check the test database too, without changing data
python -m backend.init_db --test --check

# Import the guest documents into the separate test database when needed
python -m backend.migrate_guest_data --test
```

`init_db` never drops or rewrites existing data. It refuses to add the case-insensitive indexes if duplicate emails/usernames already exist and reports them instead. The guest import is additive and idempotent: it stores the three shared documents in `guest_state` without a `user_id` and leaves the original JSON files untouched. After import, HTTP guest requests use PostgreSQL; direct legacy module calls and deployments without a database URL continue to use JSON. The preserved JSON is a pre-migration recovery snapshot; do not switch a database-enabled deployment back to that stale snapshot after guest requests have changed. `.env` is git-ignored; never commit real database passwords or secrets.

The profile schema update is additive: init_db adds nullable full_name, bio, last_login_at and email_verified_at fields plus an avatar_key default for existing users, and creates the `email_tokens` table. Run python -m backend.init_db before using profile, verification or password-reset endpoints on an existing installation. Profile avatars use a fixed server-validated icon set; arbitrary image URLs and uploads are rejected. Email is read-only; changing it requires a fresh verification flow. Recently viewed films are tracked per account (and per guest) from detail views and surfaced on the home page and in the profile.

### Email verification and password reset

- **Optional delivery.** With `SMTP_HOST` set, verification and reset mail is sent over SMTP. Otherwise, in development the one-time link is written to the server log under the `cinemind.email` logger — never to an HTTP response. In production an unconfigured relay logs a warning and skips the mail.
- **Single use, hashed.** Only a SHA-256 hash of each token is stored in `email_tokens`; tokens expire (24h for verification, 1h for reset) and are consumed atomically. Password reset revokes every existing session and clears the caller's cookies.
- **No account enumeration.** `POST /auth/password-reset/request` always returns the same message and status whether or not the email exists.

### Rate limiting

Login, registration, password reset, token confirmation and verification resend use a dependency-free sliding-window limiter (`backend/rate_limit.py`) keyed by client IP (`X-Forwarded-For` when present) and, for login/reset, also by email. Exceeding a bucket returns `429` with a `Retry-After` header. The limiter is **process-local** — a multi-worker or multi-instance deployment should add a shared limiter (reverse proxy or Redis) in front of it.

The chatbot uses the **official Groq Python SDK** (`groq`). No other provider is used: if Groq is not configured or unreachable, the chatbot returns a deterministic local reply built from the local engine's results and never silently switches providers.

The default model, `openai/gpt-oss-120b`, is a current **Groq production model** (see the [Groq models list](https://console.groq.com/docs/models)). Override it with `GROQ_MODEL`, for example `openai/gpt-oss-20b` or `llama-3.1-8b-instant`.

To enable Groq, set `GROQ_API_KEY` in the local, Git-ignored `.env` file and restart the backend. The server logs a warning when the key is missing or empty; it **never** prints the key value. Authentication errors, rate limits (HTTP 429), timeouts, connection failures and invalid model ids are logged with a clear diagnosis, and the chatbot falls back to its local reply.

**Backward compatibility:** the previous `AI_API_KEY` and `AI_MODEL` variables are still read as fallbacks when the corresponding `GROQ_*` variable is unset. They are deprecated — migrate to `GROQ_API_KEY` / `GROQ_MODEL`. The old `AI_BASE_URL` variable is no longer used.

### Port already in use (Windows)

If the port is occupied, identify the listener and inspect its process before deciding whether to stop it:

```powershell
$listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
$listener | Select-Object LocalAddress, LocalPort, OwningProcess
Get-Process -Id $listener.OwningProcess
```

If you have confirmed it is safe to stop, do so deliberately:

```powershell
Stop-Process -Id $listener.OwningProcess
```

Or leave it running and start CineMind on another available port:

```powershell
uvicorn backend.app:app --reload --port 8021
```

Then open `http://127.0.0.1:8021`; the frontend and API are served by that same backend. When starting with `python -m backend.app`, set `PORT` in the current PowerShell session first (for example `$env:PORT = '8021'`).

---

## API Reference

| Method | Endpoint | Query / Body | Description |
|--------|----------|--------------|-------------|
| GET | /profile | — | Authenticated account profile and user-scoped taste/activity summary |
| PATCH | /profile | full_name, username, bio, avatar_key | Update current account profile (CSRF required) |
| GET | `/` | — | Serves the frontend UI |
| GET | `/api` | — | Health check + movie count + embedding dimension |
| POST | `/auth/register` | `{"email","username","password"}` | Create account + set session cookies |
| POST | `/auth/login` | `{"email","password"}` | Sign in + set session cookies |
| POST | `/auth/logout` | — | Revoke session (requires CSRF header) |
| GET | `/auth/me` | — | Current account + CSRF token |
| GET | `/auth/sessions` | — | Safe session metadata for the current account |
| POST | `/auth/change-password` | `current_password`, `new_password`, `confirm_password` | Reauthenticate, change hash, rotate current session and revoke prior sessions |
| POST | `/auth/logout-all` | — | Revoke all current-account sessions (CSRF required) |
| POST | `/auth/delete-account` | `current_password`, `confirmation` | Reauthenticate and delete account-owned records (CSRF required) |
| POST | `/auth/verify-email/confirm` | `{"token"}` | Consume a verification token and mark the email verified |
| POST | `/auth/verify-email/resend` | — | Re-send the verification link for the signed-in account (CSRF required) |
| POST | `/auth/password-reset/request` | `{"email"}` | Send a reset link if the account exists (generic response) |
| POST | `/auth/password-reset/confirm` | `token`, `new_password`, `confirm_password` | Set a new password, revoke all sessions |
| GET | `/movies` | `limit`, `offset`, `sort_by`, `genre`, `lang`, `not_lang`, `min_votes` | Paged catalogue batches; response includes `total`, `offset`, `limit`, `has_more` |
| GET | `/recently-viewed` | — | Recently viewed films for the signed-in account (or guest) |
| GET | `/search` | `q=title` | Local, case-insensitive title search |
| POST | `/recommend` | `{"movie","n","personalized":false}` | Standard FAISS recommendations by default; signed-in personalized ranking when true (`n ≤ 20`) |
| GET | `/movie/{movie_id}` | — | Full local movie details |
| POST | `/chat` | `{"message"}` | Chatbot (local engine + optional AI reply) |
| GET | `/watchlist` | — | Watchlist entries enriched with live metadata |
| POST | `/watchlist/add` | `{"movie_id"}` | Add to watchlist (duplicates ignored) |
| DELETE | `/watchlist/remove/{movie_id}` | — | Remove from watchlist |
| GET | `/watchlist/check/{movie_id}` | — | Watchlist membership check |
| GET | `/preferences` | — | Likes, dislikes, derived genres and themes |
| POST | `/preferences/feedback` | `{"movie_id","action":"like\|dislike"}` | Record feedback |
| POST | `/preferences/reset` | — | Clear all preferences |
| GET | `/insights` | — | Aggregated activity statistics |
| POST | `/compare` | `{"movies":["id1","id2","id3"]}` | Side-by-side comparison (2–3 movies, pairwise similarity for pairs) |
| POST | `/what-if` | `{"movie","n","action","romance","emotion","scifi","comedy","seriousness","phrase"}` | Attribute-weighted re-ranking |
| POST | `/ai-discovery` | `{"query","n"}` | Grounded natural-language discovery (`n ≤ 24`) |

**`sort_by` values for `/movies`:** `popularity` (default), `rating`, `title`, `newest`, `favorites` (most votes), `gems` (high rating, low popularity).

### Authentication and isolation

- Sessions use an **HttpOnly, SameSite=Lax** cookie; only a SHA-256 hash of the session token is stored in PostgreSQL. Production always sets `Secure`; local HTTP development can leave `COOKIE_SECURE=false`.
- The CSRF token is returned by `/auth/me`, `/auth/login` and `/auth/register` and must be sent as `X-CSRF-Token` on authenticated state-changing requests. It is kept in memory by the frontend, never in `localStorage`.
- Authenticated watchlist, preferences, insights and activity are scoped to the logged-in `user_id`. Guest watchlist, preferences and activity live in shared PostgreSQL `guest_state` documents with no `user_id`; accounts never see guest data and guests never see account data. The source JSON files remain unchanged as a recovery copy.
- `personalized=true` on `/recommend` or `/chat` requires a signed-in account and returns `401` for guests.
- The profile endpoint and personalized ranker load preferences, watchlist, and activity with the authenticated account's `user_id`; request data never accepts a client-supplied owner id. Guest storage stays on its existing separate legacy path.
- Passwords are hashed with Argon2id and must be 8–128 characters with at least one letter and one digit. Email and username uniqueness is case-insensitive at the database level.
- Password changes require the current password and matching confirmation, reject reusing the current password, rotate the current session, and revoke all previous sessions. Session listings reveal only device text and timestamps, never token hashes.
- Account deletion requires the current password, CSRF validation, and the exact confirmation text `DELETE MY ACCOUNT`. It deletes the account and its cascading sessions, watchlist, preferences, and activity from the active database. Guests receive `401` and cannot trigger account deletion; shared guest state and CineMind movie/model assets are untouched. Database backups, if configured by the operator, remain subject to their separate backup-retention schedule.

Every response is passed through a JSON cleaner that converts pandas/NumPy values and `NaN` into plain JSON-safe types.

### Personalized recommendation ranking

The standard `personalized=false` `/recommend` path still returns the existing FAISS ordering and is the API default. Signed-in browsing in the frontend requests `personalized=true`; authenticated `/chat` personalization uses the same scoped interaction signals. Personalized candidates still come from the existing FAISS or local discovery candidate generator. No model is retrained and no artifact is modified.

The weighted score before diversity adjustment is:

| Signal | Weight | Meaning |
|---|---:|---|
| Candidate relevance | 0.40 | Seed-movie cosine similarity from FAISS; seed-free chat uses the local discovery relevance score |
| Similarity to explicit likes | 0.30 | Mean of the candidate's top three positive cosine similarities (negative values clipped to zero) against the user's liked-movie embeddings |
| Preferred genres | 0.15 | Fraction of the candidate's genres matching genres derived from explicit likes |
| Selected-movie genre overlap | 0.10 | Fraction of candidate genres shared with the selected seed; zero for seed-free discovery |
| Watchlist similarity | 0.05 | Mean of the candidate's top three positive cosine similarities (negative values clipped to zero) against the user's saved-movie embeddings |

Disliked movies are hard-filtered. Already liked and watchlisted titles are also omitted to avoid suggesting items already rated or saved. The engine searches an expanded FAISS candidate pool, then greedily selects results with a diversity adjustment of `0.12 × max(0.65 × embedding similarity + 0.35 × genre Jaccard overlap)` against already selected results. When alternatives exist, no primary genre exceeds `ceil(requested count × 0.50)`. A diversity cap is not applied when it would leave no alternatives. These values are named constants in `backend/recommendation_engine.py` and are covered by ranking tests; they are starting weights, not a claim of measured production relevance improvement.

The `Reasons` block reports only ranking signals that applied: semantic or discovery relevance, liked-movie similarity, preferred/seed genre matches, watchlist similarity, and diversity selection. `Score_Contributions` exposes weighted contributions and the diversity adjustment. The original `Semantic_Similarity`, `Genre_Match`, and `Preference_Match` fields remain available for clients.

### Profile taste data

Authenticated `GET /profile` returns a `taste_summary` derived on each request from that account's current feedback and watchlist. It includes `total_likes`, `total_dislikes`, `total_watchlist`, `genres` and `themes` as `{name, count, share}` distributions, `most_liked_movies`, `disliked_movies`, `avoided_genres`, `avoided_themes`, `watchlist_genres`, `summary`, and `has_data`. Empty fields are empty arrays or zero counts; no sample statistics are inserted. The frontend renders this API result with an explicit empty state, and profile-load failures remain visible as an error state.

### Chat response shape

```json
{
  "reply": "...",
  "source_movie": { "Title": "...", "...": "..." },
  "recommendations": [ { "Title": "...", "Semantic_Similarity": 0.76, "...": "..." } ]
}
```

`source_movie` is `null` and `recommendations` is empty when no movie could be identified in the message.

### Examples

```bash
# Pull 5 FAISS recommendations for Interstellar
curl -X POST http://127.0.0.1:8000/recommend \
  -H "Content-Type: application/json" \
  -d '{"movie":"Interstellar","n":5}'

# Chatbot
curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"Suggest 5 movies like Interstellar"}'

# What-If re-ranking
curl -X POST http://127.0.0.1:8000/what-if \
  -H "Content-Type: application/json" \
  -d '{"movie":"Interstellar","n":8,"action":70,"romance":10,"phrase":"like Inception but more action"}'
```

---

## Usage Guide

1. **Search a movie.** Type a title in the search bar and press Enter. If there is exactly one match it loads immediately; otherwise click a result card. The hero shows the selected movie with "More Like This" cards below.
2. **Browse home rows.** The carousel auto-scrolls through the most popular films. Curated rows (Trending, Top Rated, New Releases, Hidden Gems, Around the World, Fan Favorites) plus genre rows and the personalized "Made for You" row (once you like a movie) fill the rest of the page. The row skips movies already liked, disliked, or saved.
3. **Open a movie.** Click any card to open the details modal with local metadata and actions: Watchlist, Like / Dislike, Compare (up to 3 movies in the floating dock), and More Like This.
4. **Recommendation Lab.** Open the lab (top-right flask icon) to try AI Discovery ("emotional sci-fi movies about space"), What-If sliders (seed "Interstellar"), Watchlist, Preferences, Insights, and History.
5. **Chat with the bot.** Click Chat and try "Suggest 5 movies like Interstellar", "Give me 3 movies similar to Avengers", or "Recommend movies like Titanic".

---

## Backend Modules

### `backend/app.py` (FastAPI)

- Serves the whole frontend: `index.html` at `/`, and also mounts `/static`, `/css`, `/js` so a plain IDE live-preview of `frontend/` works too.
- **CORS middleware** allows the origins listed in `ALLOWED_ORIGINS` (credentials enabled).
- `/movies` supports `sort_by=popularity|rating|title|newest|favorites|gems` plus `genre`, `lang`, `not_lang` and `min_votes` filters — this powers the carousel, all curated rows, the personalized "Made for You" row and the genre rows.
- `/what-if` accepts six integer attribute weights plus an optional `phrase`; NLP phrases from `chatbot.parse_whatif_phrase` are merged into the weights.
- `/compare` accepts 2–3 ids/titles and, for a pair, computes a cosine `Pair_Similarity` from the existing embeddings.
- Every response passes through `_clean()`, which converts pandas/NumPy values (and `NaN`) into JSON-safe types.
- Pydantic models validate every POST body.

### `backend/recommendation_engine.py`

Module-level code runs **once** when the app first imports it: it resolves `models/` from `Path(__file__)`, fails fast with a clear `FileNotFoundError` for missing artifacts, loads the CSV (adding a `movie_id` if absent), loads the embeddings (casting to float32), loads the FAISS index, verifies row alignment, and caches lowercase title/overview/genre columns plus popularity/rating series.

| Function | Purpose |
|----------|---------|
| `find_movie(title)` | exact case-insensitive title → DataFrame index / `None` |
| `find_movie_index_by_id(movie_id)` | resolve `movie_id` (str/int/float) → DataFrame index |
| `get_movie_details(movie_id)` | full-fields dict by id (accepts int or string; NaN-safe) |
| `get_recommended_movie_details(title, n)` | FAISS top-n similar movies with similarity score + reasons |
| `search_movies(query, limit)` | case-insensitive substring title search |
| `more_like_this(movie_id, n)` | same FAISS path keyed on `movie_id` |
| `recommend_personalized(title, n, prefs)` | FAISS candidate generation plus weighted taste scoring, hard dislike filtering, user-specific liked/watchlist similarity, and diversity-aware reranking |
| `what_if_recommendations(title, weights, n)` | FAISS neighbourhood re-ranked with attribute weights |
| `discover_movies(query, limit)` | grounded discovery (embedding search if available, else keyword fallback) |
| `build_reasons(query, candidate, prefs)` | deterministic "why recommended" factors/reasons |
| `genre_list(value)` | `"Action, Adventure"` → `["Action","Adventure"]`, NaN-safe |
| `themes_in_text(text)` | which of six theme dimensions' keywords appear in a text |

### `backend/chatbot.py`

An orchestration layer, not a model:

1. `_extract_count(message)` — finds a *count* only when the number is clearly tied to movie wording (e.g. `"5 movies"`, `"give me 3"`). Numbers embedded in titles (`"12 Angry Men"`, `"1917"`) are ignored → default **5**.
2. `_extract_title(message)` — handles quotes, `"like X"`, `"similar to X"`, `"such as X"`, and intent-prefixed requests like `"recommend Avengers Endgame please"`.
3. `_best_title_match(candidate)` — exact match first, then **punctuation-folded** substring matching so `"Avengers Endgame"` finds `"Avengers: Endgame"`.
4. `engine.get_recommended_movie_details(...)` — the real FAISS results.
5. `_ai_summarize(...)` — optional: sends the real results to **Groq** with a strict prompt ("only mention movies from this list") to produce a friendly 2–4 sentence reply. If `GROQ_API_KEY` is unset or the call fails, it falls back to a deterministic reply.
6. `parse_whatif_phrase(phrase)` — maps slider-language (`"more emotional"`, `"less serious"`, `"like X but more action"`) onto the six What-If dimensions and optionally extracts a seed title.

### `backend/llm.py`

The single place where the chatbot's external provider is configured and created:

- Wraps the official `groq` SDK; the client is created lazily and cached.
- Reads `GROQ_API_KEY` (legacy `AI_API_KEY` fallback), `GROQ_MODEL` (default `openai/gpt-oss-120b`), `GROQ_BASE_URL` and `GROQ_TIMEOUT` (default 30 s). The key value is never logged.
- `chat_completion(...)` maps Groq errors to safe, actionable messages — authentication (401), permission (403), rate limit (429), timeout, connection error, and invalid/retired model id — then raises `LLMUnavailable` so callers fall back locally.
- `provider_status()` returns a diagnostic snapshot that contains **no** secrets.

### `backend/storage.py`

A shared guest-state adapter used by the other modules:

- After migration, HTTP guest requests read/write the shared PostgreSQL `guest_state` documents, with row locks for updates.
- Direct legacy module calls and deployments without a database URL continue to use JSON files.
- JSON fallback writes remain atomic (temp file + `os.replace`) and protected by thread and cross-process file locks.
- `now_iso()` — ISO-8601 UTC timestamps.
- Original source documents remain unchanged in `data/` as a recovery copy.

### `backend/watchlist.py`

- Stores `{movie_id, title, added_at}` entries in the shared guest document or in a signed-in user's PostgreSQL watchlist.
- `add_to_watchlist` ignores duplicates (returns `added:false`) and raises `LookupError` for unknown ids.
- `get_watchlist()` **enriches** each entry with live metadata from `movie_metadata.csv` — the JSON file stays small and the dataset remains the single source of truth.

### `backend/preferences.py`

- Stores guest likes/dislikes in shared guest state and signed-in likes/dislikes in that user's PostgreSQL preferences.
- After every `like`/`dislike`, `_recompute_tags` **derives** `preferred_genres`, `preferred_themes` and `favorite_genres` (with counts) from the liked movies using real dataset genres — never invented categories.
- Liking a movie removes it from dislikes, and vice-versa.

### `backend/insights.py`

- Logs guest activity in shared guest state and signed-in activity in PostgreSQL (capped at 500 entries): `search`, `recommend`, `discovery`, `whatif`, `feedback`.
- `get_insights()` aggregates totals, favourite genres (from preferences), most-searched genres, recently recommended titles and the last 20 activity events. Best-effort — logging never breaks a request.

---

## Frontend

Static files under `frontend/`, all served by FastAPI (no build step, no bundler):

| File | Purpose |
|------|---------|
| `index.html` | Page skeleton: hero, carousel, home rows, detail modal, Compare dock, Recommendation Lab, chatbot panel |
| `css/style.css` | Main styles (dark premium theme, cards, chat, lab) |
| `css/responsive.css` | Mobile / tablet breakpoints |
| `js/api.js` | Thin `fetch` wrapper — the single place that talks to the API |
| `js/app.js` | UI logic: search, rows, modal, compare dock, RecLab tabs, chat |
| `js/utils.js` | Formatters: year, rating, similarity %, poster, genre, escaping |
| `js/notifications.js` | Toast notifications |

### Key behaviours

- **Search** — pressing Enter or the Search button calls `/search`. A single result immediately loads that movie plus recommendations; otherwise cards render. Clicking a search-result card loads that movie with recommendations, while recommendation / row / chatbot cards open the detail modal.
- **Home rows** — the carousel (top 10 by popularity) auto-scrolls; Trending Now, Top Rated (min 500 votes), New Releases, Hidden Gems (min 150 votes), Around the World (`not_lang=en`), Fan Favorites and the daily-rotating genre rows all come from `/movies` with backend-side sorting. **Made for You** appears once the user has liked at least one movie (built from top preferred genres).
- **Hero stats** — the movie count (`9,828`) and embedding dimension (`384`) are fetched from `/api` at startup so they always match the real catalogue.
- **Detail modal** — full local fields plus action buttons: Watchlist (toggle via `/watchlist/check`), Like/Dislike (updates preferences), Compare (up to 3 chips in the floating dock), More Like This, and the deterministic **Why recommended** reasons.
- **Compare dock** — a floating tray; with 2–3 chips it calls `/compare` and shows side-by-side cards (pairwise similarity for pairs).
- **Recommendation Lab** — `AI Discovery`, `What-If`, `Watchlist`, `Preferences`, `Insights` and `History` as tabs in one workspace, each rendering into `#recLabWorkspace` without reloading the page.
- **Chat box** — quick-reply chips, a typing indicator, and clickable movie cards that open the detail modal.
- **Mobile** — the chat panel slides over the screen; hover-free card layouts.

### HTML escaping

All user-visible strings pass through `Utils.esc()`, and missing posters fall back to an inline SVG data-URI placeholder, so unusual titles never break the layout or inject markup.

---

## Design Principles & Constraints

1. **Local-first** — search, recommendations, details, posters, home rows, and every suggestion come purely from `models/`. No external movie API (TMDB etc.) is called at runtime.
2. **One-time model load** — embeddings / FAISS / CSV load once at import and are reused; the model is never retrained or re-indexed per request.
3. **The chatbot never invents movies** — it can only talk about the engine's real output.
4. **Grounded discovery** — `discover_movies` returns only real rows; the sentence-transformer path (if installed) searches the local index, and the fallback ranker uses keyword/theme hits over local text.
5. **Alignment safety** — metadata, embeddings, and FAISS must have identical row counts; the app refuses to start otherwise.
6. **JSON-safe responses** — pandas/NumPy natives and `NaN` are normalized before returning to the browser.
7. **Deterministic explanations** — `build_reasons` is pure rule-based logic; no LLM is consulted to justify a recommendation.
8. **Safe guest persistence** — migrated shared guest documents use PostgreSQL; original JSON files remain intact for recovery and JSON-only deployments.
9. **User data isolation** — account-owned data is scoped by `user_id`; shared guest state has no `user_id` and never mixes with account data.

---

## Deployment

A minimal container setup is included:

| File | Purpose |
|------|---------|
| `Dockerfile` | Python 3.12 image, non-root user, `/api` healthcheck, dependency layer caching |
| `docker-compose.yml` | `app` + PostgreSQL 16 with a health-gated startup |
| `scripts/docker-entrypoint.sh` | Waits for the database, runs `backend.init_db`, then starts uvicorn |
| `.dockerignore` | Keeps `.env`, `data/`, `tests/`, notebooks and caches out of the image |

```bash
# Build and start the app + database
docker compose up --build

# Then open http://localhost:8000
```

Set these in a local (git-ignored) `.env` before a real deployment:

- `ENV=production`, `COOKIE_SECURE=true` and a long, stable `CSRF_SECRET`.
- `ALLOWED_ORIGINS` — your real HTTPS origin(s).
- `PUBLIC_BASE_URL` — the public URL used in verification/reset links.
- `SMTP_HOST`/`SMTP_*` — otherwise verification/reset email is skipped in production.
- `POSTGRES_PASSWORD` — the compose default is a placeholder.

The image copies `models/` (about 30 MB of embeddings + FAISS + metadata) so it runs fully offline. For public traffic, terminate TLS at a reverse proxy, and add a shared rate limiter (proxy or Redis) because the built-in limiter is per process.

---

## Evaluation

`scripts/evaluate_recommendations.py` measures ranking quality proxies over a spread of seed movies without needing per-user ground truth:

```bash
.venv\\Scripts\\python.exe scripts/evaluate_recommendations.py --k 10 --samples 200
.venv\\Scripts\\python.exe scripts/evaluate_recommendations.py --json report.json
```

It reports mean genre overlap, genre diversity, semantic similarity, and precision/recall/nDCG@k against a "shares a genre with the seed" pseudo-relevance judgement. The pure metric helpers live in `backend/evaluation.py` and are unit-tested; the script only reads the existing artifacts and never retrains.

---

## Testing

The suite uses `unittest`; provider/model tests use mocks and require no network access or real API key. PostgreSQL-backed authentication, guest migration and isolation tests use only the separate test database.

Authentication, migration and isolation tests use the separate `TEST_DATABASE_URL` database only. They refuse to run against a database whose name does not end in `_test`, reset test users and shared guest-state rows, and clean up after themselves. Set `TEST_DATABASE_URL` in `.env` before running the full suite.

```bash
python -m unittest discover -s tests -v
```

Expected result (current suite):

```
Ran 167 tests in ~40s

OK
```

> The original module tests still call route functions directly. The newer auth/authorization tests drive the HTTP layer with `TestClient` and the dedicated test database.

---

## Troubleshooting

| Symptom | Cause / fix |
|---------|-------------|
| `Model artifacts not found` | One of the three files is missing from `models/` |
| `INDEX ALIGNMENT ERROR` | CSV / embeddings / FAISS row counts differ — re-export from the notebook without reordering or filtering rows |
| Cannot reach backend | Uvicorn not running, or the frontend opened from `file://` — use the server URL, or set `API.BASE` in `frontend/js/api.js` |
| Posters missing | `Poster_Url` empty → placeholder rendered; no external poster API is called |
| Chatbot gives plain replies | `GROQ_API_KEY` unset/empty — set it in `.env` and restart the server |
| Chatbot logs "Groq call failed" | Check the message: `401` = bad key, `429` = rate limit (retry), `timed out`/`connection` = network or `GROQ_TIMEOUT`, `invalid/retired model id` = fix `GROQ_MODEL` |
| `.env` values ignored | `python-dotenv` missing from an old environment — `pip install -r requirements.txt` (installs it) or `pip install python-dotenv`, then restart |
| `No module named 'groq'` | Run `python -m pip install -r requirements.txt` in the same interpreter/venv used to start the server |
| Preferences / watchlist not saving | The `data/` directory is auto-created next to `backend/` on first write; verify it exists |
| CORS errors | Only configured origins are allowed now. Add the correct origin to `ALLOWED_ORIGINS` and use the same hostname (`localhost` vs `127.0.0.1`) as the page |

---

## Documentation

- [`PROJECT_STRUCTURE.md`](PROJECT_STRUCTURE.md) — internal architecture: startup/initialization, request workflows (recommendation, AI Discovery, chatbot), Mermaid diagrams, storage, error/fallback paths, and a request-tracing guide.
- [`CHATBOT_FEATURES.md`](CHATBOT_FEATURES.md) — chatbot feature roadmap and implementation guide: current flow, shared foundation, per-feature specs (occasion concierge, clarifying questions, feedback actions, onboarding, compare, voice), API/test changes, and phased rollout.
- `notebook/CineMind.ipynb` — end-to-end notebook: TF-IDF baseline → Sentence Transformer + FAISS, with artifact export.

---

## License

This project is provided for educational use. No license file is included — clarify ownership and licensing terms before redistribution.
