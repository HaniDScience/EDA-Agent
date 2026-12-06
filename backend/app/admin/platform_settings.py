"""Platform settings for the super admin: read the single settings row, change it with validation, and audit every change.

Every setting listed under SETTINGS is enforced by the backend (or by the database for sign-ups); the page also lists, separately,
what needs configuration with an external provider (Supabase / the AI vendor / the server environment) and what is stored but not
enforced yet. Nothing here pretends a switch does something it does not.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from app.admin.users import Conflict
from app.api.context import AppContext
from app.auth.principal import Principal
from app.core.errors import InvalidRequest
from app.core.platform import COLUMNS
from app.projects.quota import MAX_QUOTA_MB

BOOLS = ("registration_enabled", "google_auth_enabled", "maintenance_mode", "ai_analyst_enabled", "report_export_enabled", "demo_enabled")
MESSAGE_MAX = 500
ONLINE_MIN, ONLINE_MAX = 120, 86400     # the app sends a heartbeat about once a minute, so a shorter window could never show anyone online
GRACE_MIN, GRACE_MAX = 1, 365
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

# key -> (group, label, how it is enforced)
SETTINGS: dict[str, tuple[str, str, str]] = {
    "registration_enabled": ("Access", "New registrations", "Enforced by the database: the sign-up trigger refuses new accounts while it is off. The sign-in page also hides the sign-up form."),
    "google_auth_enabled": ("Access", "Google sign-in", "New Google accounts are refused by the database trigger; Google sessions of existing users are refused by the backend (the super admin is exempt); the sign-in page hides the Google button."),
    "maintenance_mode": ("Availability", "Maintenance mode", "Enforced by the backend on every user request (503 with your message). The super admin is exempt so you can always turn it off."),
    "maintenance_message": ("Availability", "Maintenance message", "Shown to everyone while maintenance mode is on."),
    "max_upload_mb": ("Limits", "Largest upload (MB)", "Enforced by the backend while a file is received. Cannot exceed the server's MAX_UPLOAD_MB ceiling."),
    "default_storage_quota_mb": ("Limits", "Default storage quota (MB)", "Enforced on every upload for all users without an individual quota, existing users included. 0 = no limit."),
    "account_deletion_grace_days": ("Accounts", "Account deletion grace period (days)", "Applies to deletions scheduled from now on; deletions already scheduled keep their date."),
    "online_timeout_seconds": ("Accounts", "Online-user window (seconds)", "A user counts as online if the app reported activity within this window. Drives the admin overview."),
    "ai_analyst_enabled": ("Features", "AI Analyst", "When off the assistant is refused by the backend and reports and page explanations use the built-in rule-based text instead of the external AI."),
    "report_export_enabled": ("Features", "Report export", "When off, the report endpoint is refused for everyone."),
    "demo_enabled": ("Features", "Public demo dataset", "When off, the demo is refused for signed-out visitors and signed-in users."),
}


def _need_db(ctx: AppContext) -> None:
    if not ctx.platform.stored:
        raise Conflict("Platform settings need Supabase accounts", "Settings are stored in the platform database (AUTH_MODE=supabase with a service-role key).")


def _external(ctx: AppContext) -> list[dict[str, Any]]:
    s, p = ctx.settings, ctx.provider
    ai_ok = bool(getattr(p, "available", False))
    return [
        {"key": "ai_provider", "label": "AI provider", "state": "configured" if ai_ok else "not configured",
         "detail": f"{p.name} · {p.model}" if ai_ok else "No API key is set, so the AI Analyst answers with the built-in rule-based engine.",
         "where": "Server environment: ANTHROPIC_API_KEY or OPENAI_API_KEY (and LLM_PROVIDER). Needs a restart."},
        {"key": "max_upload_ceiling", "label": "Upload ceiling", "state": "server", "detail": f"{s.max_upload_mb} MB",
         "where": "Server environment: MAX_UPLOAD_MB. The upload limit above can be lowered freely but never raised past this. Needs a restart."},
        {"key": "google_provider", "label": "Google sign-in credentials", "state": "external", "detail": "Not visible to this app.",
         "where": "Supabase dashboard > Authentication > Providers > Google (client ID and secret). The switch above only allows or refuses Google sign-ins."},
        {"key": "session_lifetime", "label": "Session length and inactivity timeout", "state": "external", "detail": "Not visible to this app.",
         "where": "Supabase dashboard > Authentication > Sessions (JWT expiry, time-box, inactivity). Not settable from here."},
        {"key": "email_delivery", "label": "Confirmation and reset emails", "state": "external", "detail": "Not visible to this app.",
         "where": "Supabase dashboard > Authentication > Emails / SMTP."},
        {"key": "provider_capacity", "label": "Storage capacity of your plan", "state": "server", "detail": f"{s.provider_storage_capacity_mb} MB declared" if s.provider_storage_capacity_mb else "not declared",
         "where": "Server environment: PROVIDER_STORAGE_CAPACITY_MB (declared by you, not measured)."},
    ]


def view(ctx: AppContext, changed: list[str] | None = None) -> dict[str, Any]:
    _need_db(ctx)
    row = ctx.platform.row()
    if row is None:
        raise Conflict("Platform settings are missing", "Apply migration 0001 (it creates the single settings row) and 0009.")
    ceiling = ctx.settings.max_upload_mb
    updated_by = None
    if row.get("updated_by"):
        who = ctx.rest.select("profiles", {"select": "email", "id": f"eq.{row['updated_by']}", "limit": "1"}, service=True)
        updated_by = who[0]["email"] if who else None
    return {
        "values": {k: row[k] for k in COLUMNS},
        "effective": {"max_upload_mb": min(int(row["max_upload_mb"]), ceiling)},
        "bounds": {"max_upload_mb": [1, ceiling], "default_storage_quota_mb": [0, MAX_QUOTA_MB], "online_timeout_seconds": [ONLINE_MIN, ONLINE_MAX],
                   "account_deletion_grace_days": [GRACE_MIN, GRACE_MAX], "maintenance_message": [1, MESSAGE_MAX]},
        "definitions": [{"key": k, "group": g, "label": lab, "how": how} for k, (g, lab, how) in SETTINGS.items()],
        "external": _external(ctx),
        "not_enforced": [{"key": "activity_log_retention_days", "label": "Activity log retention (days)", "note": "Stored but not enforced yet: no clean-up job exists. It is not editable here until one does."}],
        "updated_at": row.get("updated_at"), "updated_by": updated_by, "changed": changed or [],
        "notes": ["Changes apply immediately in this server process and within a few seconds on any other instance; no restart is needed."]}


def _validate(ctx: AppContext, patch: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in patch.items():
        if k in BOOLS:
            if not isinstance(v, bool):
                raise InvalidRequest(f"{SETTINGS[k][1]} must be on or off")
            out[k] = v
        elif k == "maintenance_message":
            m = _CTRL.sub("", str(v)).strip()
            if not (1 <= len(m) <= MESSAGE_MAX):
                raise InvalidRequest(f"The maintenance message must be 1 to {MESSAGE_MAX} characters")
            out[k] = m
        else:
            lo, hi = {"max_upload_mb": (1, ctx.settings.max_upload_mb), "default_storage_quota_mb": (0, MAX_QUOTA_MB),
                      "online_timeout_seconds": (ONLINE_MIN, ONLINE_MAX), "account_deletion_grace_days": (GRACE_MIN, GRACE_MAX)}[k]
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                hint = " To allow more, raise MAX_UPLOAD_MB on the server and restart it." if k == "max_upload_mb" and v is not None and isinstance(v, int) and v > hi else ""
                raise InvalidRequest(f"{SETTINGS[k][1]} must be a whole number from {lo:,} to {hi:,}", hint.strip())
            out[k] = v
    return out


def update(ctx: AppContext, actor: Principal, patch: dict[str, Any], reason: str | None) -> dict[str, Any]:
    """Apply a partial change. Audited BEFORE it is applied (a failed audit write aborts it) with the previous and new values of
    exactly the settings that change. Sending the current value again is a no-op and writes nothing."""
    _need_db(ctx)
    if not patch:
        raise InvalidRequest("Nothing to change", "Send at least one setting.")
    wanted = _validate(ctx, patch)
    row = ctx.platform.row()
    if row is None:
        raise Conflict("Platform settings are missing", "Apply migration 0001 and 0009.")
    changes = {k: v for k, v in wanted.items() if row.get(k) != v}
    if not changes:
        return view(ctx)
    ctx.audit.record(actor, "settings.update", target_type="platform_settings", target_id="1", reason=(reason or "").strip()[:300] or None,
                     before={k: row.get(k) for k in changes}, after=changes)
    rows = ctx.rest.update("platform_settings", {"id": "eq.1"}, {**changes, "updated_by": actor.user_id, "updated_at": datetime.now(timezone.utc).isoformat()}, service=True)
    if not rows:
        raise Conflict("Platform settings are missing", "Apply migration 0001 and 0009.")
    ctx.platform.invalidate()
    return view(ctx, sorted(changes))
