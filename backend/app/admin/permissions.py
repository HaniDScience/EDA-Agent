"""Admin > Roles & permissions: a READ-ONLY matrix built from the code that enforces access.

Where each part comes from (the page repeats this):
  * WHO MAY CALL WHAT  is read off the real route table: every route's dependency tree is walked and the `@authz` tag on the dependency
    that enforces access (current_user, the dataset gateway's viewer/editor/owner dependencies, require_super_admin) decides the
    requirement. Change a route's dependency and the matrix changes. Routes that carry no tag are shown as public, and a route that is not
    in the catalogue below is listed as "uncatalogued" (the test-suite fails on that), so nothing can be silently left out.
  * THE LABELS (names, resources, explanatory notes) are written here by hand. They describe; they decide nothing.
  * CONDITIONS from feature switches are found by reading each route handler's source for `ctx.feature("<switch>", ...)`.
  * DATABASE PERMISSIONS (row-level security, column grants, function execute rights) are read from the LIVE database through
    `admin_permissions_introspect()` and compared with what the design requires. A difference is shown as a mismatch.
  * Things the backend cannot see (Supabase Auth settings, storage bucket privacy) are listed as external, with how to verify them.
The test-suite additionally sends a real request for every cataloguedroute as every role and compares the answer with this matrix.
There is no write path: this module only reads.
"""
from __future__ import annotations

import inspect
import re
import time
from datetime import datetime, timezone
from typing import Any

from fastapi.routing import APIRoute

from app.api.context import AppContext
from app.auth.policy import DATASET_RANK

ROLES: list[dict[str, str]] = [
    {"key": "super_admin", "label": "Super Admin", "scope": "platform", "short": "Super Admin",
     "description": "The one account whose e-mail equals SUPER_ADMIN_EMAIL and whose profile has role = admin. Role and status are read fresh from the database on every admin call, never from the token."},
    {"key": "admin", "label": "Regular Admin", "scope": "platform", "short": "Regular Admin",
     "description": "An account whose profile says role = admin but which is not the pinned account. It gets nothing extra: the admin panel does not exist for it (404), it has no access to other people's datasets, and it has no direct database read access. This role should not exist while SUPER_ADMIN_EMAIL is set; it can only appear if the pinned address is changed or a role is edited directly in the database."},
    {"key": "client", "label": "Client", "scope": "platform", "short": "Client",
     "description": "Every ordinary, active account (role = client). Can upload and manage its own datasets and open datasets shared with it."},
    {"key": "owner", "label": "Dataset owner", "scope": "dataset", "short": "Owner",
     "description": "The account that uploaded a dataset. Applies to that one dataset only. Rank 3."},
    {"key": "editor", "label": "Dataset editor", "scope": "dataset", "short": "Editor",
     "description": "A collaborator the owner shared the dataset with at editor level. That one dataset only. Rank 2."},
    {"key": "viewer", "label": "Dataset viewer", "scope": "dataset", "short": "Viewer",
     "description": "A collaborator with viewer level (read-only), or anyone opening the public demo dataset. That one dataset only. Rank 1."},
    {"key": "anonymous", "label": "Signed out", "scope": "visitor", "short": "Signed out",
     "description": "A visitor with no account. Included so public endpoints are visible as such."},
]

# group, key, label, resource, action, routes, extras.  Extras: layer, notes, db_evidence, declared (rule not tied to a route of its own)
G_PUBLIC, G_ACCOUNT, G_DATASET, G_SHARING, G_ADMIN_USERS, G_ADMIN_DATA, G_ADMIN_PLATFORM, G_NOT = (
    "Public", "Your account", "Datasets (per dataset)", "Sharing (per dataset)", "Admin: users", "Admin: datasets and storage", "Admin: platform", "Not available through the app")


def _c(group, key, label, resource, action, routes=(), **extra):
    return {"group": group, "key": key, "label": label, "resource": resource, "action": action, "routes": [tuple(r) for r in routes], **extra}


