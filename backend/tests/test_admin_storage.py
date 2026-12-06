"""Stage 5: storage management. The backend runs for real; Supabase is an in-process fake whose `admin_storage_*` functions mirror the SQL
(the SQL itself is tested on a real Postgres in tests/pg). Quota ENFORCEMENT is tested through real uploads."""
import time

import pytest
from fastapi.testclient import TestClient

from app.projects.quota import MB
from app.sample import make_demo
from test_admin_users import build as build_base

DEFAULT_MB = 2000


def _eff(fake, p):
    ps = fake.tables["platform_settings"][0]
    d = ps["default_storage_quota_mb"] * MB or None
    return p["storage_quota_bytes"] if p.get("storage_quota_bytes") is not None else d


def _used(fake, uid):
    return sum(d.get("size_bytes", 0) for d in fake.tables["datasets"] if d["owner_id"] == uid)


def by_day(fake, days=30):
    """Mirror of the SQL series: per day, bytes of existing datasets uploaded up to / on that day."""
    from datetime import date, timedelta
    today = date.today()
    out = []
    for k in range(days - 1, -1, -1):
        d = today - timedelta(days=k)
        mine = [x for x in fake.tables["datasets"] if str(x.get("created_at", ""))[:10] <= d.isoformat()]
        out.append({"day": d.isoformat(), "cumulative_bytes": sum(x.get("size_bytes", 0) for x in mine),
                    "uploaded_bytes": sum(x.get("size_bytes", 0) for x in mine if str(x.get("created_at", ""))[:10] == d.isoformat())})
    return out


def storage_rpcs(fake):
    def users(a):
        rows = []
        for p in fake.tables["profiles"]:
            if p["status"] == "deleted" or (a["p_id"] and p["id"] != a["p_id"]):
                continue
            state = "pending_deletion" if p["status"] == "suspended" and p.get("deletion_scheduled_for") else ("suspended" if p["status"] == "suspended" else "active")
            q = (a["p_search"] or "").lower()
            if q and q not in p["email"].lower() and q not in (p.get("full_name") or "").lower():
                continue
            eff, used = _eff(fake, p), _used(fake, p["id"])
            pct = round(used * 100 / eff, 1) if eff else None
            u = a["p_usage"]
            if a["p_state"] and state != a["p_state"]:
                continue
            if u == "at_limit" and not (eff is not None and used >= eff) or u == "near_limit" and not (eff and used < eff and used >= eff * 0.8) \
                    or u == "custom" and p.get("storage_quota_bytes") is None or u == "unlimited" and eff is not None or u == "empty" and used != 0:
                continue
            rows.append({"id": p["id"], "email": p["email"], "full_name": p.get("full_name"), "status": p["status"], "state": state,
                         "dataset_count": sum(d["owner_id"] == p["id"] for d in fake.tables["datasets"]), "used_bytes": used,
                         "individual_quota_bytes": p.get("storage_quota_bytes"), "effective_quota_bytes": eff,
                         "quota_source": "individual" if p.get("storage_quota_bytes") is not None else ("default" if eff is not None else "unlimited"),
                         "percent_used": pct, "at_limit": eff is not None and used >= eff})
        key = {"email_asc": lambda r: r["email"], "percent_desc": lambda r: -(r["percent_used"] or -1), "quota_desc": lambda r: -(r["effective_quota_bytes"] if r["effective_quota_bytes"] is not None else 10**18)}.get(a["p_sort"], lambda r: -r["used_bytes"])
        rows.sort(key=key)
        return {"total": len(rows), "total_used_bytes": sum(r["used_bytes"] for r in rows), "items": rows[a["p_offset"]: a["p_offset"] + a["p_limit"]]}

    def overview(a):
        ps = fake.tables["platform_settings"][0]
        profs = [p for p in fake.tables["profiles"] if p["status"] != "deleted"]
        eff = [(_eff(fake, p), _used(fake, p["id"])) for p in profs]
        return {"used_bytes": sum(d.get("size_bytes", 0) for d in fake.tables["datasets"]), "dataset_count": len(fake.tables["datasets"]), "users_total": len(profs),
                "users_consuming": sum(u > 0 for _, u in eff), "default_quota_bytes": ps["default_storage_quota_mb"] * MB or None,
                "users_with_individual_quota": sum(p.get("storage_quota_bytes") is not None for p in profs), "users_unlimited": sum(e is None for e, _ in eff),
                "allocated_bytes": sum(e for e, _ in eff if e is not None), "users_at_limit": sum(e is not None and u >= e for e, u in eff),
                "users_near_limit": sum(bool(e) and u < e and u >= e * 0.8 for e, u in eff),
                "by_day": by_day(fake)}
    return users, overview


