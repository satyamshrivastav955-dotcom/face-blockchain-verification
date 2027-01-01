"""
Persistence for the local library.

One SQLite file (``library.db``) holds every record and its preview. The user's own photos sit next to it in
``originals/``, named by SHA-256, and the files kept for a finding (the page, the comparison, the search results) in
``evidence/<record id>/``. Nothing here talks to the network and nothing here decides anything: it stores
and returns rows.

* The database is created on first use. There is exactly one schema version so far; a file with
  any other version is refused with a clear message and never altered.
* Every call opens its own short-lived connection, so the store is safe to use from the web
  server's worker threads and leaves no open handle behind (which matters on Windows).
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

__all__ = ["LibraryStore", "LibraryVersionError", "ANCHOR_STATES"]

SCHEMA_VERSION = 1

# none: no time evidence. pending: submitted, not in a Bitcoin block yet. confirmed: checked against
# a block header. failed: the proof does not fit.
ANCHOR_STATES = ("none", "pending", "confirmed", "failed")

_DDL = """
CREATE TABLE records (
    id             TEXT PRIMARY KEY,
    kind           TEXT NOT NULL CHECK (kind IN ('image', 'finding')),
    title          TEXT NOT NULL,
    filename       TEXT NOT NULL DEFAULT '',
    mime           TEXT NOT NULL DEFAULT '',
    sha256         TEXT NOT NULL,
    phash          TEXT NOT NULL DEFAULT '',
    width          INTEGER NOT NULL DEFAULT 0,
    height         INTEGER NOT NULL DEFAULT 0,
    bytes          INTEGER NOT NULL DEFAULT 0,
    note           TEXT NOT NULL DEFAULT '',
    record_hash    TEXT NOT NULL,
    record_json    TEXT NOT NULL,
    signer_key     TEXT NOT NULL DEFAULT '',
    anchor_state   TEXT NOT NULL DEFAULT 'none',
    anchor_note    TEXT NOT NULL DEFAULT '',
    submitted_at   REAL,
    checked_at     REAL,
    block_height   INTEGER,
    block_time     INTEGER,
    has_original   INTEGER NOT NULL DEFAULT 0,
    preview        BLOB,
    sealed_at      TEXT NOT NULL,
    added_at       REAL NOT NULL
);
CREATE UNIQUE INDEX records_one_per_image ON records (sha256) WHERE kind = 'image';
-- Per kind: two people sealing one file in the same second produce the same payload, hence the same hash.
CREATE UNIQUE INDEX records_by_hash ON records (record_hash, kind);
CREATE INDEX records_by_sha ON records (sha256);
CREATE INDEX records_by_added ON records (kind, added_at DESC);

