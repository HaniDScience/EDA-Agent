"""Stage 3: user management. The backend runs for real; Supabase is an in-process fake whose `admin_users` function mirrors the SQL
(the SQL itself is tested on a real Postgres in tests/pg)."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.admin import users as um
from app.auth.service import AuthService
from app.main import create_app
from fake_supabase import SERVICE, FakeSupabase
from test_auth import ISS, JWK, JwtVerifier, make_settings, token

PINNED = "boss@example.com"
NOW = lambda: datetime.now(timezone.utc)


class LiveProfiles:
    """The auth layer's profile source, reading the same rows the admin endpoints change (as Postgres does in production)."""
    def __init__(self, fake):
        self.fake = fake

    def fetch(self, uid, jwt):
        r = next((r for r in self.fake.tables["profiles"] if r["id"] == uid), None)
        return {k: r.get(k) for k in ("id", "email", "full_name", "role", "status")} if r else None


def users_rpc(fake):
    def run(a):
        rows = []
        for p in fake.tables["profiles"]:
            if p["status"] == "deleted" or (a["p_id"] and p["id"] != a["p_id"]):
                continue
            state = "pending_deletion" if p["status"] == "suspended" and p.get("deletion_scheduled_for") else ("suspended" if p["status"] == "suspended" else "active")
            q = (a["p_search"] or "").lower()
            if q and q not in p["email"].lower() and q not in (p.get("full_name") or "").lower():
                continue
            if a["p_role"] and p["role"] != a["p_role"] or a["p_state"] and state != a["p_state"]:
                continue
            ds = [d for d in fake.tables["datasets"] if d["owner_id"] == p["id"]]
            rows.append({**{k: p.get(k) for k in ("id", "email", "full_name", "role", "status", "created_at", "last_seen_at", "last_meaningful_at", "suspended_at", "suspended_reason",
                                                   "deletion_requested_at", "deletion_scheduled_for", "storage_quota_bytes")},
                         "state": state, "dataset_count": len(ds), "storage_bytes": sum(d.get("size_bytes", 0) for d in ds), "shared_with_me": 0})
        keys = {"email_asc": ("email", False), "created_asc": ("created_at", False), "created_desc": ("created_at", True)}
        k, rev = keys.get(a["p_sort"], ("created_at", True))
        rows.sort(key=lambda r: str(r[k]), reverse=rev)
        return {"total": len(rows), "items": rows[a["p_offset"]: a["p_offset"] + a["p_limit"]]}
    return run


class Env:
    pass


def build(tmp_path):
    e = Env()
    e.fake = FakeSupabase()
    e.fake.rpc["admin_users"] = users_rpc(e.fake)
    s = make_settings(tmp_path, supabase_service_role_key=SERVICE, super_admin_email=PINNED)
    e.app = create_app(s, AuthService(s, JwtVerifier(ISS, "authenticated", key_provider=lambda: {"keys": [JWK]}), LiveProfiles(e.fake)), rest=e.fake.rest)
    e.ctx, e.c, e.ids = e.app.state.ctx, TestClient(e.app), {}
    seed = (("boss", PINNED, "admin"), ("second", "second@example.com", "admin"), ("alice", "alice@example.com", "client"), ("bob", "bob@example.com", "client"), ("carol", "carol.smith@example.com", "client"))
    for i, (n, em, role) in enumerate(seed):
        e.ids[n] = str(uuid.uuid4())
        e.fake.tables["profiles"].append({"id": e.ids[n], "email": em, "full_name": n.title() + " Test", "role": role, "status": "active", "created_at": f"2026-01-0{i + 1}T00:00:00Z",
                                          "last_seen_at": None, "suspended_at": None, "suspended_reason": None, "deletion_scheduled_for": None, "deletion_requested_at": None})
    e.fake.tables["datasets"] += [{"id": "d1", "owner_id": e.ids["alice"], "name": "secret-salaries.csv", "size_bytes": 700, "status": "ready"},
                                  {"id": "d2", "owner_id": e.ids["alice"], "name": "other.csv", "size_bytes": 300, "status": "ready"}]
    e.h = lambda n: {"Authorization": "Bearer " + token(e.ids[n])}
    e.row = lambda n: next(r for r in e.fake.tables["profiles"] if r["id"] == e.ids[n])
    e.audit = lambda: [r for r in e.fake.tables["activity_events"] if r["event_type"].startswith("admin.users.")]
    e.post = lambda path, body=None, who="boss": e.c.post(f"/api/admin/users/{path}", json=body or {}, headers=e.h(who))
    return e