@pytest.fixture
def E(tmp_path):
    e = build_base(tmp_path)
    e.fake.tables["platform_settings"].append({"id": 1, "default_storage_quota_mb": DEFAULT_MB})
    e.fake.rpc["admin_storage_users"], e.fake.rpc["admin_storage_overview"] = storage_rpcs(e.fake)
    e.fake.tables["datasets"].clear()
    e.fake.tables["datasets"] += [{"id": "d1", "owner_id": e.ids["alice"], "name": "secret-salaries.csv", "size_bytes": 700, "status": "ready"},
                                  {"id": "d2", "owner_id": e.ids["alice"], "name": "other.csv", "size_bytes": 300, "status": "ready"},
                                  {"id": "d3", "owner_id": e.ids["bob"], "name": "bob.csv", "size_bytes": 5 * MB, "status": "ready"}]
    e.get = lambda path, who="boss": e.c.get(f"/api/admin/storage{path}", headers=e.h(who))
    e.put = lambda path, body, who="boss": e.c.put(f"/api/admin/storage{path}", json=body, headers=e.h(who))
    e.quota = lambda who, mb, reason=None: e.put(f"/users/{e.ids[who]}/quota", {"quota_mb": mb, "reason": reason})
    e.audit = lambda: [r for r in e.fake.tables["activity_events"] if r["event_type"].startswith("admin.storage.")]
    return e


def csv_bytes(mb: float) -> bytes:
    line = "1," + "x" * 90 + "\n"
    return ("a,b\n" + line * int(mb * MB / len(line))).encode()


def post_csv(E, who, data, name="u.csv"):
    return E.c.post("/api/datasets", files={"file": (name, data, "text/csv")}, headers=E.h(who))


def small_upload(E, who, name="s.csv", rows=60):
    r = post_csv(E, who, make_demo(rows).to_csv(index=False).encode(), name)
    if r.status_code == 200:
        for _ in range(240):
            if E.c.get(f"/api/datasets/{r.json()['id']}/status", headers=E.h(who)).json()["status"] in {"done", "error"}:
                break
            time.sleep(0.25)
    return r


# ----------------------------------------------------------------------------- authorization
ROUTES = [("GET", "/overview", None), ("GET", "/users", None), ("GET", "/users/{id}", None),
          ("PUT", "/users/{id}/quota", {"quota_mb": 1}), ("PUT", "/default-quota", {"quota_mb": 1})]


@pytest.mark.parametrize("who", ["alice", "second"])
def test_only_the_pinned_super_admin_reaches_storage_endpoints(E, who):
    for m, path, body in ROUTES:
        r = E.c.request(m, "/api/admin/storage" + path.replace("{id}", E.ids["alice"]), json=body, headers=E.h(who))
        assert r.status_code == 404, (m, path)
    assert E.row("alice").get("storage_quota_bytes") is None and E.fake.tables["platform_settings"][0]["default_storage_quota_mb"] == DEFAULT_MB and not E.audit()


def test_signed_out_gets_401(E):
    for m, path, body in ROUTES:
        assert E.c.request(m, "/api/admin/storage" + path.replace("{id}", E.ids["alice"]), json=body).status_code == 401


def test_a_user_cannot_set_their_own_quota_through_any_public_route(E):
    before = E.row("alice").copy()
    for m, p in (("PUT", "/api/me"), ("PATCH", "/api/me"), ("POST", "/api/me"), ("PUT", f"/api/storage/users/{E.ids['alice']}/quota")):
        r = E.c.request(m, p, json={"quota_mb": 99999, "storage_quota_bytes": 10**12}, headers=E.h("alice"))
        assert r.status_code in (404, 405, 422), (m, p, r.status_code)
    assert E.row("alice") == before


def test_storage_pages_never_read_stored_files(E):
    E.get("/overview"); E.get("/users"); E.get(f"/users/{E.ids['alice']}")
    assert not [1 for m, p in E.fake.requests if "/storage/v1/object/" in p]


def test_unavailable_with_local_storage(E):
    E.ctx.settings.project_storage = "local"
    assert E.get("/overview").status_code == 409 and E.put("/default-quota", {"quota_mb": 5}).status_code == 409


# ----------------------------------------------------------------------------- overview
def test_overview_reports_real_totals_and_separates_configured_from_provider_capacity(E):
    o = E.get("/overview").json()
    assert o["usage"]["used_bytes"] == 700 + 300 + 5 * MB and o["usage"]["users_consuming"] == 2 and o["usage"]["users_total"] == 5 and o["usage"]["dataset_count"] == 3
    assert o["usage"]["average_per_consuming_user_bytes"] == round((1000 + 5 * MB) / 2) and o["usage"]["average_per_user_bytes"] == round((1000 + 5 * MB) / 5)
    assert o["quotas"]["default_quota_bytes"] == DEFAULT_MB * MB and o["quotas"]["allocated_bytes"] == 5 * DEFAULT_MB * MB
    assert o["limits"]["configured"]["default_quota_bytes"] == DEFAULT_MB * MB and o["limits"]["configured"]["max_upload_bytes"] == E.ctx.settings.max_upload_mb * MB
    assert o["limits"]["provider"] == {**o["limits"]["provider"], "declared_capacity_bytes": None, "measured": False, "over_allocated": False}
    assert "not a measurement" in o["limits"]["provider"]["note"] and o["growth"]