CATALOG: list[dict[str, Any]] = [
    _c(G_PUBLIC, "public_info", "Read service status, public settings and the methodology", "Platform", "read",
       [("GET", "/api/health"), ("GET", "/api/config"), ("GET", "/api/methodology")],
       notes="The public settings include only what the sign-in page needs (which sign-in methods are on, maintenance banner). No account data."),
    _c(G_PUBLIC, "demo", "Open the shared read-only demo dataset", "Demo dataset", "read",
       [("POST", "/api/datasets/demo")], notes="Anonymous visitors get viewer access to the demo only. It is read-only, shared and holds no private data."),
    _c(G_ACCOUNT, "me", "See your own profile and role", "Own account", "read", [("GET", "/api/me")]),
    _c(G_ACCOUNT, "presence", "Report that you are online (heartbeat)", "Own account", "update", [("POST", "/api/presence/heartbeat")]),
    _c(G_ACCOUNT, "my_projects", "List your own and shared-with-you datasets, and your dashboard", "Own datasets", "read",
       [("GET", "/api/projects"), ("GET", "/api/dashboard")], notes="Computed only from datasets you own or that were shared with you."),
    _c(G_ACCOUNT, "upload", "Upload a dataset (you become its owner)", "New dataset", "create", [("POST", "/api/datasets")],
       notes="Also limited by the platform's maximum file size and your storage quota (individual, otherwise the platform default)."),
    _c(G_DATASET, "ds_status", "See a dataset's analysis status", "Dataset", "read", [("GET", "/api/datasets/{ds_id}/status")]),
    _c(G_DATASET, "ds_open", "Open a dataset / project record", "Dataset", "read", [("GET", "/api/projects/{project_id}"), ("POST", "/api/projects/{project_id}/open")]),
    _c(G_DATASET, "ds_view", "View analysis, charts, tables and explanations", "Dataset", "read",
       [("POST", "/api/datasets/{ds_id}/analysis"), ("POST", "/api/datasets/{ds_id}/distribution"), ("POST", "/api/datasets/{ds_id}/categorical"),
        ("POST", "/api/datasets/{ds_id}/relationship"), ("POST", "/api/datasets/{ds_id}/correlation"), ("POST", "/api/datasets/{ds_id}/outliers/rows"),
        ("POST", "/api/datasets/{ds_id}/anomalies"), ("POST", "/api/datasets/{ds_id}/timeseries"), ("GET", "/api/datasets/{ds_id}/filter-options"),
        ("POST", "/api/datasets/{ds_id}/records"), ("GET", "/api/datasets/{ds_id}/assistant/suggestions"), ("POST", "/api/datasets/{ds_id}/explain")],
       notes="Viewers see the saved analysis. The analysis sample size and anomaly parameters can only be changed by an editor or owner (see the next row)."),
    _c(G_DATASET, "ds_tune", "Change the analysis sample size or anomaly parameters", "Dataset", "update", [], declared="editor",
       notes="A rule inside the analysis handlers rather than a route of its own: a viewer asking for a non-default sample size or anomaly parameters gets 403."),
    _c(G_DATASET, "ds_ai", "Ask the AI Analyst about the dataset", "Dataset", "execute", [("POST", "/api/datasets/{ds_id}/assistant")]),
    _c(G_DATASET, "ds_report", "Export a report (HTML, PDF or Markdown)", "Dataset", "read", [("POST", "/api/datasets/{ds_id}/report")]),
    _c(G_DATASET, "ds_delete", "Delete the dataset and its files", "Dataset", "delete", [("DELETE", "/api/datasets/{ds_id}"), ("DELETE", "/api/projects/{project_id}")]),

    _c(G_SHARING, "share_invite", "Invite a collaborator (as viewer or editor)", "Dataset sharing", "create", [], layer="database", unavailable_in_app=True,
       db_evidence=[("share_invitations", "invitations_insert")], allowed_roles=["owner"],
       notes="Only the database rule exists today (owner only, not to yourself, pending status). The app has no screen or endpoint for it yet (planned: sharing phase)."),
    _c(G_SHARING, "share_accept", "Accept or decline an invitation", "Dataset sharing", "update", [], layer="database", unavailable_in_app=True,
       db_evidence=[("share_invitations", "invitations_select")], allowed_roles=[], who_note="Any signed-in user whose VERIFIED e-mail matches the invitation (database function; not a dataset role).",
       notes="Done by database functions accept_invitation / decline_invitation. No screen in the app yet."),
    _c(G_SHARING, "share_manage", "Change or remove a collaborator's access", "Dataset sharing", "update", [], layer="database", unavailable_in_app=True,
       db_evidence=[("dataset_shares", "shares_update"), ("dataset_shares", "shares_delete")], allowed_roles=["owner"],
       notes="Owner can change a collaborator's level or remove them. A collaborator may remove only their own share (leave the dataset). No screen in the app yet."),
    _c(G_SHARING, "ds_rename", "Rename the dataset", "Dataset", "update", [], layer="database", unavailable_in_app=True,
       db_evidence=[("datasets", "datasets_update")], allowed_roles=["owner", "editor"],
       notes="Only the database allows it (name column only). The app has no rename feature."),

    _c(G_ADMIN_USERS, "au_view", "View users and their details", "Users", "read", [("GET", "/api/admin/users"), ("GET", "/api/admin/users/{user_id}")], notes="Account facts only (e-mail, status, counts, sizes). Never dataset contents."),
    _c(G_ADMIN_USERS, "au_suspend", "Suspend or reactivate an account", "Users", "update", [("POST", "/api/admin/users/{user_id}/suspend"), ("POST", "/api/admin/users/{user_id}/reactivate")],
       notes="Not on your own account or the pinned account. Audited before it happens."),
    _c(G_ADMIN_USERS, "au_delete", "Schedule or cancel account deletion", "Users", "delete", [("POST", "/api/admin/users/{user_id}/delete"), ("POST", "/api/admin/users/{user_id}/cancel-deletion")],
       notes="Needs the user's e-mail typed as confirmation, then a grace period; the purge is a command-line job. Not on your own or the pinned account."),
    _c(G_ADMIN_USERS, "au_demote", "Demote an administrator to client", "Users", "update", [("POST", "/api/admin/users/{user_id}/role")],
       notes="Demotion only. Asking for role=admin is refused (403): promotion exists only on the command line."),
    _c(G_ADMIN_DATA, "ad_view", "Browse every dataset's metadata (not its contents)", "All datasets", "read", [("GET", "/api/admin/datasets"), ("GET", "/api/admin/datasets/{dataset_id}")],
       notes="Name, owner, size, rows, columns, status, share counts. There is no code path that reads the stored file, analysis or load report."),
    _c(G_ADMIN_DATA, "ad_delete", "Delete any dataset", "All datasets", "delete", [("DELETE", "/api/admin/datasets/{dataset_id}")], notes="Needs the dataset name typed as confirmation. Audited first."),
    _c(G_ADMIN_DATA, "as_view", "View platform storage usage and limits", "Storage", "read",
       [("GET", "/api/admin/storage/overview"), ("GET", "/api/admin/storage/users"), ("GET", "/api/admin/storage/users/{user_id}")]),
    _c(G_ADMIN_DATA, "as_quota", "Set a user's quota or the platform default quota", "Storage", "update", [("PUT", "/api/admin/storage/users/{user_id}/quota"), ("PUT", "/api/admin/storage/default-quota")], notes="Audited with previous and new values."),
    _c(G_ADMIN_PLATFORM, "ap_overview", "View the platform overview and audit log", "Platform", "read", [("GET", "/api/admin/overview"), ("GET", "/api/admin/health"), ("GET", "/api/admin/audit")]),
    _c(G_ADMIN_PLATFORM, "ap_settings_view", "View platform settings", "Settings", "read", [("GET", "/api/admin/settings")]),
    _c(G_ADMIN_PLATFORM, "ap_settings_edit", "Change platform settings (registration, Google, limits, maintenance, AI, ...)", "Settings", "update", [("PATCH", "/api/admin/settings")],
       notes="Validated, audited with previous and new values before it is applied."),
    _c(G_ADMIN_PLATFORM, "ap_monitor", "View monitoring and the error log", "Monitoring", "read",
       [("GET", "/api/admin/monitoring/summary"), ("GET", "/api/admin/monitoring/errors")], notes="Reading the error log is audited (at most once per 5 minutes)."),
    _c(G_ADMIN_PLATFORM, "ap_clear_log", "Clear the instance error log", "Monitoring", "delete", [("POST", "/api/admin/monitoring/errors/clear")], notes="Audited first, with the entry count."),
    _c(G_ADMIN_PLATFORM, "ap_permissions", "View this roles and permissions matrix", "Permissions", "read", [("GET", "/api/admin/permissions")], notes="Read-only. There is no endpoint that changes a permission."),

    _c(G_NOT, "promote_admin", "Make an account an administrator", "Users", "update", [], layer="cli", unavailable=True,
       notes="Command line only (`python -m app.cli set-role`), with the service key, and only for the pinned SUPER_ADMIN_EMAIL address. The API refuses it, the browser has no such control, and users cannot write their own role (column grants)."),
    _c(G_NOT, "edit_permissions", "Edit roles, permissions or this matrix", "Permissions", "update", [], layer="none", unavailable=True,
       notes="By design there is no permission editor. The rules are in code and database policies and change only through a reviewed release or migration."),
    _c(G_NOT, "admin_read_contents", "Read another user's dataset contents as an administrator", "Dataset", "read", [], layer="none", unavailable=True,
       notes="Not possible, for any administrator. Dataset routes answer 404 to anyone without a dataset role."),
]