@pytest.fixture
def E(tmp_path):
    return build(tmp_path)


# ------------------------------------------------------------------------------------------------------ directory
def test_directory_lists_filters_searches_sorts_and_pages(E):
    get = lambda q="": E.c.get("/api/admin/users?" + q, headers=E.h("boss")).json()
    assert get()["total"] == 5
    assert [u["email"] for u in get("search=alice")["items"]] == ["alice@example.com"]
    assert [u["email"] for u in get("search=smith")["items"]] == ["carol.smith@example.com"]       # matches the name or the email
    assert get("role=admin")["total"] == 2 and get("role=client")["total"] == 3
    E.row("bob").update(status="suspended")
    assert [u["email"] for u in get("status=suspended")["items"]] == ["bob@example.com"] and get("status=active")["total"] == 4
    assert [u["email"] for u in get("sort=email_asc&limit=2")["items"]] == ["alice@example.com", "bob@example.com"]
    assert [u["email"] for u in get("sort=email_asc&limit=2&offset=4")["items"]] == ["second@example.com"]
    a = next(u for u in get()["items"] if u["email"] == "alice@example.com")
    assert a["dataset_count"] == 2 and a["storage_bytes"] == 1000


@pytest.mark.parametrize("q", ["role=superuser", "status=deleted", "sort=password", "limit=0", "limit=101", "offset=-1"])
def test_directory_rejects_bad_filters(E, q):
    assert E.c.get("/api/admin/users?" + q, headers=E.h("boss")).status_code in {400, 422}


def test_detail_shows_metadata_and_counts_but_never_dataset_names_or_contents(E):
    r = E.c.get(f"/api/admin/users/{E.ids['alice']}", headers=E.h("boss"))
    d = r.json()
    assert r.status_code == 200 and d["email"] == "alice@example.com" and d["dataset_count"] == 2 and d["storage_bytes"] == 1000 and d["created_at"] and d["state"] == "active"
    assert "secret-salaries" not in r.text and "other.csv" not in r.text
    assert E.c.get(f"/api/admin/users/{uuid.uuid4()}", headers=E.h("boss")).status_code == 404
    assert E.c.get("/api/admin/users/not-a-uuid", headers=E.h("boss")).status_code == 404


# ------------------------------------------------------------------------------------------------------ suspend / reactivate
def test_suspend_records_reason_audit_and_bans_the_session(E):
    r = E.post(f"{E.ids['alice']}/suspend", {"reason": "spam uploads"})
    assert r.status_code == 200 and r.json()["state"] == "suspended" and r.json()["suspended_reason"] == "spam uploads"
    assert E.row("alice")["status"] == "suspended" and E.row("alice")["suspended_at"]
    [a] = E.audit()
    assert a["event_type"] == "admin.users.suspend" and a["actor_id"] == E.ids["boss"] and a["entity_id"] == E.ids["alice"]
    assert a["metadata"] == {"before": {"status": "active"}, "after": {"status": "suspended"}, "reason": "spam uploads"}
    assert E.fake.bans[E.ids["alice"]] == um.BAN_FOREVER


def test_suspension_takes_effect_on_the_very_next_request_even_with_a_warm_cache(E):
    assert E.c.get("/api/me", headers=E.h("alice")).status_code == 200          # warms the profile cache
    assert E.c.get("/api/projects", headers=E.h("alice")).status_code == 200
    assert E.post(f"{E.ids['alice']}/suspend").status_code == 200
    for path in ("/api/me", "/api/projects", "/api/dashboard"):
        r = E.c.get(path, headers=E.h("alice"))
        assert r.status_code == 403 and r.json()["error"]["code"] == "account_suspended", path
    assert E.c.get("/api/me", headers=E.h("bob")).status_code == 200            # nobody else is affected


