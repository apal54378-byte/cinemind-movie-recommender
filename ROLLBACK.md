# Phase 1 Chat Upgrade Rollback

## Scope

This rollback guide covers the seed-free chat upgrade on `feat/chat-upgrade`.

Known-good markers:

- Stable branch: `main`
- Baseline tag: `baseline-v1`
- Baseline commit: `201a007`
- Phase 1 branch: `feat/chat-upgrade`
- Phase 1 checkpoint tag: `phase1-v1`
- Phase 2 branch: `feat/chat-phase2`
- Phase 2 base tag: `phase2-base`
- Phase 2 checkpoint tag: `phase2-v1`
- Phase 3 branch: `feat/chat-personalization`
- Phase 3 base tag: `phase3-base`
- Phase 3 checkpoint tag: `phase3-v1`
- Phase 4 branch: `feat/chat-personalization-toggle`
- Phase 4 base tag: `phase4-base`
- Phase 4 checkpoint tag: `phase4-v1`
- Phase 5 branch: `feat/chat-result-details-a11y`
- Phase 5 base tag: `phase5-base`
- Phase 5 checkpoint tag: `phase5-v1`
- External backup: `C:\Users\arjun\AppData\Local\Temp\opencode\CineMind-Phase1-Backups\20261120-201655`

Do not overwrite commits, delete tags, delete branches, or use `git reset --hard` or `git clean`.

## Before rolling back

Stop the running server first:

```powershell
Get-Process python, uvicorn -ErrorAction SilentlyContinue | Stop-Process
```

Check the current state:

```powershell
git status --short
git log --oneline --decorate -5
git tag --list
```

## Rollback uncommitted Phase 1 edits

If the Phase 1 changes are still uncommitted:

```powershell
git restore --source=baseline-v1 -- backend/chatbot.py
Remove-Item -LiteralPath tests\test_chat_seed_free.py -ErrorAction SilentlyContinue
Remove-Item -LiteralPath ROLLBACK.md -ErrorAction SilentlyContinue
```

Then verify:

```powershell
git status --short
& ".venv\Scripts\python.exe" -m unittest discover -s tests -v
```

## Rollback after Phase 1 is committed

`main` was not changed by Phase 1. The fastest rollback is to switch back to it:

```powershell
git checkout main
git status --short
& ".venv\Scripts\python.exe" -m unittest discover -s tests -v
```

Keep `feat/chat-upgrade` and `phase1-v1` intact unless you intentionally want to discard the experiment.

To inspect what is being avoided:

```powershell
git log --oneline --decorate main..feat/chat-upgrade
git diff main..feat/chat-upgrade
```

## Rollback Phase 2

Phase 2 lives only on `feat/chat-phase2`. To return to the polished Phase 1 state:

```powershell
git checkout feat/chat-upgrade
git status --short
& ".venv\Scripts\python.exe" -m unittest discover -s tests -v
```

The `phase2-base` tag marks the exact Phase 2 starting point if you need to inspect or compare it.

## Rollback Phase 3

Phase 3 lives only on `feat/chat-personalization`. To return to the Phase 2 state:

```powershell
git checkout feat/chat-phase2
git status --short
& ".venv\Scripts\python.exe" -m unittest discover -s tests -v
```

The `phase3-base` tag marks the exact Phase 3 starting point. Direct API calls are unchanged unless `personalized: true` is sent; the bundled frontend enables it by default.

## Rollback Phase 4

Phase 4 lives only on `feat/chat-personalization-toggle`. To return to the Phase 3 state:

```powershell
git checkout feat/chat-personalization
git status --short
& ".venv\Scripts\python.exe" -m unittest discover -s tests -v
```

The `phase4-base` tag marks the exact Phase 4 starting point. The chat panel's "For you" switch persists in `localStorage` under `cinemind.chatPersonalized` and controls the existing `personalized` flag sent to `/chat`.

## Rollback Phase 5

Phase 5 lives only on `feat/chat-result-details-a11y`. To return to the Phase 4 state:

```powershell
git checkout feat/chat-personalization-toggle
git status --short
& ".venv\Scripts\python.exe" -m unittest discover -s tests -v
```

The `phase5-base` tag marks the exact Phase 5 starting point. Chat result cards are now native buttons with visible keyboard focus, and any `Reasons` returned by the local engine are cached so the detail modal shows the same "Why recommended" context as other surfaces.

## Restore ignored data or model artifacts

Only do this if local ignored files were corrupted. The backup was hash-verified when created.

Stop the server, then copy the backup files back:

```powershell
$backup = "C:\Users\arjun\AppData\Local\Temp\opencode\CineMind-Phase1-Backups\20261120-201655"
Copy-Item -LiteralPath "$backup\.env" -Destination ".env" -Force
Copy-Item -LiteralPath "$backup\data\watchlist.json" -Destination "data\watchlist.json" -Force
Copy-Item -LiteralPath "$backup\data\user_preferences.json" -Destination "data\user_preferences.json" -Force
Copy-Item -LiteralPath "$backup\data\recommendation_history.json" -Destination "data\recommendation_history.json" -Force
Copy-Item -LiteralPath "$backup\models\movie_embeddings.npy" -Destination "models\movie_embeddings.npy" -Force
Copy-Item -LiteralPath "$backup\models\faiss_index.bin" -Destination "models\faiss_index.bin" -Force
Copy-Item -LiteralPath "$backup\models\movie_metadata.csv" -Destination "models\movie_metadata.csv" -Force
```

Verify a file hash, for example:

```powershell
Get-FileHash -LiteralPath "models\faiss_index.bin" -Algorithm SHA256
Get-FileHash -LiteralPath "$backup\models\faiss_index.bin" -Algorithm SHA256
```

## Restart and verify

Start the server:

```powershell
& ".venv\Scripts\python.exe" -m backend.app
```

A healthy startup logs metadata, embedding, and FAISS alignment for 9828 movies.

Verify the API:

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api" | ConvertTo-Json -Depth 3
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/chat" -ContentType "application/json" -Body '{"message":"Suggest something funny."}' | ConvertTo-Json -Depth 5
```

The chat response must contain exactly these keys: `reply`, `source_movie`, `recommendations`.