FEATURE_RE = re.compile(r"ctx\.feature\(\s*[\"']([a-z_]+)[\"']\s*,\s*[\"']([^\"']+)[\"']")
FEATURE_LABELS = {"ai_analyst_enabled": "AI Analyst switch", "report_export_enabled": "Report export switch", "demo_enabled": "Demo dataset switch"}
STRENGTH = {"public": 0, "optional": 1, "signed_in": 2, "dataset": 3, "super_admin": 4}

# Conditions that apply to EVERY signed-in request (applied by ctx.admit / the authentication step), listed once rather than per row.
ACCOUNT_CONDITIONS = [
    {"key": "suspended", "label": "Suspended, scheduled-for-deletion or removed accounts", "effect": "Every API call is refused with 403 (account_suspended) from the next request; the Supabase session is also banned so it cannot be refreshed. The database treats such an account as having no dataset role.",
     "enforced_by": ["backend (authentication)", "database (current_user_active in every dataset policy)", "Supabase Auth (session ban)"], "setting": None},
    {"key": "maintenance", "label": "Maintenance mode", "effect": "Every signed-in request except the Super Admin's gets 503 (maintenance). Public info endpoints stay up so the sign-in page can show the notice.",
     "enforced_by": ["backend (ctx.admit)"], "setting": "maintenance_mode"},
    {"key": "google", "label": "Google sign-in switched off", "effect": "Sessions that were started with Google get 403 (google_disabled). New Google accounts are refused by the signup trigger. The Super Admin is exempt.",
     "enforced_by": ["backend (ctx.admit, from the token's amr claim)", "database (signup trigger)"], "setting": "google_auth_enabled"},
    {"key": "registration", "label": "Registration closed", "effect": "New accounts are refused by the database signup trigger, whatever the browser does. Existing accounts are unaffected.",
     "enforced_by": ["database (signup trigger)"], "setting": "registration_enabled"},
]

