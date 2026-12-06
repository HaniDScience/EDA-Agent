"""Stage 7: system monitoring. The backend runs for real (real requests are timed by the real middleware); Supabase is an in-process fake.
The SQL behind the platform-wide half is tested on a real Postgres in tests/pg; here the fake's `admin_monitoring_platform` returns a canned
result, so these tests prove how the numbers are *carried and labelled*, not the SQL."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from app.admin import monitoring as mon
from app.core.metrics import Metrics, percentile
from test_admin_users import build as build_base

PLATFORM = {"since": "2026-01-01T00:00:00Z", "bucket": "hour", "series": [{"at": "2026-01-01T00:00:00Z", "uploads": 2, "upload_bytes": 10, "analyses_ready": 1, "analyses_failed": 1,
                                                                          "signups": 0, "active_users": 1}],
            "window": {"uploads": 2, "analyses_ready": 1, "analyses_failed": 1, "analysis_seconds_avg": 3.2, "analysis_seconds_p50": 3.0, "analysis_seconds_p95": 5.0},
            "now": {"analyzing": 0, "stuck_analyzing": 0, "online_users": 1, "seen_24h": 2, "users_active": 5}, "database": {"size_bytes": 1000, "connections": 4, "rows": {"profiles": 5}}}


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def E(tmp_path):
    e = build_base(tmp_path)
    e.fake.rpc["admin_monitoring_platform"] = PLATFORM
    e.fake.rpc["admin_overview"] = {"users": {}, "datasets": {}}
    e.fake.tables["platform_settings"].append({"id": 1, "registration_enabled": True, "google_auth_enabled": True, "max_upload_mb": 200, "default_storage_quota_mb": 2000,
                                                "online_timeout_seconds": 300, "maintenance_mode": False, "maintenance_message": "m", "account_deletion_grace_days": 30,
                                                "ai_analyst_enabled": True, "report_export_enabled": True, "demo_enabled": True})
    e.quiet = TestClient(e.app, raise_server_exceptions=False)
    e.get = lambda path, who="boss": e.c.get("/api/admin/monitoring/" + path, headers=e.h(who))
    e.summary = lambda rng="24h": e.get(f"summary?range={rng}").json()
    e.audit = lambda: [r for r in e.fake.tables["activity_events"] if r["event_type"].startswith("admin.monitoring.")]
    mon._last_view.clear()
    return e


# ----------------------------------------------------------------------------- the collector itself (injected clock: no sleeping)
def test_counts_status_classes_and_latency_per_route_template():
    c = Clock(); m = Metrics(clock=c)
    for ms, st in ((8, 200), (40, 200), (300, 404), (900, 500)):
        m.record_request("GET", "/api/datasets/{ds_id}", st, ms)
    c.t += 5
    s = m.snapshot(3600)
    t = s["totals"]
    assert (t["requests"], t["errors_4xx"], t["errors_5xx"]) == (4, 1, 1) and t["error_rate_5xx"] == 0.25
    assert s["routes"] == [{"route": "/api/datasets/{ds_id}", "requests": 4, "errors_5xx": 1, "avg_ms": 312.0, "max_ms": 900}]
    assert sum(p["requests"] for p in s["series"]) == 4


def test_percentiles_are_estimates_from_a_histogram_and_empty_means_none():
    assert percentile([0] * 12, 0.95) is None
    h = [0] * 12; h[3] = 100                     # everything in the 25-50 ms bucket
    assert 25 <= percentile(h, 0.5) <= 50 and 25 <= percentile(h, 0.95) <= 50
    h = [0] * 12; h[0] = 95; h[7] = 5            # 5% of requests are 500-1000 ms
    assert percentile(h, 0.5) <= 5 and 500 <= percentile(h, 0.99) <= 1000


def test_history_starts_when_the_process_started_never_earlier():
    c = Clock(); m = Metrics(clock=c); m.record_request("GET", "/api/x", 200, 5); c.t += 300
    s = m.snapshot(86400)
    assert s["covered_seconds"] == 300 and s["series"][0]["at"] > m.started_at - s["step_seconds"] and s["series"][-1]["at"] <= c.t
    assert len(s["series"]) <= 2, "a 24 h window must not be padded with hours before the process existed"


def test_old_buckets_are_dropped_after_the_retention_window():
    c = Clock(); m = Metrics(clock=c, retention_seconds=3600)
    m.record_request("GET", "/api/x", 200, 5); c.t += 7200; m.record_request("GET", "/api/x", 200, 5)
    assert m.snapshot(3600)["totals"]["requests"] == 1 and len(m._buckets) == 1


def test_error_log_is_bounded_and_filters_work():
    m = Metrics(error_capacity=3)
    for i in range(5):
        m.record_request("POST", f"/api/r{i}", 500, 1, exception="ValueError")
    m.record_error("analysis", code="analysis_failed", detail="The analysis failed")
    out = m.errors()
    assert out["held"] == 3 and out["total"] == 3 and out["items"][0]["kind"] == "analysis"
    assert [e["route"] for e in m.errors(kind="request")["items"]] == ["/api/r4", "/api/r3"] and m.errors(route="R3")["total"] == 1
    assert m.errors(status="502")["total"] == 0 and m.clear_errors() == 3 and m.errors()["total"] == 0


def test_distinct_users_are_counted_but_ids_never_returned():
    m = Metrics()
    for u in ("u1", "u2", "u1"):
        m.seen_user(u)
    s = m.snapshot(3600)
    assert s["totals"]["distinct_users"] == 2 and "u1" not in json.dumps(s)


def test_process_samples_are_real_readings_or_absent():
    m = Metrics(); m.sample_process("."); time.sleep(0.05); s = m.sample_process(".")
    assert s["rss_mb"] > 1 and 0 <= s["cpu_percent"] and s["threads"] >= 1 and 0 < s["disk_used_percent"] <= 100
    assert m.snapshot(3600)["resources"][-1]["rss_mb"] == s["rss_mb"]


# ----------------------------------------------------------------------------- authorization
@pytest.mark.parametrize("path", ["summary", "errors"])
@pytest.mark.parametrize("who", ["alice", "second"])
def test_only_the_pinned_super_admin_reaches_monitoring(E, path, who):
    assert E.get(path, who).status_code == 404
    assert E.c.post("/api/admin/monitoring/errors/clear", json={}, headers=E.h(who)).status_code == 404
    assert not E.audit()


def test_signed_out_gets_401_everywhere(E):
    assert E.c.get("/api/admin/monitoring/summary").status_code == 401 and E.c.get("/api/admin/monitoring/errors").status_code == 401
    assert E.c.post("/api/admin/monitoring/errors/clear", json={}).status_code == 401


def test_a_forged_or_expired_token_gets_401(E):
    assert E.c.get("/api/admin/monitoring/summary", headers={"Authorization": "Bearer nonsense"}).status_code == 401


# ----------------------------------------------------------------------------- real requests are counted and labelled
def test_summary_separates_instance_from_platform_and_says_what_each_is(E):
    s = E.summary()
    assert s["instance"]["scope"] == "this server instance only" and s["instance"]["persistent"] is False and s["instance"]["started_at"]
    assert s["platform"]["scope"] == "whole platform (database)" and s["platform"]["available"] is True
    assert s["platform"]["window"]["uploads"] == 2 and s["platform"]["database"]["connections"] == 4
    assert s["health"]["status"] == "ok" and s["instance"]["live"]["database"]["status"] == "ok" and s["instance"]["live"]["storage"]["status"] == "ok"


def test_real_requests_show_up_by_route_template_not_by_url(E):
    for _ in range(3):
        E.c.get("/api/config")
    E.c.get("/api/datasets/some-private-id/status", headers=E.h("alice"))
    s = E.summary()["instance"]
    routes = {r["route"]: r for r in s["routes"]}
    assert routes["/api/config"]["requests"] == 3
    assert "some-private-id" not in json.dumps(s) and any("{" in r for r in routes if "datasets" in r)
    assert s["totals"]["requests"] >= 4


def test_monitoring_polling_does_not_count_as_traffic(E):
    before = E.summary()["instance"]["totals"]["requests"]
    for _ in range(5):
        E.summary()
    assert E.summary()["instance"]["totals"]["requests"] == before


def test_request_id_header_is_returned_and_unmatched_paths_share_one_label(E):
    assert len(E.c.get("/api/config").headers["x-request-id"]) == 12
    E.c.get("/api/nope-1"); E.c.get("/api/nope-2")
    r = {x["route"]: x for x in E.summary()["instance"]["routes"]}
    assert r["(unmatched)"]["requests"] == 2 and "/api/nope-1" not in r


def test_distinct_signed_in_users_are_counted_on_this_instance(E):
    for who in ("alice", "bob", "alice"):
        E.c.get("/api/projects", headers=E.h(who))
    assert E.summary()["instance"]["totals"]["distinct_users"] >= 2


def test_a_server_error_is_logged_with_its_class_only_never_its_message(E):
    def boom(n: str):
        raise RuntimeError("secret dataset value 4111-1111")
    from fastapi.routing import APIRoute
    E.app.router.routes.insert(0, APIRoute("/api/boom/{n}", boom, methods=["GET"]))  # (before the SPA catch-all that exists when a frontend build is present)
    r = E.quiet.get("/api/boom/42")
    assert r.status_code == 500
    s = E.summary()["instance"]
    assert s["totals"]["errors_5xx"] == 1
    log = E.get("errors").json()
    e = log["items"][0]
    assert (e["kind"], e["route"], e["status"], e["exception"], e["method"]) == ("request", "/api/boom/{n}", 500, "RuntimeError", "GET")
    assert e["request_id"] == r.headers.get("x-request-id") or e["request_id"]
    blob = json.dumps(log) + json.dumps(s)
    assert "secret dataset value" not in blob and "4111" not in blob and "/api/boom/42" not in blob


def test_a_failed_background_analysis_appears_in_the_error_log_without_details(E):
    E.ctx.projects.metrics.record_error("analysis", code="analysis_failed", detail="The analysis failed")
    items = E.get("errors?kind=analysis").json()["items"]
    assert items[0]["kind"] == "analysis" and items[0]["detail"] == "The analysis failed"


def test_validation_of_filters_and_ranges(E):
    assert E.get("summary?range=2y").status_code == 422 and E.get("errors?range=nope").status_code == 422
    assert E.get("errors?kind=bogus").status_code == 422 and E.get("errors?status=404").status_code == 422
    assert E.get("errors?limit=0").status_code == 422 and E.get("errors?limit=500").status_code == 422


def test_ranges_longer_than_the_instance_keeps_are_flagged_not_stretched(E):
    d = E.summary("7d")["instance"]
    assert d["limited_to_seconds"] == 86400 and d["window_seconds"] == 86400 and d["covered_seconds"] <= 86400
    assert E.summary("1h")["instance"]["limited_to_seconds"] is None


# ----------------------------------------------------------------------------- health
def test_database_outage_is_reported_and_the_instance_half_still_works(E):
    E.fake.fail_prefixes = ["/rest/v1/"]
    s = E.summary()
    assert s["instance"]["live"]["database"]["status"] == "error" and s["instance"]["live"]["storage"]["status"] == "ok"
    assert s["health"]["status"] == "degraded" and any("database" in r for r in s["health"]["reasons"])
    assert s["platform"]["available"] is False and s["platform"]["error"] and s["instance"]["totals"] is not None


def test_everything_down_is_down(E):
    E.fake.fail_prefixes = ["/rest/v1/", "/storage/v1/"]
    assert E.summary()["health"]["status"] == "down"


def test_a_high_server_error_rate_degrades_health_but_only_with_enough_traffic(E):
    for _ in range(5):
        E.ctx.metrics.record_request("GET", "/api/x", 500, 5)
    assert E.summary()["health"]["status"] == "ok", "5 requests is too few to call a rate"
    for _ in range(30):
        E.ctx.metrics.record_request("GET", "/api/x", 500, 5)
    h = E.summary()["health"]
    assert h["status"] == "degraded" and any("server error" in r for r in h["reasons"])


def test_slow_responses_degrade_health(E):
    for _ in range(30):
        E.ctx.metrics.record_request("GET", "/api/slow", 200, 4000)
    assert any("Slow" in r for r in E.summary()["health"]["reasons"])


def test_probes_leave_a_real_latency_history(E):
    mon.probe(E.ctx); mon.probe(E.ctx)
    p = E.summary()["instance"]["probes"]
    assert len(p["database"]) >= 2 and all(x["ok"] and x["ms"] >= 0 for x in p["database"] + p["storage"])


# ----------------------------------------------------------------------------- AI provider status
class Prov:
    name, model, available = "anthropic", "m1", True

    def __init__(self, fail=False):
        self.fail = fail

    def complete(self, *a, **k):
        if self.fail:
            raise TimeoutError("upstream said: my key sk-ant-123 is wrong")
        return "ok"


def test_ai_not_configured_is_not_reported_as_healthy(E):
    a = E.summary()["instance"]["ai"]
    assert a["state"] == "not_configured" and a["key_configured"] is False and a["live_probe"] is False


def test_ai_idle_ok_failing_and_switched_off_come_from_real_calls(E):
    E.ctx.provider = Prov()
    assert E.summary()["instance"]["ai"]["state"] == "idle"
    E.ctx.active_provider().complete("s", [])
    a = E.summary()["instance"]["ai"]
    assert a["state"] == "ok" and a["calls_since_start"] == 1 and a["last_ok_at"] and a["provider"] == "anthropic"
    E.ctx.provider = Prov(fail=True)
    with pytest.raises(TimeoutError):
        E.ctx.active_provider().complete("s", [])
    s = E.summary()["instance"]
    assert s["ai"]["state"] == "failing" and s["ai"]["last_error_type"] == "TimeoutError" and s["totals"]["ai_errors"] == 1
    assert "sk-ant" not in json.dumps(s) + json.dumps(E.get("errors?kind=ai").json())
    E.fake.tables["platform_settings"][0]["ai_analyst_enabled"] = False; E.ctx.platform.invalidate()
    assert E.summary()["instance"]["ai"]["state"] == "switched_off"
    calls = E.summary()["instance"]["ai"]["calls_since_start"]
    E.ctx.active_provider().complete("s", []) if E.ctx.active_provider().available else None
    assert E.summary()["instance"]["ai"]["calls_since_start"] == calls, "with the AI off no external call is made or counted"


def test_ai_calls_and_latency_appear_in_the_totals(E):
    E.ctx.provider = Prov()
    for _ in range(3):
        E.ctx.active_provider().complete("s", [])
    t = E.summary()["instance"]["totals"]
    assert t["ai_calls"] == 3 and t["ai_avg_ms"] is not None


# ----------------------------------------------------------------------------- audit
def test_viewing_the_error_log_is_audited_once_per_window_not_on_every_refresh(E):
    for _ in range(4):
        assert E.get("errors?range=1h&kind=request").status_code == 200
    ev = E.audit()
    assert len(ev) == 1 and ev[0]["event_type"] == "admin.monitoring.errors_viewed" and ev[0]["actor_id"] == E.ids["boss"]
    assert ev[0]["metadata"]["after"] == {"range": "1h", "kind": "request", "status": None}


def test_clearing_the_error_log_is_audited_first_with_the_count_and_empties_it(E):
    for _ in range(3):
        E.ctx.metrics.record_error("request", route="/api/x", status=500)
    r = E.c.post("/api/admin/monitoring/errors/clear", json={"reason": "noise from a test"}, headers=E.h("boss"))
    assert r.json() == {"cleared": 3}
    ev = [x for x in E.audit() if x["event_type"] == "admin.monitoring.errors_cleared"]
    assert ev[0]["metadata"]["before"] == {"entries": 3} and ev[0]["metadata"]["reason"] == "noise from a test"
    assert E.get("errors").json()["total"] == 0


def test_a_failed_audit_blocks_clearing_and_viewing(E, monkeypatch):
    E.ctx.metrics.record_error("request", route="/api/x", status=500)
    def boom(*a, **k):
        raise RuntimeError("audit down")
    monkeypatch.setattr(E.ctx.audit, "record", boom)
    assert E.quiet.post("/api/admin/monitoring/errors/clear", json={}, headers=E.h("boss")).status_code >= 500
    assert E.ctx.metrics.errors()["held"] == 1
    assert E.quiet.get("/api/admin/monitoring/errors", headers=E.h("boss")).status_code >= 500


def test_clear_rejects_unknown_fields(E):
    assert E.c.post("/api/admin/monitoring/errors/clear", json={"all": True}, headers=E.h("boss")).status_code == 422


def test_nothing_sensitive_leaves_the_monitoring_api(E):
    E.c.get("/api/projects", headers=E.h("alice"))
    blob = json.dumps(E.summary()) + json.dumps(E.get("errors").json())
    tok = E.h("boss")["Authorization"].removeprefix("Bearer ")
    for bad in ("alice@example.com", "boss@", tok, E.ids["alice"], "secret-salaries", "service_role", "SUPABASE_SERVICE"):
        assert bad not in blob, bad


# ----------------------------------------------------------------------------- background sampler
def test_sampler_thread_collects_real_readings_and_stops(E):
    E.ctx.settings.metrics_sample_seconds = 0.05
    E.ctx.settings.metrics_probe_seconds = 0.05
    sm = mon.Sampler(E.ctx); sm.start(); time.sleep(0.6); sm.stop()
    snap = E.ctx.metrics.snapshot(3600)
    assert len(snap["resources"]) >= 3 and len(snap["probes"]["database"]) >= 1


def test_sampler_is_off_when_disabled(E):
    E.ctx.settings.metrics_sample_seconds = 0
    sm = mon.Sampler(E.ctx); sm.start()
    assert sm._thread is None


# ----------------------------------------------------------------------------- server logs
def _boom_app(E):
    from fastapi.routing import APIRoute
    def boom(n: str):
        raise ValueError("could not parse 'salary=98765' in row 4")
    E.app.router.routes.insert(0, APIRoute("/api/boom2/{n}", boom, methods=["GET"]))


def test_production_logs_carry_the_exception_class_and_place_but_never_its_message(E, caplog, capsys):
    E.ctx.settings.app_env = "production"
    _boom_app(E)
    with caplog.at_level("ERROR"):
        assert E.quiet.get("/api/boom2/1").status_code == 500
    out = caplog.text + capsys.readouterr().err
    assert "ValueError" in out and "salary" not in out and "98765" not in out


def test_the_500_answer_never_includes_the_message_in_production(E):
    E.ctx.settings.app_env = "production"
    _boom_app(E)
    body = E.quiet.get("/api/boom2/1").text
    assert "salary" not in body and "ValueError" in body


def test_reading_the_error_log_repeatedly_never_alters_what_is_stored(E):
    for _ in range(3):
        E.ctx.metrics.record_error("request", route="/api/x", status=500, exception="ValueError")
    first = E.get("errors").json()
    for q in ("errors", "errors?route=x", "errors?kind=request&range=1h", "errors"):   # (a filter on time runs over the stored timestamps each time)
        r = E.get(q)
        assert r.status_code == 200 and r.json()["total"] == 3
    assert E.get("errors").json()["items"] == first["items"] and all(isinstance(e["at"], float) for e in E.ctx.metrics._errors)
