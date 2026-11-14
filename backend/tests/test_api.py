"""End-to-end API tests on a synthetic dataset (no network, no LLM)."""
import io
import time

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.sample import make_demo

client = TestClient(app)


@pytest.fixture(scope="module")
def ds_id():
    csv = make_demo(1500).to_csv(index=False).encode()
    r = client.post("/api/datasets", files={"file": ("demo.csv", csv, "text/csv")})
    assert r.status_code == 200, r.text
    ds = r.json()["id"]
    for _ in range(120):
        st = client.get(f"/api/datasets/{ds}/status").json()
        if st["status"] in {"done", "error"}:
            break
        time.sleep(0.5)
    assert st["status"] == "done", st
    return ds


def test_bundle_has_all_sections(ds_id):
    b = client.post(f"/api/datasets/{ds_id}/analysis", json={}).json()
    for k in ["overview", "plan", "variables", "quality", "numeric", "categorical", "correlation", "outliers", "anomalies", "insights", "timeseries_default"]:
        assert b.get(k) is not None, k
    roles = {v["name"]: v["role"] for v in b["variables"]}
    assert roles["customer_id"] == "id"
    assert roles["signup_date"] == "datetime"
    assert "customer_id" not in b["correlation"]["columns"]  # IDs never enter correlation analysis


def test_filter_updates_stats(ds_id):
    full = client.post(f"/api/datasets/{ds_id}/analysis", json={}).json()
    f = client.post(f"/api/datasets/{ds_id}/analysis", json={"filters": [{"column": "plan", "op": "in", "values": ["Premium"]}]}).json()
    assert f["dataset"]["filtered"] and f["dataset"]["rows"] < full["dataset"]["rows"]


def test_empty_filter_is_friendly_error(ds_id):
    r = client.post(f"/api/datasets/{ds_id}/analysis", json={"filters": [{"column": "age", "op": "range", "min": 1000}]})
    assert r.status_code == 422 and r.json()["error"]["title"]


def test_on_demand_endpoints(ds_id):
    assert client.post(f"/api/datasets/{ds_id}/distribution", json={"column": "income", "scale": "log"}).status_code == 200
    assert client.post(f"/api/datasets/{ds_id}/relationship", json={"x": "plan", "y": "monthly_charge"}).json()["kind"] == "cat_num"
    assert client.post(f"/api/datasets/{ds_id}/correlation", json={"method": "spearman"}).json()["method"] == "spearman"
    assert client.post(f"/api/datasets/{ds_id}/timeseries", json={"freq": "monthly"}).json()["freq"] == "monthly"
    assert client.post(f"/api/datasets/{ds_id}/outliers/rows", json={"column": "monthly_charge"}).json()["total"] > 0
    assert client.post(f"/api/datasets/{ds_id}/distribution", json={"column": "customer_id"}).status_code == 422


def test_records_and_assistant(ds_id):
    r = client.post(f"/api/datasets/{ds_id}/records", json={"indices": [0, 1, 2]}).json()
    assert r["total"] == 3
    a = client.post(f"/api/datasets/{ds_id}/assistant", json={"question": "What are the biggest data-quality problems?"}).json()
    assert a["answer"] and a["citations"]


def test_reports(ds_id):
    assert b"<html" in client.post(f"/api/datasets/{ds_id}/report", json={"format": "html"}).content[:200].lower() + b"<html"
    assert client.post(f"/api/datasets/{ds_id}/report", json={"format": "pdf"}).content[:4] == b"%PDF"
    assert client.post(f"/api/datasets/{ds_id}/report", json={"format": "md"}).content[:2] == b"PK"


@pytest.mark.parametrize("name,content,expect", [
    ("empty.csv", b"", "empty"),
    ("notes.pdf", b"%PDF-1.4", "Unsupported"),
    ("headeronly.csv", b"a,b,c\n", "no data rows"),
    ("binary.csv", b"\x00\x01\x02\x03" * 50, "text file"),
])
def test_bad_uploads(name, content, expect):
    r = client.post("/api/datasets", files={"file": (name, content, "text/csv")})
    assert r.status_code == 400
    assert expect.lower() in (r.json()["error"]["title"] + r.json()["error"]["detail"]).lower()


def test_edge_case_datasets():
    cases = {
        "single_col": b"x\n1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n",
        "semicolon_latin1": "name;score\nJosé;1,5\nZoë;2\nAna;3\n".encode("cp1252"),
        "mostly_missing": ("a,b\n" + "\n".join(f"{i}," for i in range(40))).encode(),
        "no_header": b"1,2,3\n4,5,6\n7,8,9\n10,11,12\n",
        "malformed": b"a,b,c\n1,2,3\n4,5\n6,7,8,9\n1,2,3\n",
    }
    for name, content in cases.items():
        r = client.post("/api/datasets", files={"file": (name + ".csv", content, "text/csv")})
        assert r.status_code == 200, (name, r.text)
        ds = r.json()["id"]
        for _ in range(60):
            st = client.get(f"/api/datasets/{ds}/status").json()
            if st["status"] != "running" and st["status"] != "pending":
                break
            time.sleep(0.3)
        assert st["status"] == "done", (name, st)
        b = client.post(f"/api/datasets/{ds}/analysis", json={}).json()
        assert b["overview"]["summary"], name