CREATE TABLE preferences (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Everything except the preview, which is only read when it is needed.
_COLUMNS = (
    "id, kind, title, filename, mime, sha256, phash, width, height, bytes, note, record_hash, record_json, signer_key, "
    "anchor_state, anchor_note, submitted_at, checked_at, block_height, block_time, has_original, sealed_at, added_at"
)


class LibraryVersionError(RuntimeError):
    """The database on disk was written by a different schema version."""


class LibraryStore:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "library.db"
        self.originals = self.data_dir / "originals"
        self.evidence = self.data_dir / "evidence"
        self._ready = False
        self._lock = threading.Lock()

    # -- connection --------------------------------------------------------

    def _prepare(self) -> None:
        """Create the database on first use, or check that it is one this build understands."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=15)
        try:
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            empty = conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0
            if version == 0 and empty:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(f"BEGIN; {_DDL} PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;")
            elif version != SCHEMA_VERSION:
                raise LibraryVersionError(
                    f"{self.path} uses library format {version}, but this build reads format {SCHEMA_VERSION}. "
                    "It was left untouched."
                )
        finally:
            conn.close()
        self._ready = True

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """A connection inside one transaction: committed on success, rolled back on error, always closed."""
        if not self._ready:
            with self._lock:
                if not self._ready:
                    self._prepare()
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # -- records -----------------------------------------------------------

    def insert_record(self, row: dict[str, Any]) -> None:
        keys = list(row)
        with self.connect() as conn:
            conn.execute(
                f"INSERT INTO records ({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})",
                [row[k] for k in keys],
            )

    def update_record(self, record_id: str, **changes: Any) -> None:
        if not changes:
            return
        assignments = ", ".join(f"{k} = ?" for k in changes)
        with self.connect() as conn:
            conn.execute(f"UPDATE records SET {assignments} WHERE id = ?", [*changes.values(), record_id])

    def get(self, record_id: str) -> dict[str, Any] | None:
        return self._one(f"SELECT {_COLUMNS} FROM records WHERE id = ?", record_id)

    def by_image(self, sha256: str) -> list[dict[str, Any]]:
        """The user's own photos with exactly these bytes."""
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM records WHERE sha256 = ? AND kind = 'image' ORDER BY added_at",
                (sha256.lower(),),
            ).fetchall()
        return [dict(r) for r in rows]

    def _one(self, sql: str, *args: Any) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    def list_records(self, *, kind: str = "", limit: int = 200, offset: int = 0) -> list[dict[str, Any]]:
        where, args = ("WHERE kind = ?", [kind]) if kind else ("", [])
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM records {where} ORDER BY added_at DESC, id LIMIT ? OFFSET ?",
                [*args, limit, offset],
            ).fetchall()
        return [dict(r) for r in rows]

    def counts(self) -> dict[str, int]:
        with self.connect() as conn:
            rows = conn.execute("SELECT kind, count(*) FROM records GROUP BY kind").fetchall()
        return {"finding": 0, "image": 0, **{r[0]: r[1] for r in rows}}

    def ids_in_state(self, state: str) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT id FROM records WHERE anchor_state = ? ORDER BY added_at", (state,)).fetchall()
        return [r[0] for r in rows]

    def due_for_check(self, submitted_before: float, checked_before: float) -> list[str]:
        """Pending records submitted before one time and not looked at since another."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id FROM records WHERE anchor_state = 'pending' AND coalesce(submitted_at, 0) < ? "
                "AND coalesce(checked_at, 0) < ? ORDER BY submitted_at",
                (submitted_before, checked_before),
            ).fetchall()
        return [r[0] for r in rows]

    def preview(self, record_id: str) -> bytes | None:
        with self.connect() as conn:
            row = conn.execute("SELECT preview FROM records WHERE id = ?", (record_id,)).fetchone()
        return bytes(row[0]) if row and row[0] is not None else None

    def delete_record(self, record_id: str) -> bool:
        row = self.get(record_id)
        if row is None:
            return False
        with self.connect() as conn:
            conn.execute("DELETE FROM records WHERE id = ?", (record_id,))
            shared = conn.execute(
                "SELECT count(*) FROM records WHERE sha256 = ? AND has_original = 1", (row["sha256"],)
            ).fetchone()[0]
        if row["has_original"] and not shared:
            self.original_path(row["sha256"]).unlink(missing_ok=True)
        shutil.rmtree(self.evidence / record_id, ignore_errors=True)
        return True

    # -- originals -----------------------------------------------------------

    def original_path(self, sha256: str) -> Path:
        return self.originals / sha256[:2] / sha256

    def save_original(self, sha256: str, data: bytes) -> None:
        path = self.original_path(sha256)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        partial.write_bytes(data)
        partial.replace(path)

    # -- the files kept for a finding ------------------------------------------

    def save_evidence(self, record_id: str, files: dict[str, bytes]) -> None:
        folder = self.evidence / record_id
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (folder / name).write_bytes(data)

    def evidence_path(self, record_id: str, name: str) -> Path:
        return self.evidence / record_id / name

    def size_on_disk(self) -> int:
        files = [self.path, self.path.with_name("library.db-wal")]
        for folder in (self.originals, self.evidence):
            files += [p for p in folder.rglob("*") if p.is_file()] if folder.is_dir() else []
        return sum(p.stat().st_size for p in files if p.is_file())

    # -- preferences ---------------------------------------------------------

    def preferences(self) -> dict[str, Any]:
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value FROM preferences").fetchall()
        return {r[0]: json.loads(r[1]) for r in rows}

    def save_preferences(self, values: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.executemany(
                "INSERT INTO preferences (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                [(k, json.dumps(v)) for k, v in values.items()],
            )
