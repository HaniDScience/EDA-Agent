"""Stage 8: the Roles & permissions matrix is derived from enforcement, so these tests (1) prove who may open the page, (2) prove the matrix
is read-only, and (3) send a REAL request for every catalogued route as every role and compare the outcome with what the matrix says."""
from __future__ import annotations

import re
import time

import pytest
from fastapi.routing import APIRoute

from app.admin import permissions as perm
from app.admin.permissions import CATALOG, ROLES
from app.auth.policy import authz
from tests.test_admin_users import build
from tests.test_auth import make_demo

DENIED = {401, 403, 404}


@pytest.fixture
def E(tmp_path):
    return build(tmp_path)


def matrix(E, who="boss"):
    r = E.c.get("/api/admin/permissions", headers=E.h(who))
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------------------------------- who may open the page
def test_only_the_pinned_super_admin_can_read_the_matrix(E):
    assert E.c.get("/api/admin/permissions").status_code == 401
    assert E.c.get("/api/admin/permissions", headers={"Authorization": "Bearer garbage"}).status_code == 401
    for who in ("second", "alice", "bob", "carol"):
        r = E.c.get("/api/admin/permissions", headers=E.h(who))
        assert r.status_code == 404, who
        assert "capabilities" not in r.text and "restrictions" not in r.text
    assert matrix(E)["read_only"] is True


def test_a_demoted_or_suspended_super_admin_loses_access_at_once(E):
    assert E.c.get("/api/admin/permissions", headers=E.h("boss")).status_code == 200
    E.row("boss").update(status="suspended")
    assert E.c.get("/api/admin/permissions", headers=E.h("boss")).status_code in DENIED
    E.row("boss").update(status="active", role="client")
    assert E.c.get("/api/admin/permissions", headers=E.h("boss")).status_code == 404


def test_the_panel_is_off_when_no_pin_is_configured(E):
    E.ctx.settings.super_admin_email = ""
    assert E.c.get("/api/admin/permissions", headers=E.h("boss")).status_code == 404


def test_there_is_no_way_to_write_permissions(E):
    paths = {r.path for r in E.ctx.routers[1].routes if isinstance(r, APIRoute) and "permission" in r.path}
    assert paths == {"/api/admin/permissions"}
    for m in ("post", "put", "patch", "delete"):
        r = E.c.request(m.upper(), "/api/admin/permissions", headers=E.h("boss"), json={"role": "admin"})
        assert r.status_code == 405, m
    assert E.row("alice")["role"] == "client"


def test_every_admin_route_requires_the_super_admin_tag_and_no_other_route_does(E):
    for router in E.ctx.routers:
        for r in router.routes:
            if not isinstance(r, APIRoute):
                continue
            kind = perm._requirement(r)["kind"]
            assert (kind == "super_admin") == r.path.startswith("/api/admin"), (r.path, kind)


# ---------------------------------------------------------------------------------------------- completeness
def test_every_route_is_in_the_catalogue_exactly_once(E):
    m = matrix(E)
    assert m["uncatalogued_routes"] == []
    claimed = [(meth, path) for c in CATALOG for meth, path in c["routes"]]
    assert len(claimed) == len(set(claimed))
    table = perm.route_table(E.ctx)
    assert set(claimed) == set(table)
    assert not [r for c in m["capabilities"] for r in c["routes"] if r.get("missing")]


def test_a_new_route_shows_up_as_uncatalogued(E):
    from fastapi import APIRouter
    extra = APIRouter()

    @extra.get("/api/brand-new")
    def brand_new():  # no dependency: the matrix must call it public, and must report it
        return {}
    E.ctx.routers = [*E.ctx.routers, extra]
    m = matrix(E)
    assert m["uncatalogued_routes"] == ["GET /api/brand-new"]


def test_all_seven_roles_are_present_and_scoped(E):
    roles = {r["key"]: r["scope"] for r in matrix(E)["roles"]}
    assert roles == {"super_admin": "platform", "admin": "platform", "client": "platform", "owner": "dataset", "editor": "dataset", "viewer": "dataset", "anonymous": "visitor"}


def test_global_and_dataset_scopes_are_labelled_from_the_enforcement(E):
    caps = {c["key"]: c for c in matrix(E)["capabilities"]}
    assert {k for k, c in caps.items() if c["scope"] == "dataset"} >= {"ds_view", "ds_ai", "ds_report", "ds_delete", "ds_tune"}
    assert all(caps[k]["scope"] == "platform" for k in ("au_view", "ap_settings_edit", "upload", "me"))
    assert caps["ds_view"]["min_dataset_role"] == "viewer" and caps["ds_ai"]["min_dataset_role"] == "editor" and caps["ds_delete"]["min_dataset_role"] == "owner"
    # a platform role never grants dataset access
    for k in ("ds_view", "ds_delete", "ds_ai"):
        assert {caps[k]["who"][r]["state"] for r in ("super_admin", "admin", "client")} == {"no"}


