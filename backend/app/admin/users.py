"""User management for the super admin: directory, details, suspend / reactivate, role demotion and deletion with a grace period.

Safety rules enforced here (not in the UI):
  * you can never act on your own account, nor on the pinned super-admin account;
  * this module can NOT make anyone an administrator (only `python -m app.cli grant-admin` can, and only for the pinned email);
  * every change is written to the audit log BEFORE it is applied (a failed audit aborts it) and is guarded by the account's
    current state, so two clicks cannot race into an invalid state;
  * access is cut at once: the profile cache entry is dropped and the Supabase session is banned (best effort), while the
    profiles row (status != active) is what the backend and Row Level Security actually check on every request.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.api.context import AppContext
from app.auth.principal import Principal
from app.core.errors import EDAError, Forbidden, InvalidRequest

log = logging.getLogger("eda.admin.users")
DEFAULT_GRACE_DAYS = 30
SORTS = {"created_desc", "created_asc", "last_seen_desc", "email_asc", "storage_desc", "datasets_desc"}
STATES = {"active", "suspended", "pending_deletion"}
BAN_FOREVER = "876000h"  # ~100 years: Supabase has no permanent ban, this is how it is expressed


class NotFound(EDAError):
    status = 404
    code = "not_found"


class Conflict(EDAError):
    status = 409
    code = "conflict"


def list_users(ctx: AppContext, *, search: str | None, role: str | None, state: str | None, sort: str, limit: int, offset: int) -> dict[str, Any]:
    if role not in (None, "admin", "client"):
        raise InvalidRequest("Role must be admin or client")
    if state not in (None, *STATES):
        raise InvalidRequest("Status must be active, suspended or pending_deletion")
    if sort not in SORTS:
        raise InvalidRequest("Unknown sort order")
    res = ctx.rest.rpc("admin_users", {"p_search": (search or "").strip()[:100] or None, "p_role": role, "p_state": state, "p_sort": sort,
                                       "p_limit": limit, "p_offset": offset, "p_id": None}, service=True)
    return {"total": res["total"], "items": res["items"], "limit": limit, "offset": offset}


def get_user(ctx: AppContext, user_id: str) -> dict[str, Any]:
    res = ctx.rest.rpc("admin_users", {"p_search": None, "p_role": None, "p_state": None, "p_sort": "created_desc", "p_limit": 1, "p_offset": 0, "p_id": user_id}, service=True)
    if not res["items"]:
        raise NotFound("User not found")
    return res["items"][0]


def _grace_days(ctx: AppContext) -> int:
    return int(ctx.platform.get()["account_deletion_grace_days"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _guard_target(ctx: AppContext, actor: Principal, target: dict[str, Any], verb: str) -> None:
    if target["id"].lower() == actor.user_id.lower() or str(target["email"]).strip().lower() == ctx.settings.super_admin:
        raise Forbidden(f"You cannot {verb} your own account", "The super admin account is protected from these actions.", "Use another account if this user really must change.")


def _ban(ctx: AppContext, user_id: str, banned: bool) -> None:
    """Ends the person's ability to refresh their Supabase session. Best effort: the profiles status already blocks every API call."""
    try:
        ctx.rest.request("PUT", f"/auth/v1/admin/users/{user_id}", service=True, json={"ban_duration": BAN_FOREVER if banned else "none"})
    except Exception:
        log.warning("could not %s the auth session of %s", "ban" if banned else "unban", user_id)


def _apply(ctx: AppContext, user_id: str, require_status: str, values: dict[str, Any]) -> None:
    rows = ctx.rest.update("profiles", {"id": f"eq.{user_id}", "status": f"eq.{require_status}"}, values, service=True)
    if not rows:
        raise Conflict("The account changed while you were working", "Its status is no longer what this action expected.", "Reload the user and try again.")
    ctx.auth.invalidate(user_id)  # the very next request from this person is re-checked against the new status


def suspend(ctx: AppContext, actor: Principal, user_id: str, reason: str | None) -> dict[str, Any]:
    t = get_user(ctx, user_id)
    _guard_target(ctx, actor, t, "suspend")
    if t["state"] != "active":
        raise Conflict("This account is not active", f"It is currently {t['state'].replace('_', ' ')}.")
    reason = (reason or "").strip()[:300] or None
    ctx.audit.record(actor, "users.suspend", target_type="user", target_id=user_id, before={"status": "active"}, after={"status": "suspended"}, reason=reason)
    _apply(ctx, user_id, "active", {"status": "suspended", "suspended_at": _now().isoformat(), "suspended_reason": reason})
    _ban(ctx, user_id, True)
    return get_user(ctx, user_id)


