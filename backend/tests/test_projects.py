"""Recent Projects: persistence, restart recovery, versioning, deletion. No network, no LLM."""
import json
import time

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import app as _app

routes = _app.state.ctx  # the running application's objects (settings, store, projects)
from app.main import app
from app.persistence.artifacts import ArtifactStore
from app.persistence.db import Database
from app.persistence.projects import ProjectRecord, ProjectRepository, utcnow
from app.projects.service import ProjectService
from app.projects.versions import ANALYSIS_VERSION
from app.sample import make_demo

client = TestClient(app)


# ----------------------------------------------------------------- helpers
def upload(name="demo.csv", rows=600) -> str:
    csv = make_demo(rows).to_csv(index=False).encode()
    r = client.post("/api/datasets", files={"file": (name, csv, "text/csv")})
    assert r.status_code == 200, r.text
    assert r.json()["project"]["status"] in {"analyzing", "ready"}
    return r.json()["id"]


def wait_status(pid: str, want=("ready", "failed"), timeout=90) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        p = client.get(f"/api/projects/{pid}").json()
        if p["status"] in want:
            return p
        time.sleep(0.3)
    raise AssertionError(f"project {pid} stuck: {p}")


def restart_backend():
    """What a process restart does to this app: memory is empty and the service is rebuilt from disk."""
    routes.store._items.clear()
    routes.projects = ProjectService.create(routes.settings, routes.store)


def listing() -> list[dict]:
    return client.get("/api/projects").json()["projects"]


@pytest.fixture
def count_pipeline_runs(monkeypatch):
    import app.api.services as svc
    calls = {"n": 0}
    real = svc.run_pipeline

    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)
    monkeypatch.setattr(svc, "run_pipeline", counting)
    return calls


# ----------------------------------------------------------------- artifact + repository units
def test_dataset_artifact_roundtrip_is_exact(tmp_path):
    raw = pd.DataFrame({
        "i": [1, 2, 3], "f": [0.1, 1 / 3, np.nan], "b": [True, False, True],
        "s": ["a, b", ' padded "quoted" ', "line\nbreak"], "u": ["é", "日本", None],
        "flag": pd.Series([True, False, np.nan], dtype=object),
        "big": [1e308, -2.5e-300, 123456789.123456789],
    })
    store = ArtifactStore(tmp_path)
    store.save_dataset("abc123", raw)
    back = store.load_dataset("abc123")
    pd.testing.assert_frame_equal(raw, back)


def test_demo_dataset_roundtrip_is_exact(tmp_path):
    raw = make_demo(800)
    store = ArtifactStore(tmp_path)
    store.save_dataset("demo", raw)
    pd.testing.assert_frame_equal(raw, store.load_dataset("demo"))


def test_artifact_ids_cannot_escape_the_data_directory(tmp_path):
    store = ArtifactStore(tmp_path / "root")
    for bad in ["../x", "..", "a/b", "", "a" * 80, "x\\y"]:
        with pytest.raises(ValueError):
            store.project_dir(bad)


def test_repository_orders_newest_first_and_migrates_once(tmp_path):
    db = Database(tmp_path / "t.sqlite3")
    assert db.version == 3
    Database(tmp_path / "t.sqlite3")  # re-opening must not re-run migrations
    repo = ProjectRepository(db)
    for i, ts in enumerate(["2026-01-01T00:00:00+00:00", "2026-03-01T00:00:00+00:00", "2026-02-01T00:00:00+00:00"]):
        repo.create(ProjectRecord(id=f"p{i}", name=f"n{i}", status="ready", rows=1, columns=1, created_at=ts, analysis_version=1))
    assert [r.id for r in repo.list("local-user")] == ["p1", "p2", "p0"]
    assert repo.delete("p2") and not repo.delete("p2")
    assert [r.id for r in repo.list("local-user")] == ["p1", "p0"]


def test_repository_is_safe_against_sql_injection(tmp_path):
    repo = ProjectRepository(Database(tmp_path / "t.sqlite3"))
    evil = "x'; DROP TABLE projects; --"
    repo.create(ProjectRecord(id="ok", name=evil, status="ready", rows=1, columns=1, created_at=utcnow(), analysis_version=1))
    assert repo.get(evil) is None
    assert repo.get("ok").name == evil


# ----------------------------------------------------------------- API flow
def test_empty_history_is_an_empty_list_not_an_error():
    r = client.get("/api/projects")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == len(body["projects"])