def test_declared_provider_capacity_is_flagged_as_declared_and_over_allocation_is_detected(E):
    E.ctx.settings.provider_storage_capacity_mb = 1000          # you declared a 1 GB plan; 5 users x 2000 MB are promised
    p = E.get("/overview").json()["limits"]["provider"]
    assert p["declared_capacity_bytes"] == 1000 * MB and p["measured"] is False and p["over_allocated"] is True
    E.put("/default-quota", {"quota_mb": 100})
    assert E.get("/overview").json()["limits"]["provider"]["over_allocated"] is False                      # 5 x 100 MB <= 1000 MB
    E.put("/default-quota", {"quota_mb": 0})                                                               # unlimited users can never be "within" capacity
    assert E.get("/overview").json()["limits"]["provider"]["over_allocated"] is True


# ----------------------------------------------------------------------------- per-user list
def test_user_list_shows_usage_quota_percent_and_status_with_filters_and_sorts(E):
    E.quota("alice", 1)                                                     # alice: 1000 B of 1 MB
    E.row("alice")["storage_quota_bytes"] = 1250     # (alice) tighten to 80% usage for the near-limit filter
    r = E.get("/users?search=alice").json()["items"][0]
    assert r["email"] == "alice@example.com" and r["state"] == "active" and r["used_bytes"] == 1000 and r["effective_quota_bytes"] == 1250 and r["percent_used"] == 80.0 and r["quota_source"] == "individual"
    names = lambda q: {i["email"].split("@")[0] for i in E.get("/users?" + q).json()["items"]}
    assert names("usage=near_limit") == {"alice"} and names("usage=custom") == {"alice"} and names("usage=empty") == {"boss", "second", "carol.smith"}
    assert E.get("/users?sort=used_desc").json()["items"][0]["email"] == "bob@example.com"
    assert E.get("/users?sort=percent_desc").json()["items"][0]["email"] == "alice@example.com"
    assert [i["email"] for i in E.get("/users?limit=2&offset=0&sort=email_asc").json()["items"]] == ["alice@example.com", "bob@example.com"]
    E.row("bob")["status"] = "suspended"
    assert names("state=suspended") == {"bob"}


@pytest.mark.parametrize("q", ["state=bogus", "usage=bogus", "sort=drop", "limit=0", "limit=500", "offset=-1"])
def test_bad_list_parameters_are_rejected(E, q):
    assert E.get("/users?" + q).status_code in (400, 422)


# ----------------------------------------------------------------------------- quota changes + audit
def test_changing_a_quota_is_audited_with_previous_and_new_values(E):
    r = E.quota("alice", 50, "  needs room  ")
    assert r.status_code == 200 and r.json()["individual_quota_bytes"] == 50 * MB and r.json()["effective_quota_bytes"] == 50 * MB and not r.json()["over_quota"]
    assert E.row("alice")["storage_quota_bytes"] == 50 * MB
    r = E.quota("alice", None)
    assert r.json()["individual_quota_bytes"] is None and r.json()["effective_quota_bytes"] == DEFAULT_MB * MB and r.json()["quota_source"] == "default"
    a1, a2 = E.audit()
    assert a1["event_type"] == "admin.storage.quota_set" and a1["actor_id"] == E.ids["boss"] and a1["entity_type"] == "user" and a1["entity_id"] == E.ids["alice"]
    assert a1["metadata"]["before"] == {"individual_quota_bytes": None, "effective_quota_bytes": DEFAULT_MB * MB, "used_bytes": 1000}
    assert a1["metadata"]["after"] == {"individual_quota_bytes": 50 * MB, "effective_quota_bytes": 50 * MB, "used_bytes": 1000} and a1["metadata"]["reason"] == "needs room"
    assert a2["metadata"]["before"]["individual_quota_bytes"] == 50 * MB and a2["metadata"]["after"]["individual_quota_bytes"] is None
    assert "alice@example.com" not in str(a1)


def test_lowering_a_quota_below_current_use_keeps_the_data_and_says_so(E):
    E.quota("bob", 1)                                                       # bob stores 5 MB
    r = E.quota("bob", 1).json()
    assert r["over_quota"] is True and r["used_bytes"] == 5 * MB and any(d["id"] == "d3" for d in E.fake.tables["datasets"])


