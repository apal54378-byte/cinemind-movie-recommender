"""
============================================================
CineMind — shared guest-state storage adapter
============================================================
A single place for reading/writing the three shared guest-state
documents. After Stage 7 import, HTTP requests use PostgreSQL;
direct module calls and deployments without a database URL use
the preserved legacy JSON files.

PostgreSQL updates lock the document row for the full
read-modify-write operation. JSON fallback writes remain atomic
and guarded by thread and cross-process locks.
============================================================
"""

import copy
import errno
import json
import os
import tempfile
import threading
import time
from contextvars import ContextVar
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

# data/ lives next to the project root (one level above backend/).
_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

_locks = {}
_locks_guard = threading.Lock()
_guest_db: ContextVar[object | None] = ContextVar("cinemind_guest_db", default=None)


def set_guest_db(db):
    """Bind the request's database session for the shared guest documents."""
    return _guest_db.set(db)


def reset_guest_db(token) -> None:
    _guest_db.reset(token)


def _postgres_guest_db():
    db = _guest_db.get()
    if db is None:
        return None
    mode = os.getenv("GUEST_STORAGE_BACKEND", "").strip().lower()
    if mode == "postgres":
        return db
    # Auto mode switches only after all three legacy documents have been
    # imported. The import is atomic, so a partial state is an error.
    from .models import GuestState

    try:
        keys = set(
            db.scalars(
                select(GuestState.state_key).where(
                    GuestState.state_key.in_(
                        {"watchlist.json", "user_preferences.json", "recommendation_history.json"}
                    )
                )
            ).all()
        )
    except SQLAlchemyError:
        db.rollback()
        raise
    if not keys:
        return None
    required = {"watchlist.json", "user_preferences.json", "recommendation_history.json"}
    if keys != required:
        raise RuntimeError("Guest JSON migration is incomplete; refusing mixed storage.")
    return db


def _db_document(db, filename: str):
    from .models import GuestState

    row = db.get(GuestState, filename)
    if row is None:
        raise RuntimeError(
            f"Guest document '{filename}' is not migrated. "
            "Run python -m backend.migrate_guest_data first."
        )
    return row


def _lock_for(path: Path) -> threading.RLock:
    key = str(path)
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = threading.RLock()
            _locks[key] = lock
        return lock


@contextmanager
def _file_lock(path: Path):
    """Coordinate access to one JSON file across threads and processes."""
    lock_path = path.with_suffix(path.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock_file:
        if os.name == "nt":
            import msvcrt
            # msvcrt locks a byte range; ensure byte zero exists first.
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            lock_file.seek(0)
            while True:
                try:
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if (getattr(exc, "winerror", None) != 33
                            and exc.errno not in (errno.EACCES, errno.EDEADLK)):
                        raise
                    time.sleep(0.05)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def ensure_data_dir() -> Path:
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    return _DATA_DIR


def load_json(filename: str, default):
    """Read a JSON file, returning `default` if missing or malformed."""
    db = _postgres_guest_db()
    if db is not None:
        return copy.deepcopy(_db_document(db, filename).payload)
    ensure_data_dir()
    path = _DATA_DIR / filename
    try:
        with _lock_for(path):
            with _file_lock(path):
                return _read_json_unlocked(path, default)
    except (json.JSONDecodeError, OSError, ValueError):
        # Malformed file (e.g. was being written when the app crashed):
        # return the default instead of crashing the request.
        return default


def save_json(filename: str, payload) -> None:
    """Atomically write a JSON file (never leaves a half-written file)."""
    db = _postgres_guest_db()
    if db is not None:
        row = _db_document(db, filename)
        row.payload = copy.deepcopy(payload)
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise
        return
    ensure_data_dir()
    path = _DATA_DIR / filename
    with _lock_for(path):
        with _file_lock(path):
            _write_json_unlocked(path, payload)


def update_json(filename: str, default, updater):
    """Atomically read, mutate, and write JSON under a cross-process lock.

    `updater` receives the current JSON value and returns `(new_value, result)`.
    The result is returned to the caller while the updated value is persisted.
    """
    db = _postgres_guest_db()
    if db is not None:
        from .models import GuestState

        try:
            row = db.scalar(
                select(GuestState)
                .where(GuestState.state_key == filename)
                .with_for_update()
            )
            if row is None:
                raise RuntimeError(
                    f"Guest document '{filename}' is not migrated. "
                    "Run python -m backend.migrate_guest_data first."
                )
            updated, result = updater(copy.deepcopy(row.payload))
            row.payload = copy.deepcopy(updated)
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise

    ensure_data_dir()
    path = _DATA_DIR / filename
    with _lock_for(path):
        with _file_lock(path):
            current = _read_json_unlocked(path, default)
            updated, result = updater(current)
            _write_json_unlocked(path, updated)
            return result


def _read_json_unlocked(path: Path, default):
    if not path.exists():
        return copy.deepcopy(default)
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError, ValueError):
        return copy.deepcopy(default)


def _write_json_unlocked(path: Path, payload) -> None:
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as fh:
            tmp_name = fh.name
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except FileNotFoundError:
                pass


def now_iso() -> str:
    """ISO-8601 timestamp used for history / watchlist entries."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
