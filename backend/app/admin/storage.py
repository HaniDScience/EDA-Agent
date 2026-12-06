"""Storage management for the super admin: platform totals, per-user usage and quotas, the default quota, and every change audited.

What "storage used" means: the size of each uploaded file (datasets.size_bytes). It is what quotas are checked against, it is
released the moment a dataset is deleted, and it never needs the files to be read. It is NOT the byte count the provider bills
(stored copies are compressed and an analysis bundle is kept next to each dataset); that figure is only visible in the provider's
own dashboard, which is why the declared provider capacity is shown separately and labelled as declared, not measured.

Every quota change is written to the audit log BEFORE it is applied (a failed audit aborts it) with the previous and new values.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.admin.users import Conflict, NotFound
from app.api.context import AppContext
from app.auth.principal import Principal
from app.core.errors import InvalidRequest
from app.projects.quota import MAX_QUOTA_MB, MB

USAGE_FILTERS = {"at_limit", "near_limit", "custom", "unlimited", "empty"}
STATES = {"active", "suspended", "pending_deletion"}
SORTS = {"used_desc", "percent_desc", "email_asc", "quota_desc"}


def _need_db(ctx: AppContext) -> None:
    if not ctx.settings.use_supabase_storage or ctx.rest is None:
        raise Conflict("Storage management needs Supabase storage", "Projects are stored on this server's disk (PROJECT_STORAGE=local), not in the platform database.")


def _mb(value: int | None, what: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > MAX_QUOTA_MB:
        raise InvalidRequest(f"{what} must be a whole number of MB between 0 and {MAX_QUOTA_MB:,}")
    return value


def overview(ctx: AppContext) -> dict[str, Any]:
    _need_db(ctx)
    o = ctx.rest.rpc("admin_storage_overview", {"p_days": 30}, service=True)
    cap = max(0, ctx.settings.provider_storage_capacity_mb) * MB
    consuming, total = o["users_consuming"], o["users_total"]
    allocated = o["allocated_bytes"]
    return {
        "usage": {"used_bytes": o["used_bytes"], "dataset_count": o["dataset_count"], "users_total": total, "users_consuming": consuming,
                  "average_per_consuming_user_bytes": round(o["used_bytes"] / consuming) if consuming else 0,
                  "average_per_user_bytes": round(o["used_bytes"] / total) if total else 0},
        "quotas": {"default_quota_bytes": o["default_quota_bytes"], "users_with_individual_quota": o["users_with_individual_quota"], "users_unlimited": o["users_unlimited"],
                   "allocated_bytes": allocated, "users_at_limit": o["users_at_limit"], "users_near_limit": o["users_near_limit"]},
        "limits": {
            "configured": {"default_quota_bytes": o["default_quota_bytes"], "max_upload_bytes": ctx.settings.max_upload_mb * MB,
                           "note": "Set by you. Enforced by this server on every upload."},
            "provider": {"declared_capacity_bytes": cap or None, "measured": False,
                         "over_allocated": bool(cap and (allocated > cap or o["users_unlimited"] > 0)),
                         "note": "Supabase does not report your plan's capacity to this app. This is the figure you declared in PROVIDER_STORAGE_CAPACITY_MB (empty if you have not), not a measurement. Check the real figure in your Supabase dashboard."},
        },
        "growth": o["by_day"],
        "basis": "Storage is counted as the uploaded file size of each dataset, which is what quotas are checked against. Growth shows datasets that exist today, by upload date; deleted datasets are not counted.",
    }


def list_users(ctx: AppContext, *, search: str | None, state: str | None, usage: str | None, sort: str, limit: int, offset: int) -> dict[str, Any]:
    _need_db(ctx)
    if state not in (None, *STATES):
        raise InvalidRequest("Unknown account status")
    if usage not in (None, *USAGE_FILTERS):
        raise InvalidRequest("Unknown usage filter")
    if sort not in SORTS:
        raise InvalidRequest("Unknown sort order")
    r = ctx.rest.rpc("admin_storage_users", {"p_search": (search or "").strip()[:100] or None, "p_state": state, "p_usage": usage, "p_sort": sort,
                                             "p_limit": limit, "p_offset": offset, "p_id": None}, service=True)
    return {"total": r["total"], "total_used_bytes": r["total_used_bytes"], "items": r["items"], "limit": limit, "offset": offset}


def get_user(ctx: AppContext, user_id: str) -> dict[str, Any]:
    _need_db(ctx)
    r = ctx.rest.rpc("admin_storage_users", {"p_search": None, "p_state": None, "p_usage": None, "p_sort": "used_desc", "p_limit": 1, "p_offset": 0, "p_id": user_id}, service=True)
    if not r["items"]:
        raise NotFound("User not found")
    return r["items"][0]


def _snapshot(u: dict[str, Any]) -> dict[str, Any]:
    return {"individual_quota_bytes": u["individual_quota_bytes"], "effective_quota_bytes": u["effective_quota_bytes"], "used_bytes": u["used_bytes"]}


def set_user_quota(ctx: AppContext, actor: Principal, user_id: str, quota_mb: int | None, reason: str | None) -> dict[str, Any]:
    """quota_mb=None removes the individual quota (the platform default applies again); 0 turns uploads off for that user.
    Lowering a quota below what the user already stores never deletes anything: it only blocks further uploads until they are under it."""
    _need_db(ctx)
    quota_mb = _mb(quota_mb, "The quota")
    before = get_user(ctx, user_id)
    new_individual = None if quota_mb is None else quota_mb * MB
    default = ctx.rest.rpc("admin_storage_overview", {"p_days": 7}, service=True)["default_quota_bytes"]
    after = {"individual_quota_bytes": new_individual, "effective_quota_bytes": new_individual if new_individual is not None else default, "used_bytes": before["used_bytes"]}
    ctx.audit.record(actor, "storage.quota_set", target_type="user", target_id=user_id, before=_snapshot(before), after=after, reason=(reason or "").strip()[:300] or None)
    rows = ctx.rest.update("profiles", {"id": f"eq.{user_id}", "status": "neq.deleted"}, {"storage_quota_bytes": new_individual}, service=True)
    if not rows:
        raise NotFound("User not found", "The account was removed just now.")
    updated = get_user(ctx, user_id)
    eff = updated["effective_quota_bytes"]
    return {**updated, "over_quota": bool(eff is not None and updated["used_bytes"] > eff)}


def set_default_quota(ctx: AppContext, actor: Principal, quota_mb: int, reason: str | None) -> dict[str, Any]:
    """The default applies to every user without an individual quota (new accounts and existing ones alike). 0 = no limit."""
    _need_db(ctx)
    quota_mb = _mb(quota_mb, "The default quota")
    assert quota_mb is not None
    rows = ctx.rest.select("platform_settings", {"select": "default_storage_quota_mb", "id": "eq.1", "limit": "1"}, service=True)
    if not rows:
        raise Conflict("Platform settings are missing", "Apply migration 0001 (it creates the single settings row).")
    prev = int(rows[0]["default_storage_quota_mb"])
    ctx.audit.record(actor, "storage.default_quota_set", target_type="platform_settings", target_id="1", reason=(reason or "").strip()[:300] or None,
                     before={"default_quota_bytes": prev * MB or None}, after={"default_quota_bytes": quota_mb * MB or None})
    ctx.rest.update("platform_settings", {"id": "eq.1"}, {"default_storage_quota_mb": quota_mb, "updated_by": actor.user_id, "updated_at": datetime.now(timezone.utc).isoformat()}, service=True)
    ctx.platform.invalidate()
    return overview(ctx)