RESTRICTIONS = [
    {"key": "pinned", "title": "One pinned Super Admin", "text": "Admin access is not a role you can be given through the app. /api/admin opens only for the single account whose e-mail equals SUPER_ADMIN_EMAIL and whose profile says role = admin, in supabase mode. Everyone else, including other administrators, gets 404; signed-out callers get 401. If SUPER_ADMIN_EMAIL is empty the panel is disabled for everybody.",
     "enforced_by": ["backend"]},
    {"key": "cli_only", "title": "Administrator promotion is command-line only", "text": "There is no API call or screen that grants admin. The role-change endpoint can only demote and answers 403 to role=admin. The command-line tool refuses any address other than the pinned one. Users cannot update their own role or status: the database grants them an UPDATE on full_name only. Signup always creates a client.",
     "enforced_by": ["backend", "command line", "database (column grants, signup trigger)"]},
    {"key": "protected", "title": "The pinned account and your own account are protected", "text": "Suspending, scheduling deletion of, or changing the role of your own account or the pinned account is refused, so the one account that can undo mistakes cannot be removed by itself.",
     "enforced_by": ["backend"]},
    {"key": "no_contents", "title": "Administrators cannot read dataset contents", "text": "Datasets are reachable only through the dataset gateway, which looks up your role on that dataset (owner, editor or viewer) in the authoritative store and answers 404, not 403, when you have none, so ids cannot be probed. Administrators get no exception. Admin > Datasets shows metadata only.",
     "enforced_by": ["backend (AccessGateway)", "database (dataset_role in policies)"]},
    {"key": "dataset_roles", "title": "Dataset roles apply to one dataset only", "text": "Owner, editor and viewer are not platform roles. A user can be owner of one dataset, editor of another and viewer of a third. Viewers are read-only; editors can also change analysis settings and use the AI Analyst; only owners delete. Sharing is not creatable from the app yet, so today only owners (and the demo's viewers) exist in practice.",
     "enforced_by": ["backend (AccessGateway)", "database (row-level security)"]},
    {"key": "self_service", "title": "Users cannot grant themselves privileges", "text": "Platform role and status live in profiles and are writable by the backend only. Shares can only be created by accepting an invitation, and invitations only by the dataset owner. The browser never sees the service-role key.",
     "enforced_by": ["database (grants, policies)", "backend"]},
    {"key": "audit", "title": "Administrative changes are audited first", "text": "Every admin action that changes something is written to the audit log before it is applied; if the audit write fails the action is refused. Reading the error log is audited too (throttled).",
     "enforced_by": ["backend"]},
    {"key": "local", "title": "Local mode has no accounts", "text": "With AUTH_MODE=local there is a single built-in user who owns everything on that machine, and the admin panel does not exist (404 for all). The matrix describes supabase mode.",
     "enforced_by": ["backend"]},
    {"key": "docs", "title": "API documentation is public only in development", "text": "The interactive API docs list every route, including admin ones. They are served only when APP_ENV is not production.",
     "enforced_by": ["backend"]},
]

