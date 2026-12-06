"""Phase 4: projects and files stored in Supabase (Postgres rows + private Storage), per-user quota, the client dashboard, and the
import of pre-account local projects. The Supabase side is an in-process fake that records exactly what the backend writes."""
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.auth.service import AuthService
from app.main import create_app
from app.persistence.supabase_store import SupabaseProjectRepository, SupabaseArtifactStore
from app.persistence.projects import ProjectRecord, utcnow
from app.sample import make_demo
from fake_supabase import SERVICE, FakeSupabase
from test_auth import FakeProfiles, JWK, ISS, JwtVerifier, make_settings, token


def build(tmp_path, **kw):
    fake = FakeSupabase()
    profiles = FakeProfiles()
    settings = make_settings(tmp_path, supabase_service_role_key=SERVICE, **kw)
    assert settings.use_supabase_storage
    app = create_app(settings, AuthService(settings, JwtVerifier(ISS, "authenticated", key_provider=lambda: {"keys": [JWK]}), profiles), rest=fake.rest)
    users = {}
    for n in ("alice", "bob"):
        users[n] = str(uuid.uuid4())
        profiles.add(users[n], f"{n}@example.com")
    c = TestClient(app)
    hdr = lambda n: {"Authorization": "Bearer " + token(users[n])}
    return fake, app, c, users, hdr


def up(c, h, rows=200, name="data.csv"):
    r = c.post("/api/datasets", files={"file": (name, make_demo(rows).to_csv(index=False).encode(), "text/csv")}, headers=h)
    if r.status_code != 200:
        return r
    ds = r.json()["id"]
    for _ in range(240):
        if c.get(f"/api/datasets/{ds}/status", headers=h).json()["status"] in {"done", "error"}:
            break
        time.sleep(0.25)
    return r


@pytest.fixture
def stack(tmp_path):
    return build(tmp_path)


def test_upload_is_stored_in_supabase_under_the_owners_path_and_nothing_is_written_locally(stack, tmp_path):
    fake, app, c, users, hdr = stack
    r = up(c, hdr("alice"))
    ds = r.json()["id"]
    row = fake.tables["datasets"][0]
    assert row["owner_id"] == users["alice"] and row["id"] == ds and row["status"] == "ready" and row["size_bytes"] > 0
    keys = {k for k in fake.objects}
    assert keys == {("datasets", f"{users['alice']}/{ds}/dataset.schema.json"), ("datasets", f"{users['alice']}/{ds}/dataset.csv.gz"),
                    ("analysis", f"{users['alice']}/{ds}/analysis.json.gz")}
    assert not (tmp_path / "projects.sqlite3").exists(), "supabase storage must not create the local database"
    assert all(m == "GET" for m, h in fake.requests if h == "/rest/v1/profiles"), "an upload may READ the owner's quota but never writes profiles"


def test_a_project_survives_eviction_and_is_restored_from_supabase_without_recomputing(stack):
    fake, app, c, users, hdr = stack
    ds = up(c, hdr("alice")).json()["id"]
    app.state.ctx.store.delete(ds)  # as after a restart / eviction
    r = c.post(f"/api/projects/{ds}/open", headers=hdr("alice"))
    assert r.status_code == 200 and r.json()["status"] == "ready"
    assert c.post(f"/api/datasets/{ds}/analysis", json={}, headers=hdr("alice")).status_code == 200


def test_users_cannot_see_open_or_delete_each_others_projects(stack):
    fake, app, c, users, hdr = stack
    a = up(c, hdr("alice")).json()["id"]
    b = up(c, hdr("bob"), 150).json()["id"]
    assert [p["id"] for p in c.get("/api/projects", headers=hdr("alice")).json()["projects"]] == [a]
    assert [p["id"] for p in c.get("/api/projects", headers=hdr("bob")).json()["projects"]] == [b]
    for call in (lambda: c.post(f"/api/projects/{a}/open", headers=hdr("bob")), lambda: c.get(f"/api/projects/{a}", headers=hdr("bob")),
                 lambda: c.delete(f"/api/projects/{a}", headers=hdr("bob")), lambda: c.post(f"/api/datasets/{a}/analysis", json={}, headers=hdr("bob"))):
        assert call().status_code == 404
    assert len(fake.tables["datasets"]) == 2


def test_delete_removes_the_row_and_every_stored_object(stack):
    fake, app, c, users, hdr = stack
    ds = up(c, hdr("alice")).json()["id"]
    assert c.delete(f"/api/projects/{ds}", headers=hdr("alice")).status_code == 200
    assert fake.tables["datasets"] == [] and fake.objects == {}


def test_the_service_key_is_only_sent_to_supabase_never_to_the_client(stack):
    fake, app, c, users, hdr = stack
    up(c, hdr("alice"))
    for path in ("/api/config", "/api/projects", "/api/dashboard"):
        assert SERVICE not in c.get(path, headers=hdr("alice")).text


def test_repository_refuses_malformed_ids_instead_of_building_filters_from_them(stack):
    fake, *_ = stack
    fake.requests.clear()  # (start-up housekeeping already talked to the fake)
    repo = SupabaseProjectRepository(fake.rest)
    assert repo.get("x&owner_id=neq.1") is None and repo.role_for("not-a-uuid", "abc") is None
    with pytest.raises(ValueError):
        repo.list("alice' or 1=1")
    assert fake.requests == []


