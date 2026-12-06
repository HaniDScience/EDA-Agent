"""Super-admin panel: who can reach it (only the pinned account, decided in the backend) and the audit trail."""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.admin.audit import AuditLog, clean
from app.auth.principal import Principal
from app.auth.service import AuthService
from app.core.config import Settings
from app.main import create_app
from fake_supabase import SERVICE, FakeSupabase
from test_auth import FakeProfiles, ISS, JWK, JwtVerifier, make_settings, token

PINNED = "boss@example.com"


def build(tmp_path, pinned=PINNED, **kw):
    fake, profiles = FakeSupabase(), FakeProfiles()
    settings = make_settings(tmp_path, supabase_service_role_key=SERVICE, super_admin_email=pinned, **kw)
    app = create_app(settings, AuthService(settings, JwtVerifier(ISS, "authenticated", key_provider=lambda: {"keys": [JWK]}), profiles), rest=fake.rest)
    users = {}
    for name, email, role in (("boss", PINNED, "admin"), ("other_admin", "second@example.com", "admin"), ("alice", "alice@example.com", "client")):
        users[name] = str(uuid.uuid4())
        profiles.add(users[name], email, role=role)
        fake.tables["profiles"].append({"id": users[name], "email": email, "role": role, "status": "active"})
    hdr = lambda n: {"Authorization": "Bearer " + token(users[n])}
    return type("A", (), dict(fake=fake, profiles=profiles, app=app, ctx=app.state.ctx, c=TestClient(app), users=users, h=hdr))


@pytest.fixture
def A(tmp_path):
    return build(tmp_path)


def admin_paths(app):
    return [(m.upper(), p) for p, ops in app.openapi()["paths"].items() if p.startswith("/api/admin") for m in ops]


# --------------------------------------------------------------------------------------------------- access
def test_there_are_admin_routes_to_protect(A):
    assert ("GET", "/api/admin/audit") in admin_paths(A.app)


def test_every_admin_route_refuses_anonymous_callers_with_401(A):
    for m, p in admin_paths(A.app):
        assert A.c.request(m, p).status_code == 401, (m, p)
        assert A.c.request(m, p, headers={"Authorization": "Bearer junk"}).status_code == 401, (m, p)


def test_clients_and_non_pinned_admins_get_404_on_every_admin_route(A):
    for who in ("alice", "other_admin"):
        for m, p in admin_paths(A.app):
            r = A.c.request(m, p, headers=A.h(who))
            assert r.status_code == 404 and r.json()["error"]["code"] == "not_found", (who, m, p, r.status_code)


def test_the_pinned_account_gets_in_and_case_does_not_matter(tmp_path):
    A = build(tmp_path, pinned="  BOSS@Example.com ")
    assert A.c.get("/api/admin/audit", headers=A.h("boss")).status_code == 200


def test_with_no_pinned_email_nobody_gets_in(tmp_path):
    A = build(tmp_path, pinned="")
    assert A.c.get("/api/admin/audit", headers=A.h("boss")).status_code == 404


def test_a_demoted_super_admin_loses_access_on_the_next_request_despite_the_profile_cache(A):
    assert A.c.get("/api/admin/audit", headers=A.h("boss")).status_code == 200
    A.profiles.rows[A.users["boss"]]["role"] = "client"      # (the 30 s profile cache must not keep the old role alive)
    assert A.c.get("/api/admin/audit", headers=A.h("boss")).status_code == 404


def test_a_suspended_super_admin_is_refused(A):
    A.profiles.rows[A.users["boss"]]["status"] = "suspended"
    assert A.c.get("/api/admin/audit", headers=A.h("boss")).status_code == 403


def test_the_admin_role_in_a_token_or_in_user_metadata_grants_nothing(A):
    t = token(A.users["alice"], app_metadata={"role": "admin"}, user_metadata={"role": "admin", "email": PINNED}, email=PINNED)
    assert A.c.get("/api/admin/audit", headers={"Authorization": "Bearer " + t}).status_code == 404


def test_me_reports_super_admin_only_for_the_pinned_account(A):
    assert A.c.get("/api/me", headers=A.h("boss")).json()["user"]["super_admin"] is True
    assert A.c.get("/api/me", headers=A.h("other_admin")).json()["user"]["super_admin"] is False
    assert A.c.get("/api/me", headers=A.h("alice")).json()["user"]["super_admin"] is False