EXTERNAL = [
    {"key": "auth_settings", "title": "Sign-in rules in Supabase Auth", "text": "Password strength, e-mail confirmation, session length, rate limits, the Google provider credentials and redirect URLs are configured in the Supabase dashboard. The backend verifies each token's signature, issuer and audience, then reads role and status from the database; it cannot see or change these settings.",
     "verify": "Supabase dashboard > Authentication; see SUPABASE_VERIFICATION.md"},
    {"key": "bucket", "title": "Private storage bucket", "text": "Uploaded files are stored in a private Supabase Storage bucket and read only by the backend with the service key. Whether the bucket is private is a dashboard setting the backend cannot confirm.",
     "verify": "Supabase dashboard > Storage: the bucket must not be public; see SUPABASE_VERIFICATION.md"},
    {"key": "service_key", "title": "Service-role key secrecy", "text": "The service-role key lives only in the backend's environment (Render). Nothing in the browser build contains it.",
     "verify": "Check the Render environment and the deployed bundle; see SUPABASE_VERIFICATION.md"},
]


def _walk_tags(dependant) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for d in dependant.dependencies:
        t = getattr(d.call, "__authz__", None)
        if t:
            out.append(t)
        out += _walk_tags(d)
    return out


def _requirement(route: APIRoute) -> dict[str, Any]:
    tags = _walk_tags(route.dependant) or [{"kind": "public", "need": None}]
    top = max(tags, key=lambda t: (STRENGTH[t["kind"]], DATASET_RANK.get(t["need"] or "", 0)))
    return {"kind": top["kind"], "need": top["need"]}