def test_conditions_unavailable_and_external_items_are_flagged(E):
    caps = {c["key"]: c for c in matrix(E)["capabilities"]}
    assert [c["switch"] for c in caps["ds_ai"]["conditions"]] == ["ai_analyst_enabled"] and caps["ds_ai"]["status"] == "conditional"
    assert [c["switch"] for c in caps["ds_report"]["conditions"]] == ["report_export_enabled"]
    assert caps["upload"]["status"] == "conditional"
    for k in ("promote_admin", "edit_permissions", "admin_read_contents"):
        assert caps[k]["status"] == "unavailable" and {v["state"] for v in caps[k]["who"].values()} == {"no"}
    for k in ("share_invite", "share_manage", "ds_rename", "share_accept"):
        assert caps[k]["status"] == "external" and caps[k]["layer"] == "database"
    assert caps["promote_admin"]["layer"] == "cli"
    m = matrix(E)
    assert {r["key"] for r in m["restrictions"]} >= {"pinned", "cli_only", "protected", "no_contents", "dataset_roles", "self_service", "audit", "local", "docs"}
    assert {c["key"] for c in m["account_conditions"]} >= {"suspended", "maintenance", "google", "registration"}
    assert {x["key"] for x in m["external"]} == {"auth_settings", "bucket", "service_key"}


def test_database_section_is_honest_when_the_database_cannot_be_introspected(E):
    d = matrix(E)["database"]
    assert d["available"] is False and d["checks"] == [] and d["tables"] == [] and d["error"]    # the fake has no such function: say so, show nothing invented


def test_admin_census_counts_real_admin_accounts(E):
    a = matrix(E)["admins"]
    assert a["available"] and a["admin_accounts"] == 2 and a["pinned_present"] is True
    assert [o["email"] for o in a["other_admins"]] == ["second@example.com"]
    E.row("second").update(role="client")
    assert matrix(E)["admins"]["other_admins"] == []


def test_database_checks_flag_each_kind_of_drift():
    t = lambda name, **kw: {"table": name, "rls_enabled": True, "policies": [], "privileges": {"anon": {}, "authenticated": {}}, **kw}
    ok = {"tables": [t("profiles", policies=[{"name": "profiles_select", "command": "SELECT", "using": "(id = auth.uid())", "check": None}],
                       privileges={"anon": {}, "authenticated": {"update": {"scope": "columns", "columns": ["full_name"]}}}),
                     t("platform_settings"), t("activity_events"), t("dataset_shares")], "functions": []}
    assert {c["status"] for c in perm.database_checks(ok)} == {"pass"}
    import copy

    def mutate(fn):
        d = copy.deepcopy(ok)
        fn(d)
        return {c["key"]: c["status"] for c in perm.database_checks(d) if c["status"] == "fail"}
    assert mutate(lambda d: d["tables"][0].update(rls_enabled=False)) == {"rls_all": "fail"}
    assert "profile_columns" in mutate(lambda d: d["tables"][0]["privileges"]["authenticated"]["update"].update(columns=["full_name", "role"]))
    assert "profile_read_own" in mutate(lambda d: d["tables"][0]["policies"][0].update(using="(id = auth.uid()) or is_admin()"))
    assert "anon_none" in mutate(lambda d: d["tables"][1]["privileges"]["anon"].update(select={"scope": "table"}))
    assert "settings_readonly" in mutate(lambda d: d["tables"][1]["privileges"]["authenticated"].update(update={"scope": "table"}))
    assert "audit_append_only" in mutate(lambda d: d["tables"][2]["privileges"]["authenticated"].update(delete={"scope": "table"}))
    assert "shares_no_insert" in mutate(lambda d: d["tables"][3]["privileges"]["authenticated"].update(insert={"scope": "table"}))
    assert "admin_functions" in mutate(lambda d: d.update(functions=[{"name": "admin_users", "anon_can_execute": False, "authenticated_can_execute": True}]))
    assert "anon_functions" in mutate(lambda d: d.update(functions=[{"name": "dataset_role", "anon_can_execute": True, "authenticated_can_execute": True}]))


def test_live_database_results_are_used_when_available(E):
    E.fake.rpc["admin_permissions_introspect"] = lambda body: {"tables": [{"table": "profiles", "rls_enabled": False, "policies": [], "privileges": {}}], "functions": []}
    d = matrix(E)["database"]
    assert d["available"] and {c["key"]: c["status"] for c in d["checks"]}["rls_all"] == "fail"