def test_local_mode_has_no_admin_panel_even_though_the_local_user_is_an_admin(tmp_path):
    app = create_app(Settings(data_dir=str(tmp_path), llm_provider="offline", super_admin_email="local@localhost"))
    c = TestClient(app)
    assert c.get("/api/me").json()["user"]["super_admin"] is False
    assert c.get("/api/admin/audit").status_code == 404


def test_the_service_key_never_appears_in_admin_responses(A):
    assert SERVICE not in A.c.get("/api/admin/audit", headers=A.h("boss")).text


# --------------------------------------------------------------------------------------------------- audit
def actor(A):
    return Principal(user_id=A.users["boss"], email=PINNED, role="admin")


def test_audit_entries_are_listed_newest_first_with_the_actors_email(A):
    log = A.ctx.audit
    log.record(actor(A), "users.suspend", target_type="user", target_id=A.users["alice"], before={"status": "active"}, after={"status": "suspended"}, reason="abuse")
    log.record(actor(A), "settings.update", target_type="setting", target_id="registration_enabled", before=True, after=False)
    items = A.c.get("/api/admin/audit", headers=A.h("boss")).json()["items"]
    assert [i["action"] for i in items] == ["settings.update", "users.suspend"]
    assert items[1]["actor"]["email"] == PINNED and items[1]["target"] == {"type": "user", "id": A.users["alice"]}
    assert items[1]["details"] == {"before": {"status": "active"}, "after": {"status": "suspended"}, "reason": "abuse"}


def test_only_admin_events_are_shown_not_ordinary_user_activity(A):
    A.fake.tables["activity_events"].append({"id": 99, "created_at": "2026-01-01T00:00:00Z", "actor_id": A.users["alice"], "event_type": "dataset.uploaded", "entity_type": "dataset", "entity_id": "x", "metadata": {}})
    A.ctx.audit.record(actor(A), "users.delete", target_type="user", target_id="u")
    assert [i["action"] for i in A.c.get("/api/admin/audit", headers=A.h("boss")).json()["items"]] == ["users.delete"]


def test_filters_and_pagination(A):
    for i in range(5):
        A.ctx.audit.record(actor(A), "users.suspend" if i % 2 else "users.delete", target_type="user", target_id=f"t{i}")
    get = lambda q: A.c.get("/api/admin/audit?" + q, headers=A.h("boss")).json()
    assert len(get("action=users.suspend")["items"]) == 2
    assert [i["target"]["id"] for i in get("target_id=t3")["items"]] == ["t3"]
    page = get("limit=2")
    assert len(page["items"]) == 2 and page["has_more"] is True
    assert get("limit=2&offset=4")["has_more"] is False and len(get("limit=2&offset=4")["items"]) == 1
    assert get(f"actor_id={A.users['boss']}")["items"] and get(f"actor_id={A.users['alice']}")["items"] == []
    assert get("since=2999-01-01")["items"] == [] and len(get("until=2999-01-01")["items"]) == 5


@pytest.mark.parametrize("q", ["actor_id=not-a-uuid", "action=a%26b", "since=yesterday", "limit=0", "limit=999", "offset=-1"])
def test_bad_filters_are_rejected(A, q):
    assert A.c.get("/api/admin/audit?" + q, headers=A.h("boss")).status_code in {400, 422}


def test_secrets_are_redacted_and_long_values_truncated():
    out = clean({"password": "hunter2", "new_token": "abc", "api_key": "k", "note": "x" * 500, "nested": {"Authorization": "Bearer z", "ok": 1}})
    assert out["password"] == out["new_token"] == out["api_key"] == "[redacted]" and len(out["note"]) == 200
    assert out["nested"] == {"Authorization": "[redacted]", "ok": 1}


def test_an_audit_write_failure_aborts_the_action(A):
    class Broken:
        def insert(self, *a, **k):
            raise RuntimeError("db down")
    with pytest.raises(RuntimeError):
        AuditLog(Broken()).record(actor(A), "users.delete", target_id="u")


def test_the_audit_log_is_append_only_through_the_api(A):
    for m in ("POST", "PUT", "PATCH", "DELETE"):
        assert A.c.request(m, "/api/admin/audit", headers=A.h("boss")).status_code == 405