def reactivate(ctx: AppContext, actor: Principal, user_id: str) -> dict[str, Any]:
    t = get_user(ctx, user_id)
    _guard_target(ctx, actor, t, "reactivate")
    if t["state"] == "pending_deletion":
        raise Conflict("This account is scheduled for deletion", "", "Cancel the deletion to restore it.")
    if t["state"] != "suspended":
        raise Conflict("This account is not suspended")
    ctx.audit.record(actor, "users.reactivate", target_type="user", target_id=user_id, before={"status": "suspended"}, after={"status": "active"})
    _apply(ctx, user_id, "suspended", {"status": "active", "suspended_at": None, "suspended_reason": None})
    _ban(ctx, user_id, False)
    return get_user(ctx, user_id)


def schedule_deletion(ctx: AppContext, actor: Principal, user_id: str, confirm_email: str) -> dict[str, Any]:
    t = get_user(ctx, user_id)
    _guard_target(ctx, actor, t, "delete")
    if (confirm_email or "").strip().lower() != str(t["email"]).strip().lower():
        raise InvalidRequest("Confirmation does not match", "Type the user's exact email address to confirm the deletion.")
    if t["state"] == "pending_deletion":
        raise Conflict("Deletion is already scheduled", f"The account will be purged on {t['deletion_scheduled_for']}.")
    days = _grace_days(ctx)
    now = _now()
    due = now + timedelta(days=days)
    ctx.audit.record(actor, "users.delete_schedule", target_type="user", target_id=user_id, before={"status": t["state"], "datasets": t["dataset_count"]},
                     after={"status": "pending_deletion", "purge_on": due.date().isoformat(), "grace_days": days})
    _apply(ctx, user_id, t["status"], {"status": "suspended", "suspended_at": t["suspended_at"] or now.isoformat(), "suspended_reason": "Account deletion scheduled",
                                        "deletion_requested_at": now.isoformat(), "deletion_scheduled_for": due.isoformat()})
    _ban(ctx, user_id, True)
    return get_user(ctx, user_id)


def cancel_deletion(ctx: AppContext, actor: Principal, user_id: str) -> dict[str, Any]:
    t = get_user(ctx, user_id)
    _guard_target(ctx, actor, t, "restore")
    if t["state"] != "pending_deletion":
        raise Conflict("No deletion is scheduled for this account")
    ctx.audit.record(actor, "users.delete_cancel", target_type="user", target_id=user_id, before={"status": "pending_deletion"}, after={"status": "active"})
    _apply(ctx, user_id, "suspended", {"status": "active", "suspended_at": None, "suspended_reason": None, "deletion_requested_at": None, "deletion_scheduled_for": None})
    _ban(ctx, user_id, False)
    return get_user(ctx, user_id)


def change_role(ctx: AppContext, actor: Principal, user_id: str, role: str) -> dict[str, Any]:
    """Demotion only. Administrator access is never granted through the API (nor through the browser, nor at registration)."""
    if role == "admin":
        raise Forbidden("Administrator access cannot be granted here", "It is assigned only through the command line, and only to the designated super admin account (SUPER_ADMIN_EMAIL).")
    if role != "client":
        raise InvalidRequest("Role must be client")
    t = get_user(ctx, user_id)
    _guard_target(ctx, actor, t, "change the role of")
    if t["role"] != "admin":
        raise Conflict("This account is already a client")
    ctx.audit.record(actor, "users.role_change", target_type="user", target_id=user_id, before={"role": "admin"}, after={"role": "client"})
    rows = ctx.rest.update("profiles", {"id": f"eq.{user_id}", "role": "eq.admin"}, {"role": "client"}, service=True)
    if not rows:
        raise Conflict("The account changed while you were working", "", "Reload the user and try again.")
    ctx.auth.invalidate(user_id)
    return get_user(ctx, user_id)


_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def valid_id(user_id: str) -> str:
    if not _UUID.match(user_id or ""):
        raise NotFound("User not found")  # a malformed id is simply "no such user"
    return user_id.lower()
