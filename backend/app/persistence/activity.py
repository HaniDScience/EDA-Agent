"""Per-user activity log. Records WHAT happened (event name + ids), never dataset contents, file names, tokens or passwords."""
from __future__ import annotations

from typing import Any, Protocol

from app.persistence.db import Database
from app.persistence.projects import utcnow


class ActivityLog(Protocol):
    def record(self, actor_id: str | None, event_type: str, entity_type: str | None = None, entity_id: str | None = None) -> None: ...
    def recent(self, actor_id: str, limit: int = 10) -> list[dict[str, Any]]: ...


class LocalActivityLog:
    def __init__(self, db: Database):
        self.db = db

    def record(self, actor_id, event_type, entity_type=None, entity_id=None) -> None:
        with self.db.connect() as c:
            c.execute("INSERT INTO activity_events (created_at, actor_id, event_type, entity_type, entity_id) VALUES (?, ?, ?, ?, ?)",
                      (utcnow(), actor_id, event_type[:64], (entity_type or None) and entity_type[:32], (entity_id or None) and entity_id[:128]))

    def recent(self, actor_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            rows = c.execute("SELECT created_at, event_type, entity_type, entity_id FROM activity_events WHERE actor_id = ? ORDER BY id DESC LIMIT ?",
                             (actor_id, int(limit))).fetchall()
        return [dict(r) for r in rows]


class SupabaseActivityLog:
    """Writes with the service role (the table has no insert grant for end users); reads are always filtered to the actor."""

    def __init__(self, rest):
        self.rest = rest

    def record(self, actor_id, event_type, entity_type=None, entity_id=None) -> None:
        try:
            self.rest.insert("activity_events", {"actor_id": actor_id, "event_type": event_type[:64], "entity_type": entity_type, "entity_id": entity_id}, service=True)
        except Exception:  # an audit write must never break the user's action
            import logging
            logging.getLogger("eda.activity").warning("could not record %s", event_type)

    def recent(self, actor_id: str, limit: int = 10) -> list[dict[str, Any]]:
        rows = self.rest.select("activity_events", {"select": "created_at,event_type,entity_type,entity_id", "actor_id": f"eq.{actor_id}",
                                                    "order": "id.desc", "limit": str(int(limit))}, service=True)
        return rows