def _features(route: APIRoute) -> list[str]:
    try:
        return sorted({m.group(1) for m in FEATURE_RE.finditer(inspect.getsource(route.endpoint))})
    except (OSError, TypeError):
        return []


def route_table(ctx: AppContext) -> dict[tuple[str, str], dict[str, Any]]:
    table: dict[tuple[str, str], dict[str, Any]] = {}
    for router in ctx.routers or []:
        for r in router.routes:
            if not isinstance(r, APIRoute):
                continue
            for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
                table[(m, r.path)] = {"requires": _requirement(r), "features": _features(r), "handler": r.endpoint.__name__}
    return table


def verdict(requires: dict[str, Any], role: str, *, conditional: bool, declared: str | None = None, allowed_roles: list[str] | None = None, unavailable: bool = False) -> dict[str, Any]:
    """yes | no | conditional | na for one role and one requirement. `na` = the role does not apply to this kind of permission."""
    if unavailable:
        return {"state": "no", "why": "Not possible through the app"}
    kind, need = requires["kind"], requires.get("need")
    platform, dataset = role in ("super_admin", "admin", "client"), role in ("owner", "editor", "viewer")
    if declared:  # a rule on a dataset operation with no route of its own
        if dataset:
            return {"state": "yes" if DATASET_RANK[role] >= DATASET_RANK[declared] else "no", "why": f"Needs {declared} or higher"}
        return {"state": "na", "why": "Decided by the dataset role"} if platform else {"state": "no", "why": "Sign in first"}
    if allowed_roles is not None:
        if dataset:
            return {"state": "yes" if role in allowed_roles else "no", "why": "Database rule only"}
        return {"state": "na", "why": "Not a platform permission"}
    if kind == "public":
        return {"state": "yes", "why": "No sign-in needed"}
    if kind == "optional":
        return {"state": "conditional" if conditional else "yes", "why": "Open to everyone"} if role != "anonymous" or True else {}
    if kind == "signed_in":
        if role == "anonymous":
            return {"state": "no", "why": "Needs an account"}
        if platform:
            return {"state": "conditional" if conditional else "yes", "why": "Any active account"}
        return {"state": "na", "why": "Not tied to a dataset"}
    if kind == "dataset":
        if role == "anonymous":
            return {"state": "no", "why": "Needs a dataset role"}
        if platform:
            return {"state": "no", "why": "A platform role gives no dataset access; only a dataset role does"}
        ok = DATASET_RANK[role] >= DATASET_RANK[need or "viewer"]
        return {"state": ("conditional" if conditional else "yes") if ok else "no", "why": f"Needs {need} or higher"}
    if kind == "super_admin":
        if role == "super_admin":
            return {"state": "yes", "why": "The pinned account"}
        if platform:
            return {"state": "no", "why": "404: the panel does not exist for this account"}
        return {"state": "na", "why": "Platform permission"} if dataset else {"state": "no", "why": "Needs sign-in (401)"}
    return {"state": "no", "why": ""}


