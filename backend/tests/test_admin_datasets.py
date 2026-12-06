"""Stage 4: platform-wide dataset management. The backend runs for real; Supabase is an in-process fake whose `admin_datasets` function
mirrors the SQL (the SQL itself is tested on a real Postgres in tests/pg)."""
import time

import pytest
from fastapi.testclient import TestClient

from fake_supabase import SERVICE  # noqa: F401
from app.sample import make_demo
from test_admin_users import build as build_base, users_rpc


def datasets_rpc(fake):
    def run(a):
        rows = []
        for d in fake.tables["datasets"]:
            if a["p_id"] and d["id"] != a["p_id"]:
                continue
            owner = next(p for p in fake.tables["profiles"] if p["id"] == d["owner_id"])
            q = (a["p_search"] or "").lower()
            if q and q not in d["name"].lower() and q not in owner["email"].lower():
                continue
            if a["p_status"] and d["status"] != a["p_status"] or a["p_owner"] and d["owner_id"] != a["p_owner"]:
                continue
            shares = [s for s in fake.tables["dataset_shares"] if s["dataset_id"] == d["id"]]
            rows.append({"id": d["id"], "name": d["name"], "file_type": d.get("file_type"), "size_bytes": d.get("size_bytes", 0), "rows": d.get("rows"), "columns": d.get("columns"),
                         "status": d["status"], "created_at": d.get("created_at"), "analyzed_at": d.get("analyzed_at"), "analysis_version": d.get("analysis_version"),
                         "sample_size": d.get("sample_size"), "error_title": (d.get("error") or {}).get("title") if isinstance(d.get("error"), dict) else None,
                         "owner": {"id": owner["id"], "email": owner["email"], "name": owner.get("full_name")},
                         "shares": {"viewers": sum(s["role"] == "viewer" for s in shares), "editors": sum(s["role"] == "editor" for s in shares)}})
        keys = {"created_desc": ("created_at", True), "created_asc": ("created_at", False), "name_asc": ("name", False), "size_desc": ("size_bytes", True), "rows_desc": ("rows", True)}
        k, rev = keys.get(a["p_sort"], ("created_at", True))
        rows.sort(key=lambda r: (r[k] is None, r[k] if r[k] is not None else 0) if rev is False else (r[k] or 0) if isinstance(r[k], int) else str(r[k]), reverse=rev)
        return {"total": len(rows), "total_bytes": sum(r["size_bytes"] for r in rows), "items": rows[a["p_offset"]: a["p_offset"] + a["p_limit"]]}
    return run


@pytest.fixture
def E(tmp_path):
    e = build_base(tmp_path)
    e.fake.tables.setdefault("dataset_shares", [])
    e.fake.rpc["admin_datasets"] = datasets_rpc(e.fake)
    e.fake.tables["datasets"].clear()
    for i, (n, owner, size, rows, status) in enumerate((("salaries.csv", "alice", 700, 50, "ready"), ("sales.csv", "alice", 300, 900, "ready"), ("bob-data.csv", "bob", 2000, 10, "failed"))):
        e.fake.tables["datasets"].append({"id": f"d{i + 1}", "owner_id": e.ids[owner], "name": n, "size_bytes": size, "rows": rows, "columns": 4, "status": status,
                                          "created_at": f"2026-02-0{i + 1}T00:00:00Z", "file_type": "csv"})
    e.get = lambda path, who="boss": e.c.get(f"/api/admin/datasets{path}", headers=e.h(who))
    e.delete = lambda ds, body, who="boss": e.c.request("DELETE", f"/api/admin/datasets/{ds}", json=body, headers=e.h(who))
    e.audit = lambda: [r for r in e.fake.tables["activity_events"] if r["event_type"] == "admin.datasets.delete"]
    return e