def test_artifact_store_never_reads_outside_the_datasets_owner_folder(stack):
    fake, *_ = stack
    repo = SupabaseProjectRepository(fake.rest)
    store = SupabaseArtifactStore(fake.rest, lambda pid: (lambda r: r.owner_id if r else None)(repo.get(pid)))
    assert not store.exists("missing")
    with pytest.raises(ValueError):
        store.load_bundle("../other")
    with pytest.raises(FileNotFoundError):
        store.load_bundle("missing")


# ---------------------------------------------------------------------------------------------------------- quota
def test_quota_blocks_uploads_without_touching_other_users(tmp_path):
    fake, app, c, users, hdr = build(tmp_path, storage_quota_mb=1)
    first = up(c, hdr("alice"), 10000)
    assert first.status_code == 200
    second = up(c, hdr("alice"), 10000)
    assert second.status_code == 413 and "quota" in second.json()["error"]["title"].lower()
    assert len(fake.tables["datasets"]) == 1
    assert up(c, hdr("bob"), 200).status_code == 200      # bob's quota is his own
    assert c.delete(f"/api/projects/{first.json()['id']}", headers=hdr("alice")).status_code == 200
    assert up(c, hdr("alice"), 200).status_code == 200    # deleting frees the space


def test_a_single_oversized_upload_is_cut_off_by_the_quota(tmp_path):
    fake, app, c, users, hdr = build(tmp_path, storage_quota_mb=1)
    r = c.post("/api/datasets", files={"file": ("big.csv", make_demo(30000).to_csv(index=False).encode(), "text/csv")}, headers=hdr("alice"))
    assert r.status_code == 413 and fake.tables["datasets"] == []


# ------------------------------------------------------------------------------------------------------ dashboard
def test_dashboard_shows_only_the_callers_numbers(stack):
    fake, app, c, users, hdr = stack
    a = up(c, hdr("alice"), 200, "alice-secret-name.csv").json()["id"]
    up(c, hdr("bob"), 250, "bob.csv")
    d = c.get("/api/dashboard", headers=hdr("alice")).json()
    assert d["totals"]["datasets"] == 1 and d["totals"]["analyses_completed"] == 1 and d["totals"]["shared_with_me"] == 0
    assert d["totals"]["storage_used_bytes"] > 0 and d["totals"]["storage_quota_bytes"] == 500 * 1024 * 1024
    assert [p["id"] for p in d["recent_projects"]] == [a]
    assert [e["event"] for e in d["recent_activity"]] == ["dataset.uploaded"] and d["recent_activity"][0]["dataset_name"] == "alice-secret-name.csv"
    assert "bob" not in str(d)


def test_dashboard_lists_datasets_shared_with_me_and_requires_login(stack):
    fake, app, c, users, hdr = stack
    a = up(c, hdr("alice")).json()["id"]
    app.state.ctx.projects.repo.add_share(a, users["bob"], "viewer", users["alice"])
    d = c.get("/api/dashboard", headers=hdr("bob")).json()
    assert d["totals"]["datasets"] == 0 and d["totals"]["shared_with_me"] == 1 and d["shared"][0]["role"] == "viewer"
    assert d["recent_activity"] == []                      # alice's upload is not bob's activity
    assert c.get("/api/dashboard").status_code == 401


def test_dashboard_in_local_mode(tmp_path):
    from app.core.config import Settings
    app = create_app(Settings(data_dir=str(tmp_path), llm_provider="offline"))
    c = TestClient(app)
    r = c.post("/api/datasets", files={"file": ("a.csv", make_demo(100).to_csv(index=False).encode(), "text/csv")})
    assert r.status_code == 200
    d = c.get("/api/dashboard").json()
    assert d["totals"]["datasets"] == 1 and d["totals"]["storage_quota_bytes"] == 500 * 1024 * 1024 and d["recent_activity"][0]["event"] == "dataset.uploaded"


# ------------------------------------------------------------------------------------------- import-local
def test_import_local_moves_projects_to_the_named_account_and_is_repeatable(tmp_path):
    from app.cli import import_local
    from app.core.config import Settings
    local_dir = tmp_path / "local"
    lapp = create_app(Settings(data_dir=str(local_dir), llm_provider="offline"))
    lc = TestClient(lapp)
    ids = []
    for n, rows in (("one.csv", 150), ("two.csv", 220)):
        r = lc.post("/api/datasets", files={"file": (n, make_demo(rows).to_csv(index=False).encode(), "text/csv")}).json()
        ids.append(r["id"])
        for _ in range(240):
            if lc.get(f"/api/datasets/{r['id']}/status").json()["status"] in {"done", "error"}:
                break
            time.sleep(0.25)
    time.sleep(0.5)
    fake = FakeSupabase()
    admin = str(uuid.uuid4())
    fake.tables["profiles"].append({"id": admin, "email": "hani@example.com", "status": "active"})
    out = import_local(fake.rest, "Hani@Example.com", local_dir, log=lambda *_: None)
    assert out == {"imported": 2, "skipped": 0, "incomplete": 0}
    assert {r["owner_id"] for r in fake.tables["datasets"]} == {admin} and {r["id"] for r in fake.tables["datasets"]} == set(ids)
    assert all(r["status"] == "ready" for r in fake.tables["datasets"])
    assert len(fake.objects) == 6
    assert import_local(fake.rest, "hani@example.com", local_dir, log=lambda *_: None) == {"imported": 0, "skipped": 2, "incomplete": 0}
    assert (local_dir / "projects.sqlite3").exists()                      # nothing local was deleted
    with pytest.raises(Exception, match="No such user"):
        import_local(fake.rest, "nobody@example.com", local_dir, log=lambda *_: None)