# --------------------------------------------------------------------------------------------------- CLI
def test_cli_only_makes_the_pinned_account_an_administrator():
    import httpx
    from app import cli
    from app.supabase.rest import SupabaseRest
    posted = []

    def handler(req):
        if req.method == "GET":
            return httpx.Response(200, json=[{"id": "u1", "email": req.url.params["email"][3:], "role": "client", "status": "active"}])
        posted.append((req.method, req.content.decode()))
        return httpx.Response(200, json=[{}])
    rest = SupabaseRest("https://p.supabase.co", "a", "s", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(ValueError, match="designated super admin"):
        cli.set_role(rest, "mallory@example.com", "admin", pinned=PINNED)
    assert posted == [] and not any("PATCH" in m for m, _ in posted)
    assert cli.set_role(rest, "BOSS@example.com", "admin", pinned=PINNED) == "u1"
    assert any("admin.role_granted" in b for _, b in posted)
    assert cli.set_role(rest, "mallory@example.com", "client", pinned=PINNED) == "u1"   # demotion is always allowed


# --------------------------------------------------------------------------------------------------- overview / health / heartbeat
CANNED = {"users": {"total": 7, "online_now": 2}, "datasets": {"total": 4, "storage_bytes": 123}, "events_24h": 9, "signups_by_day": [], "uploads_by_day": []}


def test_overview_is_the_database_aggregate_plus_live_activity_and_health(A):
    A.fake.rpc["admin_overview"] = CANNED
    A.fake.tables["platform_settings"].append({"id": 1, "online_timeout_seconds": 120})
    A.fake.tables["activity_events"].append({"id": 1, "created_at": "2026-01-01T00:00:00Z", "actor_id": A.users["alice"], "event_type": "dataset.uploaded", "entity_type": "dataset", "entity_id": "d1", "metadata": {}})
    r = A.c.get("/api/admin/overview", headers=A.h("boss")).json()
    assert A.fake.rpc_calls[-1] == ("admin_overview", {"p_online_seconds": 120}) and r["online_timeout_seconds"] == 120
    assert r["users"] == CANNED["users"] and r["datasets"]["storage_bytes"] == 123
    assert r["recent_activity"][0]["event"] == "dataset.uploaded" and r["recent_activity"][0]["actor_email"] == "alice@example.com"
    h = r["health"]
    assert h["status"] == "ok" and h["checks"]["database"]["status"] == "ok" and h["checks"]["storage"]["status"] == "ok"
    assert h["instance"]["uptime_seconds"] >= 0 and h["cache"]["capacity"] >= 1 and h["version"]


def test_overview_never_invents_numbers_when_the_database_call_fails(A):
    r = A.c.get("/api/admin/overview", headers=A.h("boss"))     # the fake has no admin_overview function: the call fails
    assert r.status_code >= 400 and "users" not in r.text


def test_health_reports_a_failing_dependency_instead_of_hiding_it(A, monkeypatch):
    monkeypatch.setattr(A.ctx.rest, "request", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    monkeypatch.setattr(A.ctx.rest, "select", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    h = A.c.get("/api/admin/health", headers=A.h("boss")).json()
    assert h["status"] == "down" and h["checks"]["database"]["status"] == "error" and h["checks"]["storage"]["detail"] == "RuntimeError"


def test_heartbeat_stamps_last_seen_for_the_caller_only_and_is_throttled(A):
    assert A.c.post("/api/presence/heartbeat").status_code == 401
    A.fake.requests.clear()
    assert A.c.post("/api/presence/heartbeat", headers=A.h("alice")).status_code == 204
    assert A.c.post("/api/presence/heartbeat", headers=A.h("alice")).status_code == 204
    patches = [r for r in A.fake.requests if r[0] == "PATCH"]
    assert len(patches) == 1                                     # second beat within 30 s is ignored
    rows = {r["id"]: r for r in A.fake.tables["profiles"]}
    assert rows[A.users["alice"]].get("last_seen_at") and not rows[A.users["boss"]].get("last_seen_at")


def test_heartbeat_does_nothing_in_local_mode(tmp_path):
    c = TestClient(create_app(Settings(data_dir=str(tmp_path), llm_provider="offline")))
    assert c.post("/api/presence/heartbeat").status_code == 204
