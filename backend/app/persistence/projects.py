"""Project metadata repository (SQLite). Parametrised SQL only."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.persistence.db import Database

STATUSES = {"analyzing", "ready", "failed", "interrupted"}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class ProjectRecord:
    id: str
    name: str
    status: str
    rows: int
    columns: int
    created_at: str
    analysis_version: int
    analyzed_at: str | None = None
    sample_size: int | None = None
    load_report: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] | None = None
    owner_id: str = "local-user"
    size_bytes: int = 0

    def to_api(self, role: str = "owner") -> dict[str, Any]:
        warnings = self.load_report.get("warnings") if isinstance(self.load_report, dict) else None
        return {"id": self.id, "name": self.name, "status": self.status, "rows": self.rows, "columns": self.columns,
                "created_at": self.created_at, "analyzed_at": self.analyzed_at, "analysis_version": self.analysis_version,
                "error": self.error, "warnings": len(warnings) if isinstance(warnings, list) else 0, "role": role,
                "size_bytes": self.size_bytes}


def _row(r: Any) -> ProjectRecord:
    return ProjectRecord(
        id=r["id"], name=r["name"], status=r["status"], rows=r["rows"], columns=r["columns"], created_at=r["created_at"],
        analysis_version=r["analysis_version"], analyzed_at=r["analyzed_at"], sample_size=r["sample_size"],
        load_report=json.loads(r["load_report"] or "{}"), error=json.loads(r["error"]) if r["error"] else None, owner_id=r["owner_id"], size_bytes=r["size_bytes"])


class ProjectRepository:
    def __init__(self, db: Database):
        self.db = db

    def create(self, rec: ProjectRecord) -> None:
        with self.db.connect() as c:
            c.execute(
                "INSERT INTO projects (id, name, status, rows, columns, created_at, analyzed_at, analysis_version, sample_size, load_report, error, owner_id, size_bytes) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (rec.id, rec.name, rec.status, rec.rows, rec.columns, rec.created_at, rec.analyzed_at, rec.analysis_version, rec.sample_size,
                 json.dumps(rec.load_report, default=str), json.dumps(rec.error) if rec.error else None, rec.owner_id, rec.size_bytes))

    def get(self, project_id: str) -> ProjectRecord | None:
        with self.db.connect() as c:
            r = c.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return _row(r) if r else None

    def list(self, owner_id: str) -> list[ProjectRecord]:
        """The owner's own projects, newest first. There is deliberately no way to list everybody's."""
        with self.db.connect() as c:
            rows = c.execute("SELECT * FROM projects WHERE owner_id = ? ORDER BY created_at DESC, rowid DESC", (owner_id,)).fetchall()
        return [_row(r) for r in rows]

    def list_shared_with(self, user_id: str) -> list[tuple[ProjectRecord, str]]:
        """Projects shared with this user, with the role they were given."""
        with self.db.connect() as c:
            rows = c.execute("SELECT p.*, s.role AS share_role FROM projects p JOIN dataset_shares s ON s.dataset_id = p.id "
                             "WHERE s.user_id = ? ORDER BY p.created_at DESC, p.rowid DESC", (user_id,)).fetchall()
        return [(_row(r), r["share_role"]) for r in rows]

    def role_for(self, user_id: str, project_id: str) -> tuple[str, str] | None:
        """(role, owner_id) of this user on this project, or None when they have no access at all. The single source of truth."""
        with self.db.connect() as c:
            r = c.execute("SELECT owner_id FROM projects WHERE id = ?", (project_id,)).fetchone()
            if r is None:
                return None
            if r["owner_id"] == user_id:
                return "owner", r["owner_id"]
            s = c.execute("SELECT role FROM dataset_shares WHERE dataset_id = ? AND user_id = ?", (project_id, user_id)).fetchone()
            return (s["role"], r["owner_id"]) if s else None

    def add_share(self, project_id: str, user_id: str, role: str, granted_by: str | None = None) -> None:
        with self.db.connect() as c:
            c.execute("INSERT INTO dataset_shares (dataset_id, user_id, role, granted_by, created_at) VALUES (?, ?, ?, ?, ?) "
                      "ON CONFLICT (dataset_id, user_id) DO UPDATE SET role = excluded.role, granted_by = excluded.granted_by",
                      (project_id, user_id, role, granted_by, utcnow()))

    def remove_share(self, project_id: str, user_id: str) -> bool:
        with self.db.connect() as c:
            return c.execute("DELETE FROM dataset_shares WHERE dataset_id = ? AND user_id = ?", (project_id, user_id)).rowcount > 0

    def reassign_owner(self, old_owner: str, new_owner: str) -> int:
        """Used by the one-off import that moves local projects onto a real account."""
        with self.db.connect() as c:
            return c.execute("UPDATE projects SET owner_id = ? WHERE owner_id = ?", (new_owner, old_owner)).rowcount

    def usage(self, owner_id: str) -> tuple[int, int]:
        """(number of datasets, bytes uploaded) for one owner: what the quota is measured against."""
        with self.db.connect() as c:
            r = c.execute("SELECT COUNT(*) AS n, COALESCE(SUM(size_bytes), 0) AS b FROM projects WHERE owner_id = ?", (owner_id,)).fetchone()
        return int(r["n"]), int(r["b"])

    def count_ready(self, owner_id: str) -> int:
        with self.db.connect() as c:
            return int(c.execute("SELECT COUNT(*) FROM projects WHERE owner_id = ? AND status = 'ready'", (owner_id,)).fetchone()[0])

    def ids(self) -> set[str]:
        with self.db.connect() as c:
            return {r["id"] for r in c.execute("SELECT id FROM projects")}

    def set_analyzing(self, project_id: str) -> None:
        with self.db.connect() as c:
            c.execute("UPDATE projects SET status = 'analyzing', error = NULL WHERE id = ?", (project_id,))

    def mark_ready(self, project_id: str, analysis_version: int, sample_size: int | None) -> None:
        with self.db.connect() as c:
            c.execute("UPDATE projects SET status = 'ready', analyzed_at = ?, analysis_version = ?, sample_size = ?, error = NULL WHERE id = ?",
                      (utcnow(), analysis_version, sample_size, project_id))

    def mark_failed(self, project_id: str, error: dict[str, Any]) -> None:
        with self.db.connect() as c:
            c.execute("UPDATE projects SET status = 'failed', error = ? WHERE id = ?", (json.dumps(error), project_id))

    def mark_interrupted(self) -> int:
        """Analyses that were running when the previous process stopped can never finish on their own."""
        with self.db.connect() as c:
            return c.execute("UPDATE projects SET status = 'interrupted' WHERE status = 'analyzing'").rowcount

    def delete(self, project_id: str) -> bool:
        with self.db.connect() as c:
            return c.execute("DELETE FROM projects WHERE id = ?", (project_id,)).rowcount > 0
