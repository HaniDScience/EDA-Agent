"""Stage 6: platform settings. The backend runs for real; each test changes a setting through the super-admin API and then checks the
behaviour it governs. (Sign-up blocking is a database trigger: it is tested on a real Postgres in tests/pg.)"""
import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.sample import make_demo
from test_admin_users import build as build_base
from test_auth import token

ROW = {"id": 1, "registration_enabled": True, "google_auth_enabled": True, "max_upload_mb": 200, "default_storage_quota_mb": 2000, "online_timeout_seconds": 300,
       "maintenance_mode": False, "maintenance_message": "EDA Analyst is undergoing maintenance. Please try again shortly.", "account_deletion_grace_days": 30,
       "activity_log_retention_days": 365, "ai_analyst_enabled": True, "report_export_enabled": True, "demo_enabled": True, "updated_by": None, "updated_at": "2026-01-01T00:00:00Z"}


@pytest.fixture
def E(tmp_path):
    e = build_base(tmp_path)
    e.fake.tables["platform_settings"].append(dict(ROW))
    e.fake.rpc["admin_overview"] = {"users": {}, "datasets": {}}
    e.fake.tables["datasets"].clear()
    e.cfg = lambda: e.c.get("/api/config").json()
    e.get = lambda who="boss": e.c.get("/api/admin/settings", headers=e.h(who))
    e.patch = lambda body, who="boss": e.c.patch("/api/admin/settings", json=body, headers=e.h(who))
    e.stored = lambda: e.fake.tables["platform_settings"][0]
    e.audit = lambda: [r for r in e.fake.tables["activity_events"] if r["event_type"] == "admin.settings.update"]
    e.oauth = lambda who: {"Authorization": "Bearer " + token(e.ids[who], amr=[{"method": "oauth", "timestamp": int(time.time())}])}
    return e


def csv_bytes(mb: float) -> bytes:
    line = "1," + "x" * 90 + "\n"
    return ("a,b\n" + line * int(mb * 1048576 / len(line))).encode()


def upload(E, who, data, name="u.csv"):
    return E.c.post("/api/datasets", files={"file": (name, data, "text/csv")}, headers=E.h(who))


# ----------------------------------------------------------------------------- authorization
@pytest.mark.parametrize("who", ["alice", "second"])
def test_only_the_pinned_super_admin_reads_or_changes_settings(E, who):
    assert E.get(who).status_code == 404
    assert E.patch({"maintenance_mode": True}, who).status_code == 404
    assert E.stored()["maintenance_mode"] is False and not E.audit()


def test_signed_out_gets_401(E):
    assert E.c.get("/api/admin/settings").status_code == 401 and E.c.patch("/api/admin/settings", json={"demo_enabled": False}).status_code == 401


def test_the_page_describes_enforced_external_and_not_yet_enforced_settings_separately(E):
    r = E.get().json()
    keys = {d["key"] for d in r["definitions"]}
    assert keys == {"registration_enabled", "google_auth_enabled", "maintenance_mode", "maintenance_message", "max_upload_mb", "default_storage_quota_mb", "account_deletion_grace_days",
                    "online_timeout_seconds", "ai_analyst_enabled", "report_export_enabled", "demo_enabled"} and all(d["how"] for d in r["definitions"])
    ext = {x["key"]: x for x in r["external"]}
    assert {"ai_provider", "google_provider", "session_lifetime", "email_delivery", "max_upload_ceiling"} <= set(ext)
    assert "Supabase dashboard" in ext["session_lifetime"]["where"] and ext["ai_provider"]["state"] == "not configured"
    assert r["not_enforced"][0]["key"] == "activity_log_retention_days" and "activity_log_retention_days" not in r["values"]
    assert r["bounds"]["max_upload_mb"] == [1, E.ctx.settings.max_upload_mb]


# ----------------------------------------------------------------------------- validation
BAD = [{"max_upload_mb": 0}, {"max_upload_mb": 201}, {"max_upload_mb": "5"}, {"max_upload_mb": True}, {"max_upload_mb": 1.5},
       {"default_storage_quota_mb": -1}, {"default_storage_quota_mb": 2_000_000}, {"online_timeout_seconds": 10}, {"online_timeout_seconds": 10**6},
       {"account_deletion_grace_days": 0}, {"account_deletion_grace_days": 366}, {"registration_enabled": "yes"}, {"maintenance_mode": 1},
       {"maintenance_message": "   "}, {"maintenance_message": "x" * 2001}, {"nonexistent": 1}, {"role": "admin"}, {"updated_by": "x"}, {"id": 2}, {}]