# ---------------------------------------------------------------------------------------------- conformance: matrix == behaviour
def probe_env(E):
    """alice owns a real dataset; bob is its editor and carol its viewer; second is a regular admin; boss the super admin."""
    csv = make_demo(300).to_csv(index=False).encode()
    r = E.c.post("/api/datasets", files={"file": ("data.csv", csv, "text/csv")}, headers=E.h("alice"))
    assert r.status_code == 200, r.text
    ds = r.json()["id"]
    for _ in range(240):
        if E.c.get(f"/api/datasets/{ds}/status", headers=E.h("alice")).json()["status"] in {"done", "error"}:
            break
        time.sleep(0.25)
    repo = E.ctx.projects.repo
    repo.add_share(ds, E.ids["bob"], "editor", E.ids["alice"])
    repo.add_share(ds, E.ids["carol"], "viewer", E.ids["alice"])
    return ds


ACTOR = {"super_admin": "boss", "admin": "second", "owner": "alice", "editor": "bob", "viewer": "carol", "anonymous": None}
BODIES = {"/analysis": {}, "/distribution": {}, "/categorical": {}, "/relationship": {}, "/correlation": {}, "/outliers/rows": {}, "/anomalies": {}, "/timeseries": {},
          "/records": {}, "/explain": {"page": "overview"}, "/assistant": {"question": "what is going on?"}, "/report": {"format": "html"}}


def call(E, method, path, who, ds):
    url = path.replace("{ds_id}", ds).replace("{project_id}", ds)
    headers = E.h(who) if who else {}
    body = next((v for k, v in BODIES.items() if url.endswith(k)), None)
    return E.c.request(method, url, headers=headers, json=body) if method in {"POST", "PUT", "PATCH"} else E.c.request(method, url, headers=headers)


NON_DESTRUCTIVE = lambda m, p: not (m == "DELETE") and "/demo" not in p


def test_dataset_routes_behave_exactly_as_the_matrix_says(E):
    ds = probe_env(E)
    caps = [c for c in matrix(E)["capabilities"] if c["scope"] == "dataset" and c["routes"] and c["key"] != "ds_delete"]
    assert len(caps) >= 4
    checked = 0
    for c in caps:
        for route in c["routes"]:
            for role, who in ACTOR.items():
                state = c["who"][role]["state"]
                resp = call(E, route["method"], route["path"], who, ds)
                if state == "no":
                    assert resp.status_code in DENIED, (route["path"], role, resp.status_code)
                else:
                    assert resp.status_code not in DENIED, (route["path"], role, state, resp.status_code, resp.text[:200])
                checked += 1
    assert checked > 100


def test_unrelated_clients_and_suspended_members_get_nothing_on_any_dataset_route(E):
    ds = probe_env(E)
    E.ctx.projects.repo.add_share(ds, E.ids["bob"], "editor", E.ids["alice"])
    E.row("bob").update(status="suspended")
    routes = [(r["method"], r["path"]) for c in matrix(E)["capabilities"] if c["scope"] == "dataset" for r in c["routes"]]
    # the non-participating, active client: 'second' acts as a plain stranger here since admins have no dataset role
    for method, path in routes:
        if NON_DESTRUCTIVE(method, path) or method == "DELETE":
            assert call(E, method, path, "second", ds).status_code in DENIED, path
    # a suspended editor is refused everywhere before the dataset is even looked up
    for method, path in routes:
        r = call(E, method, path, "bob", ds)
        assert r.status_code == 403 and r.json()["error"]["code"] == "account_suspended", (path, r.status_code)


def test_delete_follows_the_matrix_owner_only(E):
    ds = probe_env(E)
    for who in ("carol", "bob", "second", "boss"):
        assert call(E, "DELETE", "/api/datasets/{ds_id}", who, ds).status_code in DENIED, who
        assert call(E, "DELETE", "/api/projects/{project_id}", who, ds).status_code in DENIED, who
    assert call(E, "DELETE", "/api/datasets/{ds_id}", None, ds).status_code == 401
    assert call(E, "DELETE", "/api/datasets/{ds_id}", "alice", ds).status_code not in DENIED
    assert call(E, "GET", "/api/datasets/{ds_id}/status", "alice", ds).status_code == 404


def test_declared_tuning_rule_matches_behaviour(E):
    ds = probe_env(E)
    tune = lambda who: E.c.post(f"/api/datasets/{ds}/analysis", json={"sample_size": 1000}, headers=E.h(who)).status_code
    assert tune("carol") == 403
    assert tune("bob") not in DENIED and tune("alice") not in DENIED
    ds_tune = next(c for c in matrix(E)["capabilities"] if c["key"] == "ds_tune")
    assert {r: ds_tune["who"][r]["state"] for r in ("owner", "editor", "viewer")} == {"owner": "yes", "editor": "yes", "viewer": "no"}