def up(E, who="alice", name="real.csv", rows=120):
    r = E.c.post("/api/datasets", files={"file": (name, make_demo(rows).to_csv(index=False).encode(), "text/csv")}, headers=E.h(who))
    assert r.status_code == 200, r.text
    ds = r.json()["id"]
    for _ in range(240):
        if E.c.get(f"/api/datasets/{ds}/status", headers=E.h(who)).json()["status"] in {"done", "error"}:
            break
        time.sleep(0.25)
    return ds


# ----------------------------------------------------------------------------- authorization
@pytest.mark.parametrize("who,code", [("alice", 404), ("second", 404)])
def test_only_the_pinned_super_admin_reaches_dataset_endpoints(E, who, code):
    assert E.get("", who).status_code == code
    assert E.get("/d1", who).status_code == code
    assert E.delete("d1", {"confirm_name": "salaries.csv"}, who).status_code == code
    assert len(E.fake.tables["datasets"]) == 3 and not E.audit()


def test_signed_out_gets_401_and_super_admin_gets_200(E):
    assert E.c.get("/api/admin/datasets").status_code == 401
    assert E.c.request("DELETE", "/api/admin/datasets/d1", json={"confirm_name": "x"}).status_code == 401
    assert E.get("").status_code == 200


# ----------------------------------------------------------------------------- listing
def test_lists_every_users_datasets_with_owner_and_metadata_only(E):
    r = E.get("").json()
    assert r["total"] == 3 and r["total_bytes"] == 3000
    it = {d["name"]: d for d in r["items"]}
    assert it["bob-data.csv"]["owner"]["email"] == "bob@example.com" and it["salaries.csv"]["rows"] == 50 and it["salaries.csv"]["columns"] == 4
    assert not any(k in d for d in r["items"] for k in ("load_report", "error", "preview", "data", "column_names"))


def test_search_filter_sort_and_paging(E):
    assert [d["name"] for d in E.get("?search=bob").json()["items"]] == ["bob-data.csv"]          # by owner email
    assert [d["name"] for d in E.get("?search=sales").json()["items"]] == ["sales.csv"]            # by file name
    assert [d["name"] for d in E.get("?status=failed").json()["items"]] == ["bob-data.csv"]
    assert {d["name"] for d in E.get(f"?owner={E.ids['alice']}").json()["items"]} == {"salaries.csv", "sales.csv"}
    assert [d["name"] for d in E.get("?sort=size_desc").json()["items"]][0] == "bob-data.csv"
    p = E.get("?limit=2&offset=2").json()
    assert p["total"] == 3 and len(p["items"]) == 1


@pytest.mark.parametrize("q", ["?status=bogus", "?sort=drop", "?owner=not-a-uuid", "?limit=0", "?limit=1000", "?offset=-1"])
def test_bad_parameters_are_rejected(E, q):
    assert E.get(q).status_code in (400, 422)


def test_listing_and_detail_never_read_stored_files(E):
    E.get(""); E.get("/d1")
    assert not [1 for m, p in E.fake.requests if "/storage/v1/object/" in p]


def test_detail_unknown_and_malformed_ids_are_404(E):
    assert E.get("/nope").status_code == 404
    assert E.get("/..%2Fetc").status_code == 404
    d = E.get("/d1").json()
    assert d["owner"]["email"] == "alice@example.com" and d["shares"] == {"viewers": 0, "editors": 0}


def test_unavailable_with_local_storage(E):
    E.ctx.settings.project_storage = "local"
    assert E.get("").status_code == 409


# ----------------------------------------------------------------------------- deletion
def test_confirmation_is_required_and_must_match(E):
    assert E.delete("d1", {}).status_code == 422
    assert E.delete("d1", {"confirm_name": "wrong.csv"}).status_code in (400, 422)
    assert len(E.fake.tables["datasets"]) == 3 and not E.audit()