@pytest.mark.parametrize("body", BAD, ids=lambda b: str(b)[:40])
def test_invalid_values_unknown_fields_and_empty_requests_are_rejected_and_change_nothing(E, body):
    assert E.patch(body).status_code == 422
    assert E.stored() == ROW and not E.audit()


def test_upload_limit_cannot_exceed_the_server_ceiling_and_the_error_says_how_to_raise_it(E):
    r = E.patch({"max_upload_mb": E.ctx.settings.max_upload_mb + 1})
    assert r.status_code == 422 and "MAX_UPLOAD_MB" in str(r.json())


def test_message_is_trimmed_and_control_characters_removed(E):
    E.patch({"maintenance_message": "  Back at 5\x00pm\x07  "})
    assert E.stored()["maintenance_message"] == "Back at 5pm"


# ----------------------------------------------------------------------------- audit
def test_every_change_is_audited_with_previous_and_new_values_of_only_what_changed(E):
    r = E.patch({"maintenance_mode": True, "max_upload_mb": 50, "demo_enabled": True, "reason": "  planned upgrade "})   # demo_enabled is unchanged
    assert r.status_code == 200 and r.json()["changed"] == ["maintenance_mode", "max_upload_mb"]
    (a,) = E.audit()
    assert a["actor_id"] == E.ids["boss"] and a["entity_type"] == "platform_settings" and a["metadata"]["reason"] == "planned upgrade"
    assert a["metadata"]["before"] == {"maintenance_mode": False, "max_upload_mb": 200} and a["metadata"]["after"] == {"maintenance_mode": True, "max_upload_mb": 50}
    assert E.stored()["updated_by"] == E.ids["boss"] and E.stored()["updated_at"] != ROW["updated_at"]
    assert r.json()["updated_by"] == E.row("boss")["email"]


def test_sending_current_values_is_a_no_op_that_writes_nothing(E):
    r = E.patch({"max_upload_mb": 200, "demo_enabled": True})
    assert r.status_code == 200 and r.json()["changed"] == [] and not E.audit() and E.stored()["updated_by"] is None