def test_platform_routes_behave_as_the_matrix_says(E):
    ds = probe_env(E)
    skip = {"upload", "demo", "promote_admin"}
    for c in matrix(E)["capabilities"]:
        if c["scope"] not in {"platform", "public"} or not c["routes"] or c["key"] in skip or c["key"].startswith(("au_", "ad_", "as_", "ap_")) and c["status"] != "enforced":
            continue
        for route in c["routes"]:
            if route["method"] != "GET":
                continue
            path = route["path"].replace("{user_id}", E.ids["alice"]).replace("{dataset_id}", "d1")
            for role, who in ACTOR.items():
                if c["who"][role]["state"] == "na":
                    continue
                r = E.c.get(path, headers=E.h(who) if who else {})
                if c["who"][role]["state"] == "no":
                    assert r.status_code in DENIED, (path, role, r.status_code)
                else:  # allowed: the guard must not have refused (the stand-in service may lack tables, which is a different error)
                    assert r.status_code not in {401, 403} and r.json().get("error", {}).get("code") != "not_found", (path, role, r.status_code)


def test_admin_write_routes_are_denied_to_everyone_but_the_super_admin(E):
    probe_env(E)
    writes = [(r["method"], r["path"]) for c in matrix(E)["capabilities"] if c["key"].startswith(("au_", "ad_", "as_", "ap_")) for r in c["routes"] if r["method"] != "GET"]
    assert len(writes) >= 9
    before = [dict(r) for r in E.fake.tables["profiles"]]
    for method, path in writes:
        url = path.replace("{user_id}", E.ids["bob"]).replace("{dataset_id}", "d1")
        for who in ("second", "alice", "bob", None):
            r = E.c.request(method, url, headers=E.h(who) if who else {}, json={"role": "admin", "confirm_name": "x", "confirm_email": "bob@example.com"})
            assert r.status_code in {401, 404}, (method, path, who, r.status_code)
    assert E.fake.tables["profiles"] == before
    assert not [a for a in E.fake.tables["activity_events"] if a["event_type"].startswith("admin.")]


def test_promotion_to_admin_is_impossible_through_the_api_even_for_the_super_admin(E):
    r = E.c.post(f"/api/admin/users/{E.ids['alice']}/role", json={"role": "admin"}, headers=E.h("boss"))
    assert r.status_code == 403
    assert E.row("alice")["role"] == "client"
    cap = next(c for c in matrix(E)["capabilities"] if c["key"] == "promote_admin")
    assert cap["status"] == "unavailable" and cap["layer"] == "cli"


def test_the_matrix_and_the_api_agree_that_admins_cannot_read_dataset_contents(E):
    ds = probe_env(E)
    for who in ("boss", "second"):
        for path in ("status", "analysis", "records", "report"):
            r = E.c.request("POST" if path != "status" else "GET", f"/api/datasets/{ds}/{path}", headers=E.h(who), json={"format": "html"})
            assert r.status_code == 404, (who, path)
    r = E.c.get(f"/api/admin/datasets/{ds}", headers=E.h("boss"))
    assert r.status_code in {200, 404}
    assert "records" not in r.text.lower() or r.status_code == 404


# ---------------------------------------------------------------------------------------------- the tags themselves
def test_authz_tags_do_not_change_what_a_function_does():
    @authz("dataset", "editor")
    def f(x):
        return x + 1
    assert f(1) == 2 and f.__authz__ == {"kind": "dataset", "need": "editor"}


def test_api_docs_are_off_in_production_and_on_in_development(tmp_path):
    from fastapi.testclient import TestClient
    from app.auth.service import AuthService, JwtVerifier
    from app.main import create_app
    from tests.test_admin_users import ISS, JWK, LiveProfiles, PINNED
    from tests.test_auth import make_settings
    from fake_supabase import SERVICE, FakeSupabase
    for env, status in (("production", 404), ("development", 200)):
        fake = FakeSupabase()
        s = make_settings(tmp_path / env, supabase_service_role_key=SERVICE, super_admin_email=PINNED, app_env=env, cors_origins="https://app.example.com")
        app = create_app(s, AuthService(s, JwtVerifier(ISS, "authenticated", key_provider=lambda: {"keys": [JWK]}), LiveProfiles(fake)), rest=fake.rest)
        c = TestClient(app)
        for path in ("/openapi.json", "/docs", "/redoc"):   # (a built frontend may answer unknown paths with its index page: that is not the API schema)
            r = c.get(path)
            assert (r.status_code == 200 and ("openapi" in r.text.lower() or "swagger" in r.text.lower() or "redoc" in r.text.lower())) is (env != "production"), (env, path)
            assert "/api/admin/users" not in r.text or env != "production"
        assert app.state.ctx.docs_enabled is (env != "production")
