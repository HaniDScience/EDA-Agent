"""Audit trail of administrator actions, stored in `activity_events` (append-only in the database) with event_type 'admin.*'.

Rules:
  * An audited action is written BEFORE it is carried out, and a failed audit write aborts the action (fail closed).
  * Only ids, event names and small before/after values are stored. Passwords, tokens, keys and dataset contents never are:
    sensitive-looking keys are redacted and long strings truncated.
"""
from __future__ import annotations

import json
import re
from typing import Any

from app.auth.principal import Principal
from app.supabase.rest import SupabaseError, SupabaseRest

_SECRET = re.compile(r"pass|token|secret|key|authorization|cookie|credential", re.I)
_MAX_META_BYTES = 3500


def clean(value: Any, depth: int = 0) -> Any:
    """Make a before/after value safe to persist."""
    if depth > 3:
        return "…"
    if isinstance(value, dict):
        return {str(k)[:48]: ("[redacted]" if _SECRET.search(str(k)) else clean(v, depth + 1)) for k, v in list(value.items())[:30]}
    if isinstance(value, (list, tuple)):
        return [clean(v, depth + 1) for v in list(value)[:30]]
    if isinstance(value, str):
        return value[:200]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:200]


class AuditLog:
    def __init__(self, rest: SupabaseRest):
        self.rest = rest

    def record(self, actor: Principal, action: str, *, target_type: str | None = None, target_id: str | None = None,
               before: Any = None, after: Any = None, reason: str | None = None) -> None:
        """Raises (and so aborts the caller's action) if the entry cannot be stored."""
        meta: dict[str, Any] = {}
        if before is not None:
            meta["before"] = clean(before)
        if after is not None:
            meta["after"] = clean(after)
        if reason:
            meta["reason"] = reason[:300]
        if len(json.dumps(meta)) > _MAX_META_BYTES:
            meta = {"note": "details omitted (too large)"}
        self.rest.insert("activity_events", {"actor_id": actor.user_id, "event_type": f"admin.{action}"[:64], "entity_type": target_type, "entity_id": (target_id or None) and target_id[:128],
                                             "metadata": meta}, service=True)

    def list(self, *, limit: int = 50, offset: int = 0, actor_id: str | None = None, action: str | None = None, target_type: str | None = None,
             target_id: str | None = None, since: str | None = None, until: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"select": "id,created_at,actor_id,event_type,entity_type,entity_id,metadata", "event_type": "like.admin.*",
                                  "order": "id.desc", "limit": str(limit + 1), "offset": str(offset)}
        if actor_id:
            params["actor_id"] = f"eq.{actor_id}"
        if action:
            params["event_type"] = f"like.admin.{action}*"
        if target_type:
            params["entity_type"] = f"eq.{target_type}"
        if target_id:
            params["entity_id"] = f"eq.{target_id}"
        # (PostgREST needs repeated keys for a range on one column, so the range is sent as a list of tuples)
        extra = [("created_at", f"gte.{since}")] if since else []
        extra += [("created_at", f"lt.{until}")] if until else []
        rows = self.rest.request("GET", "/rest/v1/activity_events", service=True, params=[*params.items(), *extra]) or []
        more = len(rows) > limit
        rows = rows[:limit]
        ids = sorted({r["actor_id"] for r in rows if r.get("actor_id")})
        who: dict[str, str] = {}
        if ids:
            who = {p["id"]: p["email"] for p in self.rest.select("profiles", {"select": "id,email", "id": f"in.({','.join(ids)})"}, service=True)}
        items = [{"id": r["id"], "at": r["created_at"], "action": r["event_type"].removeprefix("admin."), "actor": {"id": r.get("actor_id"), "email": who.get(r.get("actor_id") or "")},
                  "target": {"type": r.get("entity_type"), "id": r.get("entity_id")}, "details": r.get("metadata") or {}} for r in rows]
        return {"items": items, "has_more": more, "offset": offset, "limit": limit}