def test_upload_creates_exactly_one_project_and_refresh_does_not_duplicate():
    before = len(listing())
    pid = upload("history.csv")
    p = wait_status(pid)
    assert p["status"] == "ready" and p["rows"] == len(make_demo(600)) and p["columns"] == 11 and p["analyzed_at"]
    assert p["analysis_version"] == ANALYSIS_VERSION
    assert len(listing()) == before + 1
    # what a browser refresh does: status poll + analysis fetch + project open, repeatedly
    for _ in range(3):
        assert client.get(f"/api/datasets/{pid}/status").json()["status"] == "done"
        assert client.post(f"/api/datasets/{pid}/analysis", json={}).status_code == 200
        assert client.post(f"/api/projects/{pid}/open").status_code == 200
    assert len(listing()) == before + 1
    assert [x["id"] for x in listing()].count(pid) == 1


def test_newest_project_is_listed_first():
    a = upload("first.csv", 300); wait_status(a)
    time.sleep(1.1)  # created_at has one-second resolution
    b = upload("second.csv", 300); wait_status(b)
    ids = [x["id"] for x in listing()]
    assert ids.index(b) < ids.index(a)


def test_project_survives_backend_restart_and_restores_without_rerunning_the_pipeline(count_pipeline_runs):
    pid = upload("restart.csv", 700)
    wait_status(pid)
    original = client.post(f"/api/datasets/{pid}/analysis", json={}).json()
    dist = client.post(f"/api/datasets/{pid}/distribution", json={"column": "age"}).json()
    corr = client.post(f"/api/datasets/{pid}/correlation", json={"method": "spearman"}).json()
    runs_before = count_pipeline_runs["n"]

    restart_backend()
    assert pid in [x["id"] for x in listing()]  # history survives
    assert client.post(f"/api/projects/{pid}/open").json()["status"] == "ready"
    st = client.get(f"/api/datasets/{pid}/status").json()
    assert st["status"] == "done" and st["progress"] == 1

    restored = client.post(f"/api/datasets/{pid}/analysis", json={}).json()
    assert restored == original  # the saved analysis, not a recomputation
    assert count_pipeline_runs["n"] == runs_before  # the pipeline did not run again
    # on-demand views work on the restored data and agree with the originals
    assert client.post(f"/api/datasets/{pid}/distribution", json={"column": "age"}).json() == dist
    assert client.post(f"/api/datasets/{pid}/correlation", json={"method": "spearman"}).json() == corr
    # filters recompute from the restored dataset
    f = client.post(f"/api/datasets/{pid}/analysis", json={"filters": [{"column": "plan", "op": "in", "values": ["Premium"]}]}).json()
    assert f["dataset"]["filtered"] and f["dataset"]["rows"] < original["dataset"]["rows"]
    assert client.post(f"/api/datasets/{pid}/records", json={"indices": [0, 1]}).status_code == 200


def test_concurrent_requests_hydrate_once(count_pipeline_runs):
    from concurrent.futures import ThreadPoolExecutor
    pid = upload("concurrent.csv", 400); wait_status(pid)
    restart_backend()
    calls = {"n": 0}
    real = routes.projects.hydrate

    def counting(i):
        calls["n"] += 1
        return real(i)
    routes.store.hydrator = counting
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(lambda _: client.get(f"/api/datasets/{pid}/status").status_code, range(8)))
    assert codes == [200] * 8 and calls["n"] == 1


def test_interrupted_analysis_resumes_when_opened():
    pid = "deadbeef0001"
    root = routes.settings.data_path
    raw = make_demo(500)
    ArtifactStore(root / "projects").save_dataset(pid, raw)
    ProjectRepository(Database(root / "projects.sqlite3")).create(
        ProjectRecord(id=pid, name="crashed.csv", status="analyzing", rows=len(raw), columns=raw.shape[1], created_at=utcnow(), analysis_version=ANALYSIS_VERSION,
                      sample_size=routes.settings.sample_size))  # exactly what a killed process leaves behind
    restart_backend()
    assert client.get(f"/api/projects/{pid}").json()["status"] == "interrupted"
    assert client.post(f"/api/projects/{pid}/open").status_code == 200
    assert wait_status(pid)["status"] == "ready"
    assert client.post(f"/api/datasets/{pid}/analysis", json={}).status_code == 200