def build(ctx: AppContext) -> dict[str, Any]:
    table = route_table(ctx)
    claimed: set[tuple[str, str]] = set()
    caps: list[dict[str, Any]] = []
    for c in CATALOG:
        found = []
        for key in c["routes"]:
            claimed.add(key)
            info = table.get(key)
            found.append({"method": key[0], "path": key[1], **(info or {"requires": None, "features": [], "missing": True})})
        feats = sorted({f for r in found for f in r.get("features", [])})
        req = None
        if found and not any(r.get("missing") for r in found):
            req = max((r["requires"] for r in found), key=lambda t: (STRENGTH[t["kind"]], DATASET_RANK.get(t["need"] or "", 0)))
        conds = [{"switch": f, "label": FEATURE_LABELS.get(f, f)} for f in feats]
        if c["key"] == "demo":
            conds = conds or [{"switch": "demo_enabled", "label": FEATURE_LABELS["demo_enabled"]}]
        if c["key"] == "upload":
            conds += [{"switch": None, "label": "Platform maximum file size"}, {"switch": None, "label": "Storage quota (individual, else platform default)"}]
        unavailable = bool(c.get("unavailable"))
        if req is None:
            req = {"kind": "none", "need": None}
        who = {r["key"]: verdict(req, r["key"], conditional=bool(conds), declared=c.get("declared"), allowed_roles=c.get("allowed_roles"), unavailable=unavailable) for r in ROLES}
        if c.get("who_note"):
            who["client"] = {"state": "conditional", "why": c["who_note"]}
        layer = c.get("layer") or ("backend" if found or c.get("declared") else "none")
        status = ("unavailable" if unavailable else "external" if c.get("unavailable_in_app") else "conditional" if conds else "enforced")
        scope = ("dataset" if req["kind"] == "dataset" or c.get("declared") or c.get("allowed_roles") is not None else "platform" if req["kind"] in ("super_admin", "signed_in") else "public" if req["kind"] in ("public", "optional") else "none")
        caps.append({"key": c["key"], "group": c["group"], "label": c["label"], "resource": c["resource"], "action": c["action"], "scope": scope, "layer": layer, "status": status,
                     "requires": req, "min_dataset_role": req.get("need") or c.get("declared") or (min(c["allowed_roles"], key=lambda r: DATASET_RANK[r]) if c.get("allowed_roles") else None),
                     "conditions": conds, "notes": c.get("notes", ""), "routes": found, "db_evidence": [{"table": t, "policy": p} for t, p in c.get("db_evidence", [])], "who": who})
    uncatalogued = sorted(f"{m} {p}" for (m, p) in table if (m, p) not in claimed)
    return {"roles": ROLES, "capabilities": caps, "uncatalogued_routes": uncatalogued, "account_conditions": ACCOUNT_CONDITIONS, "restrictions": RESTRICTIONS, "external": EXTERNAL,
            "route_count": len(table)}


# ------------------------------------------------------------------------------------------------------------ the live database
def _priv(t: dict[str, Any], role: str, p: str) -> dict[str, Any]:
    return (t.get("privileges", {}).get(role, {}) or {}).get(p, {"scope": "none"})


def database_checks(intro: dict[str, Any]) -> list[dict[str, Any]]:
    """What the design requires of the database, compared with what it reports. Each result is pass | fail with the observed fact."""
    tables = {t["table"]: t for t in intro.get("tables", [])}
    funcs = {f["name"]: f for f in intro.get("functions", [])}
    checks: list[dict[str, Any]] = []

    def add(key, label, ok, observed):
        checks.append({"key": key, "label": label, "status": "pass" if ok else "fail", "observed": observed})

    no_rls = sorted(n for n, t in tables.items() if not t.get("rls_enabled"))
    add("rls_all", "Row-level security is on for every table", not no_rls, "off for: " + ", ".join(no_rls) if no_rls else f"on for all {len(tables)} tables")
    anon = sorted(n for n, t in tables.items() if any(_priv(t, "anon", p)["scope"] != "none" for p in ("select", "insert", "update", "delete")))
    add("anon_none", "Signed-out database access has no table privileges", not anon, "anon can reach: " + ", ".join(anon) if anon else "none")
    pr = tables.get("profiles", {})
    upd = _priv(pr, "authenticated", "update")
    add("profile_columns", "Users can change only their own name on their profile (not role, status, quota or e-mail)", upd.get("scope") == "columns" and upd.get("columns") == ["full_name"], f"update: {upd.get('scope')}" + (f" {upd.get('columns')}" if upd.get("columns") else ""))
    add("profile_no_write", "Users cannot create or delete profiles", all(_priv(pr, "authenticated", p)["scope"] == "none" for p in ("insert", "delete")), "insert/delete: " + "/".join(_priv(pr, "authenticated", p)["scope"] for p in ("insert", "delete")))
    sel = [p for p in pr.get("policies", []) if p["command"] in ("SELECT", "ALL")]
    own = len(sel) == 1 and "is_admin" not in (sel[0].get("using") or "") and "auth.uid()" in (sel[0].get("using") or "")
    add("profile_read_own", "A user can read only their own profile (administrators get no extra read access)", own, "; ".join(f"{p['name']}: {p.get('using')}" for p in sel) or "no select policy")
    ps = tables.get("platform_settings", {})
    add("settings_readonly", "Users cannot change platform settings", all(_priv(ps, "authenticated", p)["scope"] == "none" for p in ("insert", "update", "delete")), "insert/update/delete: " + "/".join(_priv(ps, "authenticated", p)["scope"] for p in ("insert", "update", "delete")))
    ae = tables.get("activity_events", {})
    add("audit_append_only", "Users cannot write or erase activity / audit records", all(_priv(ae, "authenticated", p)["scope"] == "none" for p in ("insert", "update", "delete")), "insert/update/delete: " + "/".join(_priv(ae, "authenticated", p)["scope"] for p in ("insert", "update", "delete")))
    sh = tables.get("dataset_shares", {})
    add("shares_no_insert", "Shares cannot be inserted directly (only by accepting an invitation)", _priv(sh, "authenticated", "insert")["scope"] == "none" and not any(p["command"] == "INSERT" for p in sh.get("policies", [])), "insert: " + _priv(sh, "authenticated", "insert")["scope"])
    admin_fn = sorted(n for n, f in funcs.items() if n.startswith("admin_") and (f["anon_can_execute"] or f["authenticated_can_execute"]))
    add("admin_functions", "Admin database functions are not callable with a user's token", not admin_fn, "callable by users: " + ", ".join(admin_fn) if admin_fn else "service role only")
    anon_fn = sorted(n for n, f in funcs.items() if f["anon_can_execute"])
    add("anon_functions", "No database function is callable while signed out", not anon_fn, "callable signed out: " + ", ".join(anon_fn) if anon_fn else "none")
    return checks