def test_reactivate_restores_access_and_lifts_the_ban(E):
    E.post(f"{E.ids['alice']}/suspend", {"reason": "x"})
    r = E.post(f"{E.ids['alice']}/reactivate")
    assert r.status_code == 200 and r.json()["state"] == "active" and r.json()["suspended_reason"] is None
    assert E.c.get("/api/me", headers=E.h("alice")).status_code == 200 and E.fake.bans[E.ids["alice"]] == "none"
    assert [a["event_type"] for a in E.audit()] == ["admin.users.suspend", "admin.users.reactivate"]


def test_state_machine_conflicts(E):
    assert E.post(f"{E.ids['alice']}/reactivate").status_code == 409            # not suspended
    E.post(f"{E.ids['alice']}/suspend")
    assert E.post(f"{E.ids['alice']}/suspend").status_code == 409               # already suspended
    assert len(E.audit()) == 1                                                  # refused actions are not logged as done


def test_you_cannot_suspend_delete_restore_or_demote_yourself(E):
    me = E.ids["boss"]
    for path, body in ((f"{me}/suspend", {}), (f"{me}/delete", {"confirm_email": PINNED}), (f"{me}/reactivate", {}), (f"{me}/cancel-deletion", {}), (f"{me}/role", {"role": "client"})):
        r = E.post(path, body)
        assert r.status_code == 403, path
    assert E.row("boss")["status"] == "active" and E.row("boss")["role"] == "admin" and E.audit() == []


def test_a_failed_audit_write_aborts_the_action(E, monkeypatch):
    monkeypatch.setattr(E.ctx.audit, "record", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("audit down")))
    r = TestClient(E.app, raise_server_exceptions=False).post(f"/api/admin/users/{E.ids['alice']}/suspend", json={}, headers=E.h("boss"))
    assert r.status_code == 500 and E.row("alice")["status"] == "active" and E.fake.bans == {}


def test_a_concurrent_change_is_detected_not_overwritten(E, monkeypatch):
    stale = um.get_user(E.ctx, E.ids["alice"])                                   # the admin's screen says "active"...
    E.row("alice").update(status="suspended", deletion_scheduled_for="2099-01-01T00:00:00Z")   # ...but someone else just scheduled deletion
    monkeypatch.setattr(um, "get_user", lambda *a, **k: stale)
    assert E.post(f"{E.ids['alice']}/suspend").status_code == 409
    assert E.row("alice")["deletion_scheduled_for"] == "2099-01-01T00:00:00Z"


# ------------------------------------------------------------------------------------------------------ deletion
def test_deletion_needs_the_exact_email_and_changes_nothing_otherwise(E):
    for bad in ("", "alice", "bob@example.com", "ALICE@example.com.evil"):
        assert E.post(f"{E.ids['alice']}/delete", {"confirm_email": bad}).status_code == 422
    assert E.post(f"{E.ids['alice']}/delete", {}).status_code == 422
    assert E.row("alice")["status"] == "active" and E.audit() == [] and E.fake.bans == {}


def test_deletion_schedules_a_thirty_day_purge_and_cuts_access_at_once(E):
    assert E.c.get("/api/me", headers=E.h("alice")).status_code == 200
    r = E.post(f"{E.ids['alice']}/delete", {"confirm_email": " Alice@Example.com "})     # case/space-insensitive confirmation
    d = r.json()
    assert r.status_code == 200 and d["state"] == "pending_deletion" and d["status"] == "suspended"
    due = datetime.fromisoformat(d["deletion_scheduled_for"].replace("Z", "+00:00"))
    assert timedelta(days=29, hours=23) < due - NOW() < timedelta(days=30, hours=1)
    assert E.c.get("/api/me", headers=E.h("alice")).status_code == 403
    assert E.fake.bans[E.ids["alice"]] == um.BAN_FOREVER
    [a] = E.audit()
    assert a["event_type"] == "admin.users.delete_schedule" and a["metadata"]["after"]["grace_days"] == 30 and a["metadata"]["before"]["datasets"] == 2
    assert "alice@example.com" not in str(a), "audit entries must not retain the email address"
    assert len(E.fake.tables["datasets"]) == 2, "nothing is purged during the grace period"
    assert E.post(f"{E.ids['alice']}/delete", {"confirm_email": "alice@example.com"}).status_code == 409
    assert E.post(f"{E.ids['alice']}/reactivate").status_code == 409