def test_deleting_removes_row_files_and_frees_the_owners_quota(E):
    ds = up(E)
    row = next(r for r in E.fake.tables["datasets"] if r["id"] == ds)
    size = row["size_bytes"]
    before = E.ctx.projects.repo.usage(E.ids["alice"])
    assert any(ds in k[1] for k in E.fake.objects)
    r = E.delete(ds, {"confirm_name": "REAL.csv", "reason": "policy"})          # (name match ignores case)
    assert r.status_code == 200 and r.json()["deleted"] and r.json()["freed_bytes"] == size
    assert not any(ds in k[1] for k in E.fake.objects), "no orphaned files"
    assert all(x["id"] != ds for x in E.fake.tables["datasets"])
    assert E.ctx.projects.repo.usage(E.ids["alice"])[1] == before[1] - size
    assert E.c.get(f"/api/projects/{ds}", headers=E.h("alice")).status_code == 404
    assert E.get(f"/{ds}").status_code == 404
    assert E.ctx.projects.get(ds) is None if hasattr(E.ctx.projects, "get") else True


def test_deleting_is_audited_with_the_actor_and_before_state_and_the_owner_is_told(E):
    E.delete("d1", {"confirm_name": "salaries.csv", "reason": "  requested  "})
    (a,) = E.audit()
    assert a["actor_id"] == E.ids["boss"] and a["entity_type"] == "dataset" and a["entity_id"] == "d1"
    assert a["metadata"]["before"]["owner_id"] == E.ids["alice"] and a["metadata"]["reason"] == "requested"
    assert "salaries.csv" in str(a) and "requested" in str(a) and "alice@example.com" not in str(a)
    assert any(r["event_type"] == "dataset.removed_by_admin" and r["actor_id"] == E.ids["alice"] for r in E.fake.tables["activity_events"])
    assert not any(r["event_type"] == "dataset.deleted" for r in E.fake.tables["activity_events"])


def test_audit_is_written_before_deleting_and_a_failed_audit_blocks_the_delete(E, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("audit down")
    monkeypatch.setattr(E.ctx.audit, "record", boom)
    quiet = TestClient(E.app, raise_server_exceptions=False)
    r = quiet.request("DELETE", "/api/admin/datasets/d1", json={"confirm_name": "salaries.csv"}, headers=E.h("boss"))
    assert r.status_code >= 500 and any(d["id"] == "d1" for d in E.fake.tables["datasets"])


def test_a_storage_failure_keeps_the_row_so_the_delete_can_be_retried(E):
    ds = up(E)
    E.fake.storage_delete_status = 500
    r = E.delete(ds, {"confirm_name": "real.csv"})
    assert r.status_code == 502 and any(x["id"] == ds for x in E.fake.tables["datasets"])
    E.fake.storage_delete_status = 200
    assert E.delete(ds, {"confirm_name": "real.csv"}).status_code == 200
    assert not any(ds in k[1] for k in E.fake.objects)


def test_deleting_twice_is_404_and_one_users_delete_leaves_other_users_data(E):
    other = up(E, "alice", "keep.csv")
    gone = up(E, "alice", "gone.csv")
    assert E.delete(gone, {"confirm_name": "gone.csv"}).status_code == 200
    assert E.delete(gone, {"confirm_name": "gone.csv"}).status_code == 404
    assert E.c.get(f"/api/projects/{other}", headers=E.h("alice")).status_code == 200
    assert any(other in k[1] for k in E.fake.objects)


def test_a_user_at_quota_can_upload_again_after_the_admin_deletes(E, monkeypatch):
    ds = up(E)
    size = next(r for r in E.fake.tables["datasets"] if r["id"] == ds)["size_bytes"]
    used_before = E.ctx.projects.repo.usage(E.ids["alice"])[1]
    assert used_before >= size
    E.row("alice")["storage_quota_bytes"] = used_before + 10   # alice's individual quota: she is now exactly full
    csv = make_demo(50).to_csv(index=False).encode()
    post = lambda: E.c.post("/api/datasets", files={"file": ("again.csv", csv, "text/csv")}, headers=E.h("alice"))
    assert post().status_code == 413
    assert E.delete(ds, {"confirm_name": "real.csv"}).status_code == 200
    assert E.ctx.projects.repo.usage(E.ids["alice"])[1] == used_before - size
    assert post().status_code == 200