def database(ctx: AppContext, matrix: dict[str, Any]) -> dict[str, Any]:
    try:
        intro = ctx.rest.rpc("admin_permissions_introspect", {}, service=True)
    except Exception as exc:  # the matrix still works; this section says why it is empty
        return {"available": False, "error": type(exc).__name__, "checks": [], "tables": []}
    pol = {(t["table"], p["name"]) for t in intro.get("tables", []) for p in t.get("policies", [])}
    for cap in matrix["capabilities"]:
        for ev in cap["db_evidence"]:
            ev["present"] = (ev["table"], ev["policy"]) in pol
    tables = [{"table": t["table"], "rls_enabled": t["rls_enabled"], "policies": [{"name": p["name"], "command": p["command"], "using": p.get("using"), "check": p.get("check")} for p in t["policies"]],
               "authenticated": {k: v for k, v in (t.get("privileges", {}).get("authenticated") or {}).items()}} for t in intro.get("tables", [])]
    return {"available": True, "checks": database_checks(intro), "tables": tables}


def admins_census(ctx: AppContext) -> dict[str, Any]:
    """Real accounts that hold role=admin right now, and whether they are all the pinned one."""
    try:
        rows = ctx.rest.select("profiles", {"select": "id,email,status", "role": "eq.admin"}, service=True)
    except Exception as exc:
        return {"available": False, "error": type(exc).__name__}
    pinned = ctx.settings.super_admin
    others = [{"id": r["id"], "email": r["email"], "status": r.get("status")} for r in rows if str(r.get("email", "")).strip().lower() != pinned]
    return {"available": True, "admin_accounts": len(rows), "pinned_configured": bool(pinned), "pinned_present": len(rows) - len(others) >= 1, "other_admins": others}


def view(ctx: AppContext) -> dict[str, Any]:
    m = build(ctx)
    return {**m, "generated_at": datetime.now(timezone.utc).isoformat(), "read_only": True, "docs_public": bool(ctx.docs_enabled),
            "derived_from": {"routes": m["route_count"], "source": "the running route table and dependency tags; live database catalogs"},
            "database": database(ctx, m), "admins": admins_census(ctx), "super_admin_configured": bool(ctx.settings.super_admin)}