def test_the_grace_period_comes_from_platform_settings(E):
    E.fake.tables["platform_settings"].append({"id": 1, "account_deletion_grace_days": 7})
    d = E.post(f"{E.ids['bob']}/delete", {"confirm_email": "bob@example.com"}).json()
    due = datetime.fromisoformat(d["deletion_scheduled_for"].replace("Z", "+00:00"))
    assert timedelta(days=6, hours=23) < due - NOW() < timedelta(days=7, hours=1)


def test_cancelling_a_deletion_restores_the_account(E):
    E.post(f"{E.ids['alice']}/delete", {"confirm_email": "alice@example.com"})
    r = E.post(f"{E.ids['alice']}/cancel-deletion")
    assert r.status_code == 200 and r.json()["state"] == "active" and r.json()["deletion_scheduled_for"] is None
    assert E.c.get("/api/me", headers=E.h("alice")).status_code == 200 and E.fake.bans[E.ids["alice"]] == "none"
    assert E.post(f"{E.ids['alice']}/cancel-deletion").status_code == 409


def test_a_suspended_account_can_be_scheduled_for_deletion_and_keeps_its_suspension_time(E):
    E.post(f"{E.ids['bob']}/suspend", {"reason": "abuse"})
    t0 = E.row("bob")["suspended_at"]
    assert E.post(f"{E.ids['bob']}/delete", {"confirm_email": "bob@example.com"}).status_code == 200
    assert E.row("bob")["suspended_at"] == t0


# ------------------------------------------------------------------------------------------------------ roles
def test_the_role_endpoint_can_never_grant_administrator_access(E):
    for who in ("alice", "bob", "second"):
        r = E.post(f"{E.ids[who]}/role", {"role": "admin"})
        assert r.status_code == 403 and r.json()["error"]["title"].startswith("Administrator access cannot be granted"), who
    for body in ({"role": "superadmin"}, {"role": ""}, {}, {"role": "ADMIN"}):
        assert E.post(f"{E.ids['alice']}/role", body).status_code in {403, 422}
    assert E.row("alice")["role"] == "client" and E.audit() == []
    assert all(r["role"] == "client" for r in E.fake.tables["profiles"] if r["email"] not in (PINNED, "second@example.com"))


def test_an_other_administrator_can_be_demoted_and_loses_privileges_immediately(E):
    assert E.c.get("/api/me", headers=E.h("second")).json()["user"]["role"] == "admin"
    r = E.post(f"{E.ids['second']}/role", {"role": "client"})
    assert r.status_code == 200 and r.json()["role"] == "client"
    assert E.c.get("/api/me", headers=E.h("second")).json()["user"]["role"] == "client"
    [a] = E.audit()
    assert a["event_type"] == "admin.users.role_change" and a["metadata"]["before"] == {"role": "admin"} and a["metadata"]["after"] == {"role": "client"}
    assert E.post(f"{E.ids['second']}/role", {"role": "client"}).status_code == 409


# ------------------------------------------------------------------------------------------------------ access control
def test_nobody_but_the_super_admin_can_use_any_user_management_route(E):
    target = E.ids["bob"]
    calls = [("GET", "/api/admin/users", None), ("GET", f"/api/admin/users/{target}", None), ("POST", f"/api/admin/users/{target}/suspend", {}),
             ("POST", f"/api/admin/users/{target}/reactivate", {}), ("POST", f"/api/admin/users/{target}/delete", {"confirm_email": "bob@example.com"}),
             ("POST", f"/api/admin/users/{target}/cancel-deletion", {}), ("POST", f"/api/admin/users/{target}/role", {"role": "client"})]
    for m, p, body in calls:
        assert E.c.request(m, p, json=body).status_code == 401, p
        for who in ("alice", "second"):
            assert E.c.request(m, p, json=body, headers=E.h(who)).status_code == 404, (who, p)
    assert E.row("bob")["status"] == "active" and E.audit() == [] and E.fake.bans == {}