@pytest.mark.parametrize("bad", [-1, 1048577, 10**12, "ten", 1.5, True])
def test_invalid_quota_values_are_rejected_and_change_nothing(E, bad):
    assert E.quota("alice", bad).status_code in (400, 422)
    assert E.row("alice").get("storage_quota_bytes") is None and not E.audit()


def test_unknown_malformed_and_deleted_users_are_404(E):
    assert E.put("/users/nope/quota", {"quota_mb": 5}).status_code == 404
    assert E.put(f"/users/{'0' * 8}-0000-0000-0000-{'0' * 12}/quota", {"quota_mb": 5}).status_code == 404
    assert E.get("/users/nope").status_code == 404
    E.row("carol")["status"] = "deleted"
    assert E.quota("carol", 5).status_code == 404 and not E.audit()


def test_a_failed_audit_blocks_the_quota_change(E, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("audit down")
    monkeypatch.setattr(E.ctx.audit, "record", boom)
    r = TestClient(E.app, raise_server_exceptions=False).put(f"/api/admin/storage/users/{E.ids['alice']}/quota", json={"quota_mb": 5}, headers=E.h("boss"))
    assert r.status_code >= 500 and E.row("alice").get("storage_quota_bytes") is None


def test_default_quota_change_is_audited_validated_and_applies_to_users_without_an_individual_quota(E):
    E.quota("alice", 7)
    r = E.put("/default-quota", {"quota_mb": 100, "reason": "plan change"})
    assert r.status_code == 200 and r.json()["quotas"]["default_quota_bytes"] == 100 * MB and E.fake.tables["platform_settings"][0]["default_storage_quota_mb"] == 100
    assert E.fake.tables["platform_settings"][0]["updated_by"] == E.ids["boss"]
    assert E.get(f"/users/{E.ids['bob']}").json()["effective_quota_bytes"] == 100 * MB and E.get(f"/users/{E.ids['alice']}").json()["effective_quota_bytes"] == 7 * MB
    a = [x for x in E.audit() if x["event_type"] == "admin.storage.default_quota_set"][0]
    assert a["metadata"]["before"] == {"default_quota_bytes": DEFAULT_MB * MB} and a["metadata"]["after"] == {"default_quota_bytes": 100 * MB} and a["metadata"]["reason"] == "plan change"
    for bad in (-5, 2_000_000, "x", None):
        assert E.put("/default-quota", {"quota_mb": bad}).status_code in (400, 422)
    assert E.fake.tables["platform_settings"][0]["default_storage_quota_mb"] == 100


# ----------------------------------------------------------------------------- enforcement on real uploads
def test_upload_is_refused_when_it_would_exceed_the_individual_quota_and_others_are_unaffected(E):
    E.quota("alice", 1)                                  # 1 MB, 1000 B already used
    r = post_csv(E, "alice", csv_bytes(1.2))
    assert r.status_code == 413 and "exceed your storage quota" in r.json()["error"]["title"]
    assert len(E.fake.tables["datasets"]) == 3
    assert small_upload(E, "bob").status_code == 200 and small_upload(E, "alice", "tiny.csv").status_code == 200   # bob (default 2000 MB) is fine; alice's small file still fits


def test_user_exactly_at_the_limit_cannot_upload_and_can_again_after_an_increase(E):
    E.row("alice")["storage_quota_bytes"] = 1000        # exactly full (bytes, set directly: the API works in whole MB)
    r = small_upload(E, "alice")
    assert r.status_code == 413 and "quota is full" in r.json()["error"]["title"]
    E.quota("alice", 5)                                  # an increase takes effect on the very next upload
    assert small_upload(E, "alice", "now-fits.csv").status_code == 200


def test_quota_decrease_takes_effect_immediately(E):
    assert small_upload(E, "alice", "one.csv").status_code == 200
    E.quota("alice", 0)
    r = small_upload(E, "alice", "two.csv")
    assert r.status_code == 413 and "turned off" in r.json()["error"]["title"]
    assert E.c.get("/api/projects", headers=E.h("alice")).status_code == 200            # her existing data is untouched and readable


def test_default_quota_governs_users_without_an_individual_one_and_zero_means_no_limit(E):
    E.row("alice")["storage_quota_bytes"] = None
    E.put("/default-quota", {"quota_mb": 1})
    assert post_csv(E, "alice", csv_bytes(1.2)).status_code == 413
    E.put("/default-quota", {"quota_mb": 0})
    r = post_csv(E, "alice", b"a,b\n1,2\n3,4\n")
    assert r.status_code == 200


def test_the_dashboard_reports_the_effective_quota(E):
    E.quota("alice", 25)
    assert E.c.get("/api/dashboard", headers=E.h("alice")).json()["totals"]["storage_quota_bytes"] == 25 * MB
    E.quota("alice", None)
    assert E.c.get("/api/dashboard", headers=E.h("alice")).json()["totals"]["storage_quota_bytes"] == DEFAULT_MB * MB
