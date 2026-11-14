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

    def to_api(self) -> dict[str, Any]:
        warnings = self.load_report.get("warnings") if isinstance(self.load_report, dict) else None
        return {"id": self.id, "name": self.name, "status": self.status, "rows": self.rows, "columns": self.columns,
                "created_at": self.created_at, "analyzed_at": self.analyzed_at, "analysis_version": self.analysis_version,
                "error": self.error, "warnings": len(warnings) if isinstance(warnings, list) else 0}


def _row(r: Any) -> ProjectRecord:
    return ProjectRecord(
        id=r["id"], name=r["name"], status=r["status"], rows=r["rows"], columns=r["columns"], created_at=r["created_at"],
        analysis_version=r["analysis_version"], analyzed_at=r["analyzed_at"], sample_size=r["sample_size"],
        load_report=json.loads(r["load_report"] or "{}"), error=json.loads(r["error"]) if r["error"] else None)


class ProjectRepository:
    def __init__(self, db: Database):
        self.db = db

    def create(self, rec: ProjectRecord) -> None:
        with self.db.connect() as c:
            c.execute(
                "INSERT INTO projects (id, name, status, rows, columns, created_at, analyzed_at, analysis_version, sample_size, load_report, error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (rec.id, rec.name, rec.status, rec.rows, rec.columns, rec.created_at, rec.analyzed_at, rec.analysis_version, rec.sample_size,
                 json.dumps(rec.load_report, default=str), json.dumps(rec.error) if rec.error else None))

    def get(self, project_id: str) -> ProjectRecord | None:
        with self.db.connect() as c:
            r = c.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return _row(r) if r else None

    def list(self) -> list[ProjectRecord]:
        """Newest first."""
        with self.db.connect() as c:
            rows = c.execute("SELECT * FROM projects ORDER BY created_at DESC, rowid DESC").fetchall()
        return [_row(r) for r in rows]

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