def test_a_failed_audit_blocks_the_change(E, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("audit down")
    monkeypatch.setattr(E.ctx.audit, "record", boom)
    r = TestClient(E.app, raise_server_exceptions=False).patch("/api/admin/settings", json={"maintenance_mode": True}, headers=E.h("boss"))
    assert r.status_code >= 500 and E.stored()["maintenance_mode"] is False


def test_audit_text_never_contains_emails_or_secrets(E):
    E.patch({"maintenance_message": "Back soon", "ai_analyst_enabled": False})
    assert "@example.com" not in str(E.audit()[0]["metadata"])


# ----------------------------------------------------------------------------- maintenance mode
def test_maintenance_refuses_everyone_but_the_super_admin_immediately_and_lifts_without_a_restart(E):
    assert E.c.get("/api/me", headers=E.h("alice")).status_code == 200
    E.patch({"maintenance_mode": True, "maintenance_message": "Upgrading the database."})
    for who in ("alice", "second"):                                   # a regular user and a non-pinned administrator
        r = E.c.get("/api/me", headers=E.h(who))
        assert r.status_code == 503 and r.json()["error"]["code"] == "maintenance" and r.json()["error"]["title"] == "Upgrading the database."
        assert E.c.get("/api/projects", headers=E.h(who)).status_code == 503
        assert upload(E, who, b"a,b\n1,2\n").status_code == 503
    assert E.c.post("/api/datasets/demo").status_code == 503             # signed-out visitors too
    assert E.c.get("/api/me", headers=E.h("boss")).status_code == 200 and E.get().status_code == 200     # the super admin keeps working
    assert E.c.get("/api/health").status_code == 200
    c = E.cfg()["platform"]["maintenance"]
    assert c == {"enabled": True, "message": "Upgrading the database."}                                  # the app shell can show it
    E.patch({"maintenance_mode": False})
    assert E.c.get("/api/me", headers=E.h("alice")).status_code == 200 and E.cfg()["platform"]["maintenance"] == {"enabled": False, "message": ""}


def test_maintenance_does_not_leak_through_the_admin_panel_to_others(E):
    E.patch({"maintenance_mode": True})
    assert E.c.get("/api/admin/settings", headers=E.h("alice")).status_code == 404       # still hidden, not 503


# ----------------------------------------------------------------------------- registration / Google
def test_registration_and_google_flags_reach_the_sign_in_page_through_the_public_config(E):
    p = E.cfg()["platform"]
    assert p["registration_enabled"] is True and p["google_auth_enabled"] is True
    E.patch({"registration_enabled": False, "google_auth_enabled": False})
    p = E.cfg()["platform"]
    assert p["registration_enabled"] is False and p["google_auth_enabled"] is False
    assert E.c.get("/api/config").status_code == 200 and "secret" not in str(E.cfg()).lower()


def test_google_sessions_are_refused_when_google_is_off_but_password_sessions_are_not(E):
    assert E.c.get("/api/me", headers=E.oauth("alice")).status_code == 200
    E.patch({"google_auth_enabled": False})
    r = E.c.get("/api/me", headers=E.oauth("alice"))
    assert r.status_code == 403 and r.json()["error"]["code"] == "google_disabled"
    assert E.c.get("/api/me", headers=E.h("alice")).status_code == 200               # same user with a password session
    assert E.c.get("/api/me", headers=E.oauth("boss")).status_code == 200            # the pinned super admin can never be locked out
    assert E.c.get("/api/me", headers=E.oauth("second")).status_code == 403          # a non-pinned admin can
    E.patch({"google_auth_enabled": True})
    assert E.c.get("/api/me", headers=E.oauth("alice")).status_code == 200


# ----------------------------------------------------------------------------- upload limit
def test_the_upload_limit_is_enforced_by_the_backend_and_changes_without_a_restart(E):
    assert E.cfg()["limits"]["max_upload_mb"] == 200
    E.patch({"max_upload_mb": 1})
    assert E.cfg()["limits"]["max_upload_mb"] == 1
    r = upload(E, "alice", csv_bytes(1.3))
    assert r.status_code == 413 and "1 MB limit" in r.json()["error"]["title"] and not E.fake.tables["datasets"]
    E.patch({"max_upload_mb": 2})
    assert upload(E, "alice", csv_bytes(1.3)).status_code == 200


# ----------------------------------------------------------------------------- default quota (overrides preserved)
def test_default_quota_applies_to_users_without_an_override_and_overrides_are_preserved(E):
    E.row("alice")["storage_quota_bytes"] = 5 * 1048576                              # alice has an individual quota
    E.patch({"default_storage_quota_mb": 1})
    assert upload(E, "bob", csv_bytes(1.3)).status_code == 413                        # bob: the new default (1 MB) governs
    assert upload(E, "alice", csv_bytes(1.3)).status_code == 200                      # alice: her 5 MB override still governs
    assert E.row("alice")["storage_quota_bytes"] == 5 * 1048576                      # and was not touched
    assert E.patch({"default_storage_quota_mb": 0}).status_code == 200 and upload(E, "bob", csv_bytes(1.3)).status_code == 200   # 0 = no limit


# ----------------------------------------------------------------------------- grace period and online window
def test_the_grace_period_setting_governs_new_scheduled_deletions_only(E):
    E.patch({"account_deletion_grace_days": 7})
    r = E.c.post(f"/api/admin/users/{E.ids['alice']}/delete", json={"confirm_email": "alice@example.com"}, headers=E.h("boss"))
    assert r.status_code == 200
    due = datetime.fromisoformat(E.row("alice")["deletion_scheduled_for"].replace("Z", "+00:00"))
    assert 6.9 < (due - datetime.now(timezone.utc)).total_seconds() / 86400 < 7.1
    E.patch({"account_deletion_grace_days": 90})
    assert datetime.fromisoformat(E.row("alice")["deletion_scheduled_for"].replace("Z", "+00:00")) == due     # already-scheduled deletions keep their date


def test_the_online_window_setting_reaches_the_overview_query(E):
    E.patch({"online_timeout_seconds": 600})
    r = E.c.get("/api/admin/overview", headers=E.h("boss")).json()
    assert r["online_timeout_seconds"] == 600 and E.fake.rpc_calls[-1] == ("admin_overview", {"p_online_seconds": 600})


# ----------------------------------------------------------------------------- features
def _dataset(E, who="alice"):
    r = upload(E, who, make_demo(80).to_csv(index=False).encode(), "ai.csv")
    assert r.status_code == 200, r.text
    ds = r.json()["id"]
    for _ in range(240):
        if E.c.get(f"/api/datasets/{ds}/status", headers=E.h(who)).json()["status"] in {"done", "error"}:
            break
        time.sleep(0.25)
    return ds


def test_ai_analyst_switch_refuses_the_assistant_and_falls_back_to_rule_based_text(E):
    ds = _dataset(E)
    ask = lambda: E.c.post(f"/api/datasets/{ds}/assistant", json={"question": "What should I investigate first?", "history": []}, headers=E.h("alice"))
    assert ask().status_code == 200
    E.patch({"ai_analyst_enabled": False})
    r = ask()
    assert r.status_code == 403 and r.json()["error"]["code"] == "feature_disabled" and "AI Analyst" in r.json()["error"]["title"]
    assert E.cfg()["ai"]["enabled"] is False and E.cfg()["ai"]["switched_off"] is True and E.cfg()["platform"]["features"]["ai_analyst"] is False
    assert E.c.post(f"/api/datasets/{ds}/explain", json={"page": "overview"}, headers=E.h("alice")).status_code == 200      # explanations still work (rule-based)
    E.patch({"ai_analyst_enabled": True})
    assert ask().status_code == 200


def test_switching_ai_off_stops_calls_to_the_external_provider(E):
    class Spy:
        name, model, available = "spy", "m", True
        calls = 0
        def complete(self, *a, **k):
            Spy.calls += 1
            return "AI TEXT"
    E.ctx.provider = Spy()
    ds = _dataset(E)
    E.patch({"ai_analyst_enabled": False})
    Spy.calls = 0
    for page in ("overview", "quality"):
        E.c.post(f"/api/datasets/{ds}/explain", json={"page": page}, headers=E.h("alice"))
    E.c.post(f"/api/datasets/{ds}/report", json={"format": "html"}, headers=E.h("alice"))
    assert Spy.calls == 0, "no external AI call may happen while the AI Analyst is off"


def test_report_export_switch(E):
    ds = _dataset(E)
    assert E.c.post(f"/api/datasets/{ds}/report", json={"format": "html"}, headers=E.h("alice")).status_code == 200
    E.patch({"report_export_enabled": False})
    r = E.c.post(f"/api/datasets/{ds}/report", json={"format": "html"}, headers=E.h("alice"))
    assert r.status_code == 403 and r.json()["error"]["code"] == "feature_disabled"
    assert E.c.get(f"/api/projects/{ds}", headers=E.h("alice")).status_code == 200      # nothing else is affected


def test_demo_switch_refuses_the_demo_for_visitors_and_for_users(E):
    assert E.c.post("/api/datasets/demo").status_code == 200
    E.patch({"demo_enabled": False})
    assert E.c.post("/api/datasets/demo").status_code == 403 and E.c.post("/api/datasets/demo", headers=E.h("alice")).status_code == 403
    from app.projects.demo import DEMO_ID
    assert E.c.get(f"/api/datasets/{DEMO_ID}/status").status_code == 403
    assert E.cfg()["auth"]["demo_public"] is False
    E.patch({"demo_enabled": True})
    assert E.c.get(f"/api/datasets/{DEMO_ID}/status").status_code == 200


# ----------------------------------------------------------------------------- freshness / failure behaviour
def test_changes_apply_at_once_here_and_are_noticed_after_the_cache_window_elsewhere(E):
    E.ctx.platform.ttl = 60.0
    E.patch({"demo_enabled": False})                                   # this process: the cache is cleared by the change itself
    assert E.cfg()["platform"]["features"]["demo"] is False
    E.stored()["demo_enabled"] = True                                  # "another instance" changes the row directly
    assert E.cfg()["platform"]["features"]["demo"] is False            # still cached for up to SETTINGS_CACHE_SECONDS
    E.ctx.platform.ttl = 0.0
    assert E.cfg()["platform"]["features"]["demo"] is True


def test_if_the_settings_cannot_be_read_the_last_known_values_keep_applying(E):
    E.patch({"maintenance_mode": True})
    assert E.c.get("/api/me", headers=E.h("alice")).status_code == 503
    E.ctx.platform.ttl = 0.0
    E.fake.tables.pop("platform_settings")                             # reads now fail / return nothing useful
    E.ctx.rest = None
    E.ctx.platform.rest = type("Broken", (), {"select": staticmethod(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down")))})()
    assert E.c.get("/api/me", headers=E.h("alice")).status_code == 503      # still in maintenance
    assert E.c.get("/api/health").status_code == 200