# ------------------------------------------------------------------------------------------------------ purge
def test_purge_removes_only_accounts_past_their_grace_period_with_all_their_data(E):
    from app.admin.purge import purge_due_accounts
    from app.persistence.supabase_store import SupabaseArtifactStore, SupabaseProjectRepository
    repo = SupabaseProjectRepository(E.fake.rest)
    store = SupabaseArtifactStore(E.fake.rest, lambda pid: (lambda r: r.owner_id if r else None)(repo.get(pid)))
    for d in E.fake.tables["datasets"]:
        d.update(name=d["name"], status="ready", rows=1, columns=1, created_at="2026-01-01T00:00:00Z", analysis_version=1)
        E.fake.objects[("datasets", f"{d['owner_id']}/{d['id']}/dataset.csv.gz")] = b"x"
    E.fake.tables["datasets"].append({"id": "d3", "owner_id": E.ids["bob"], "name": "bob.csv", "size_bytes": 5, "status": "ready", "rows": 1, "columns": 1, "created_at": "2026-01-01T00:00:00Z", "analysis_version": 1})
    E.fake.objects[("datasets", f"{E.ids['bob']}/d3/dataset.csv.gz")] = b"y"
    past, future = (NOW() - timedelta(days=1)).isoformat(), (NOW() + timedelta(days=5)).isoformat()
    E.row("alice").update(status="suspended", deletion_scheduled_for=past)        # due
    E.row("bob").update(status="suspended", deletion_scheduled_for=future)        # still in the grace period
    E.row("carol").update(status="suspended")                                     # suspended but NOT scheduled for deletion
    out = purge_due_accounts(E.fake.rest, repo, store, log=lambda *_: None)
    assert out == {"purged": 1, "datasets_removed": 2, "failed": 0}
    ids = {r["id"] for r in E.fake.tables["profiles"]}
    assert E.ids["alice"] not in ids and {E.ids["bob"], E.ids["carol"], E.ids["boss"]} <= ids
    assert [d["id"] for d in E.fake.tables["datasets"]] == ["d3"]
    assert [k for k in E.fake.objects] == [("datasets", f"{E.ids['bob']}/d3/dataset.csv.gz")]
    [ev] = [r for r in E.fake.tables["activity_events"] if r["event_type"] == "admin.accounts.purge"]
    assert ev["actor_id"] is None and ev["entity_id"] == E.ids["alice"] and "alice@" not in str(ev) and ev["metadata"]["datasets_removed"] == 2
    assert purge_due_accounts(E.fake.rest, repo, store, log=lambda *_: None) == {"purged": 0, "datasets_removed": 0, "failed": 0}   # idempotent


def test_purge_keeps_going_and_keeps_the_account_pending_when_something_fails(E):
    from app.admin.purge import purge_due_accounts

    class BrokenRepo:
        def list(self, uid):
            if uid == E.ids["alice"]:
                raise RuntimeError("storage down")
            return []
    past = (NOW() - timedelta(days=1)).isoformat()
    E.row("alice").update(status="suspended", deletion_scheduled_for=past)
    E.row("bob").update(status="suspended", deletion_scheduled_for=past)
    logs = []
    out = purge_due_accounts(E.fake.rest, BrokenRepo(), None, log=logs.append)
    assert out["failed"] == 1 and out["purged"] == 1
    assert any(r["id"] == E.ids["alice"] for r in E.fake.tables["profiles"]) and not any(r["id"] == E.ids["bob"] for r in E.fake.tables["profiles"])
    assert logs and "storage down" not in logs[0]          # only the error class is logged


def test_internal_error_text_is_not_sent_to_clients_in_production(tmp_path):
    import asyncio
    from starlette.requests import Request
    app = create_app(make_settings(tmp_path, app_env="production", cors_origins="https://app.example.com", supabase_service_role_key=SERVICE, super_admin_email=PINNED), rest=FakeSupabase().rest)
    r = asyncio.run(app.exception_handlers[Exception](Request({"type": "http", "headers": [], "method": "GET", "path": "/"}), RuntimeError("https://x.supabase.co/rest/v1?key=SECRET")))
    assert b"SECRET" not in r.body and b"RuntimeError" in r.body
