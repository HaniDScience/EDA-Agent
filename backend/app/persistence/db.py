"""SQLite access with a tiny forward-only migration runner (PRAGMA user_version)."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

MIGRATIONS: list[str] = [
    # 1: projects
    """
    CREATE TABLE projects (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('analyzing', 'ready', 'failed', 'interrupted')),
        rows INTEGER NOT NULL,
        columns INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        analyzed_at TEXT,
        analysis_version INTEGER NOT NULL,
        sample_size INTEGER,
        load_report TEXT NOT NULL DEFAULT '{}',
        error TEXT
    );
    CREATE INDEX idx_projects_created ON projects (created_at DESC);
    """,
    # 2: ownership and sharing. Rows that predate accounts belong to the single local user until they are imported to a real owner.
    """
    ALTER TABLE projects ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'local-user';
    CREATE INDEX idx_projects_owner ON projects (owner_id, created_at DESC);
    CREATE TABLE dataset_shares (
        dataset_id TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
        user_id TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('viewer', 'editor')),
        granted_by TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (dataset_id, user_id)
    );
    CREATE INDEX idx_shares_user ON dataset_shares (user_id);
    """,
    # 3: upload size (for the storage quota) and a small per-user activity log (ids and event names only, never contents)
    """
    ALTER TABLE projects ADD COLUMN size_bytes INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE activity_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        actor_id TEXT,
        event_type TEXT NOT NULL,
        entity_type TEXT,
        entity_id TEXT
    );
    CREATE INDEX idx_activity_actor ON activity_events (actor_id, id DESC);
    """,
]


class Database:
    """One short-lived connection per operation: safe across the request threads and the analysis worker threads."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.migrate()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def migrate(self) -> None:
        with self._lock, self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            current = conn.execute("PRAGMA user_version").fetchone()[0]
            for i, sql in enumerate(MIGRATIONS[current:], start=current + 1):
                conn.executescript("BEGIN;" + sql + f"PRAGMA user_version = {i};COMMIT;")

    @property
    def version(self) -> int:
        with self.connect() as conn:
            return conn.execute("PRAGMA user_version").fetchone()[0]