def test_outdated_analysis_version_is_recomputed_from_the_saved_data(count_pipeline_runs):
    pid = upload("old.csv", 400); wait_status(pid)
    with routes.projects.repo.db.connect() as c:
        c.execute("UPDATE projects SET analysis_version = 0 WHERE id = ?", (pid,))
    restart_backend()
    before = count_pipeline_runs["n"]
    client.post(f"/api/projects/{pid}/open")
    p = wait_status(pid)
    assert p["status"] == "ready" and p["analysis_version"] == ANALYSIS_VERSION
    assert count_pipeline_runs["n"] == before + 1


def test_delete_removes_only_that_project_and_its_files():
    a = upload("keep.csv", 300); b = upload("drop.csv", 300)
    wait_status(a); wait_status(b)
    art = routes.projects.artifacts
    assert art.exists(a) and art.exists(b)
    assert client.delete(f"/api/projects/{b}").status_code == 200
    assert b not in [x["id"] for x in listing()] and a in [x["id"] for x in listing()]
    assert not art.project_dir(b).exists() and art.exists(a)
    assert client.get(f"/api/datasets/{b}/status").status_code == 404
    assert client.get(f"/api/projects/{b}").status_code == 404
    assert client.delete(f"/api/projects/{b}").status_code == 404  # already gone
    restart_backend()
    assert b not in [x["id"] for x in listing()]  # stays deleted after a restart
    assert client.post(f"/api/datasets/{a}/analysis", json={}).status_code == 200  # the other project is unaffected


def test_deleting_a_project_while_it_is_analysing_leaves_nothing_behind():
    pid = upload("race.csv", 800)
    assert client.delete(f"/api/projects/{pid}").status_code == 200
    time.sleep(3)
    assert pid not in [x["id"] for x in listing()]
    assert not routes.projects.artifacts.project_dir(pid).exists()


def test_missing_files_mark_the_project_failed_instead_of_crashing():
    pid = upload("lost.csv", 300); wait_status(pid)
    routes.projects.artifacts.delete(pid)
    restart_backend()
    assert client.get(f"/api/datasets/{pid}/status").status_code == 404
    p = client.get(f"/api/projects/{pid}").json()
    assert p["status"] == "failed" and p["error"]["title"]


def test_orphaned_files_are_purged_on_startup():
    routes.projects.artifacts.save_dataset("orphan000001", make_demo(50))
    restart_backend()
    assert not routes.projects.artifacts.project_dir("orphan000001").exists()


def test_unknown_and_malicious_ids_are_plain_404s():
    for pid in ["nope", "a.b", "x" * 90]:
        assert client.get(f"/api/projects/{pid}").status_code == 404
        assert client.post(f"/api/projects/{pid}/open").status_code == 404
        assert client.get(f"/api/datasets/{pid}/status").status_code == 404


def test_saved_files_are_plain_formats_not_pickles():
    pid = upload("formats.csv", 300); wait_status(pid)
    names = sorted(p.name for p in routes.projects.artifacts.project_dir(pid).iterdir())
    assert names == ["analysis.json.gz", "dataset.csv.gz", "dataset.schema.json"]
    json.loads((routes.projects.artifacts.project_dir(pid) / "dataset.schema.json").read_text())


def test_spa_fallback_cannot_serve_files_outside_the_frontend():
    """Path traversal through the catch-all route (found and fixed earlier). Goes through real HTTP, with percent-encoded slashes
    that clients do not normalise away, and fails loudly rather than skipping when the route is missing."""
    from pathlib import Path
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.core.config import Settings
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if not (dist / "index.html").exists():
        pytest.skip("frontend/dist is not built (run npm run build)")
    c = TestClient(create_app(Settings(auth_mode="local", data_dir=str(dist.parent / ".tmp_spa_test"), llm_provider="offline")))
    index = (dist / "index.html").read_text()
    assert c.get("/").text == index and c.get("/some/client/route").text == index
    for evil in ["/..%2f..%2f..%2f..%2f..%2f..%2fetc%2fpasswd", "/%2e%2e/%2e%2e/%2e%2e/etc/passwd", "/assets/..%2f..%2f..%2fbackend%2fapp%2fmain.py",
                 "/..%5c..%5cetc%5cpasswd"]:
        r = c.get(evil)
        assert "root:" not in r.text and "create_app" not in r.text, f"{evil} leaked a file"
        assert r.text == index or r.status_code in (400, 404), f"{evil}: {r.status_code}"
    r = c.get("/api/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    import shutil; shutil.rmtree(dist.parent / ".tmp_spa_test", ignore_errors=True)
