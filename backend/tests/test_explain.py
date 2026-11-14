"""Plain-English explanations: every number must come from the computed results, wording must stay associative,
and nothing may depend on an LLM. Runs the real analysis pipeline on datasets of very different shapes."""
import json
import re
import time
import warnings

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.agent.orchestrator import run_pipeline
from app.analysis.context import AnalysisContext
from app.explain.rules import RULES
from app.explain.service import CONVENTIONS, causal_language, explain
from app.ingestion.coercion import build_analysis_view
from app.llm import grounding
from app.llm.providers import LLMProvider, OfflineProvider
from app.main import app
from app.profiling.schema import understand_schema
from app.sample import make_demo

warnings.filterwarnings("ignore")
client = TestClient(app)


def bundle_for(df: pd.DataFrame) -> dict:
    view, co = build_analysis_view(df)
    ctx = AnalysisContext(name="t.csv", df=view, raw=df, schema=understand_schema(view, co), coercions=co, load_report={},
                          n_total_rows=len(view), filters_desc=[], sample_size=100000)
    return json.loads(json.dumps(run_pipeline(ctx)))


def _datasets() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(7)
    n = 400
    x = rng.normal(50, 10, n)
    numeric_only = pd.DataFrame({"a": x, "b": 2 * x + rng.normal(0, 5, n), "c": rng.exponential(3, n), "d": rng.integers(0, 5, n)})
    categorical_only = pd.DataFrame({"colour": rng.choice(["red", "green", "blue"], n, p=[0.7, 0.2, 0.1]), "size": rng.choice(["S", "M", "L"], n), "ok": rng.choice(["yes", "no"], n)})
    tiny = pd.DataFrame({"v": rng.normal(size=25), "g": rng.choice(["x", "y"], 25)})
    dates = pd.DataFrame({"when": pd.date_range("2024-01-01", periods=n, freq="D").astype(str), "sales": np.linspace(10, 90, n) + rng.normal(0, 5, n),
                          "region": rng.choice(["N", "S"], n), "cost": rng.normal(20, 4, n), "units": rng.integers(1, 30, n)})
    return {"demo": make_demo(700), "numeric_only": numeric_only, "categorical_only": categorical_only, "tiny": tiny, "dated": dates}


@pytest.fixture(scope="module")
def bundles() -> dict[str, dict]:
    return {k: bundle_for(v) for k, v in _datasets().items()}


# ----------------------------------------------------------------- helpers
def _leaves(o, out):
    if isinstance(o, bool):
        return
    if isinstance(o, (int, float)):
        out.append(float(o))
    elif isinstance(o, str):
        out.extend(grounding.numbers_in(o, drop_citations=False))
    elif isinstance(o, dict):
        for k, v in o.items():
            _leaves(k, out)
            _leaves(v, out)
    elif isinstance(o, list):
        out.append(float(len(o)))
        for v in o:
            _leaves(v, out)


def allowed_numbers(bundle: dict, derived: list[float]) -> list[float]:
    vals: list[float] = []
    _leaves(bundle, vals)
    pool = grounding.fact_number_set([repr(v) for v in vals])
    for d in derived + CONVENTIONS:
        pool.extend([d, d / 100, d * 100])
    return pool


def text_of(ex: dict) -> str:
    return " ".join([*ex["meaning"], ex["takeaway"] or "", ex["caution"] or ""])


class Silent(LLMProvider):
    name, model = "fake", "fake-1"

    def __init__(self, reply: str):
        self.reply = reply

    def complete(self, system, messages, max_tokens=900, temperature=0.2):
        return self.reply


# ----------------------------------------------------------------- the core guarantee: no fabricated numbers
@pytest.mark.parametrize("name", ["demo", "numeric_only", "categorical_only", "tiny", "dated"])
def test_every_number_in_every_explanation_comes_from_the_computed_results(bundles, name):
    b = bundles[name]
    for page in RULES:
        ex = explain(b, page, {"ai": {"enabled": False}, "n_facts": 40}, OfflineProvider())
        if not ex["available"]:
            continue
        pool = allowed_numbers(b, ex["derived"])
        for x in grounding.numbers_in(text_of(ex)):
            if float(x).is_integer() and 0 <= x <= 3:
                continue
            assert grounding._supported(x, pool), f"[{name}/{page}] number {x} is not in the computed results: {text_of(ex)[:300]}"


@pytest.mark.parametrize("name", ["demo", "numeric_only", "categorical_only", "tiny", "dated"])
def test_wording_never_claims_causation(bundles, name):
    for page in RULES:
        ex = explain(bundles[name], page, {"ai": {"enabled": False}, "n_facts": 40}, OfflineProvider())
        if ex["available"]:
            assert not causal_language(text_of(ex)), f"[{name}/{page}] {text_of(ex)}"


def test_explanations_describe_the_actual_results(bundles):
    b = bundles["demo"]
    meta = {"ai": {"enabled": False}}
    pairs = sorted(b["correlation"]["pairs"], key=lambda p: -abs(p["r"]))
    corr = text_of(explain(b, "correlations", meta, OfflineProvider()))
    assert pairs[0]["a"] in corr and pairs[0]["b"] in corr and f"{pairs[0]['r']:.2f}" in corr
    over = text_of(explain(b, "overview", meta, OfflineProvider()))
    assert f"{b['overview']['rows']:,}" in over and str(b["overview"]["columns"]) in over
    qual = text_of(explain(b, "quality", meta, OfflineProvider()))
    assert b["quality"]["issues"][0]["title"].rstrip(".") in qual
    out = text_of(explain(b, "outliers", meta, OfflineProvider()))
    assert f"{b['outliers']['total_outlier_values']:,}" in out
    skewed = max(b["numeric"]["columns"].items(), key=lambda t: abs(t[1]["skew"]))
    assert skewed[0] in text_of(explain(b, "distributions", meta, OfflineProvider()))


def test_explanations_differ_between_datasets(bundles):
    a = text_of(explain(bundles["demo"], "overview", {}, OfflineProvider()))
    c = text_of(explain(bundles["numeric_only"], "overview", {}, OfflineProvider()))
    assert a != c and "customer_id" in text_of(explain(bundles["demo"], "variables", {}, OfflineProvider())) and "customer_id" not in c


# ----------------------------------------------------------------- applicability
def test_time_series_explanation_exists_only_with_a_datetime_column(bundles):
    assert explain(bundles["dated"], "timeseries", {}, OfflineProvider())["available"]
    assert explain(bundles["demo"], "timeseries", {}, OfflineProvider())["available"]
    for name in ["numeric_only", "categorical_only", "tiny"]:
        assert not explain(bundles[name], "timeseries", {}, OfflineProvider())["available"], name


def test_pages_that_do_not_apply_return_unavailable_or_a_polite_note(bundles):
    b = bundles["categorical_only"]
    assert not explain(b, "correlations", {}, OfflineProvider())["available"]
    assert not explain(b, "distributions", {}, OfflineProvider())["available"]
    assert explain(b, "categorical", {}, OfflineProvider())["available"]
    anom = explain(bundles["tiny"], "anomalies", {}, OfflineProvider())
    assert anom["available"] and "not run" in text_of(anom)


def test_focus_adds_a_sentence_about_the_selected_column(bundles):
    b = bundles["demo"]
    base = text_of(explain(b, "distributions", {}, OfflineProvider()))
    focused = text_of(explain(b, "distributions", {"focus": {"column": "age"}}, OfflineProvider()))
    assert "For 'age'" in focused and "For 'age'" not in base
    cat = text_of(explain(b, "categorical", {"focus": {"column": "plan"}}, OfflineProvider()))
    assert "For 'plan'" in cat


# ----------------------------------------------------------------- LLM layer is optional and cannot invent numbers
def test_llm_text_with_an_invented_number_is_rejected(bundles):
    b = bundles["demo"]
    good = explain(b, "overview", {}, OfflineProvider())
    liar = Silent("MEANING:\nThe dataset has 987654 rows and 77% are broken.\nTAKEAWAY:\nEverything is fine.\nCAUTION:\nBe careful, 424242 matters.")
    out = explain(b, "overview", {}, liar)
    assert "987654" not in text_of(out) and "424242" not in text_of(out)
    assert out["meaning"] == good["meaning"]  # the section with invented numbers was rejected and replaced by the computed text


def test_llm_text_claiming_causation_is_rejected(bundles):
    b = bundles["demo"]
    good = explain(b, "correlations", {}, OfflineProvider())
    top = sorted(b["correlation"]["pairs"], key=lambda p: -abs(p["r"]))[0]
    bad = Silent(f"MEANING:\n{top['a']} causes {top['b']} (r = {top['r']:.2f}).\nTAKEAWAY:\nIt leads to higher values.\nCAUTION:\nNone.")
    out = explain(b, "correlations", {}, bad)
    assert out["meaning"] == good["meaning"] and out["takeaway"] == good["takeaway"]  # both causal sections were rejected
    assert not causal_language(text_of(out))


def test_grounded_llm_wording_is_accepted_per_section(bundles):
    b = bundles["demo"]
    rows = f"{b['overview']['rows']:,}"
    ok = Silent(f"MEANING:\nThis file has {rows} rows to work with.\nTAKEAWAY:\nCheck the data-quality page first.\nCAUTION:\nThis made up 31337 percent.")
    out = explain(b, "overview", {}, ok)
    assert out["mode"] == "llm" and rows in out["meaning"][0] and out["takeaway"] == "Check the data-quality page first."
    assert "31337" not in text_of(out)  # the bad section fell back to the rule-based text


def test_a_failing_llm_falls_back_to_rules(bundles):
    class Boom(Silent):
        def complete(self, *a, **k):
            raise RuntimeError("down")
    out = explain(bundles["demo"], "quality", {}, Boom(""))
    assert out["available"] and out["mode"] == "rules"


# ----------------------------------------------------------------- API
@pytest.fixture(scope="module")
def ds_id():
    csv = make_demo(900).to_csv(index=False).encode()
    r = client.post("/api/datasets", files={"file": ("demo.csv", csv, "text/csv")})
    pid = r.json()["id"]
    for _ in range(150):
        if client.get(f"/api/datasets/{pid}/status").json()["status"] in {"done", "error"}:
            break
        time.sleep(0.4)
    return pid


def test_api_explains_every_page_without_an_llm_key(ds_id):
    cfg = client.get("/api/config").json()
    assert cfg["ai"]["enabled"] is False
    for page in RULES:
        r = client.post(f"/api/datasets/{ds_id}/explain", json={"page": page})
        assert r.status_code == 200, (page, r.text)
        body = r.json()
        assert body["available"] and body["mode"] == "rules" and body["meaning"] and body["takeaway"] and body["caution"], page


def test_api_explanation_follows_the_active_filters(ds_id):
    full = client.post(f"/api/datasets/{ds_id}/explain", json={"page": "overview"}).json()
    filt = client.post(f"/api/datasets/{ds_id}/explain", json={"page": "overview", "filters": [{"column": "plan", "op": "in", "values": ["Premium"]}]}).json()
    assert full["meaning"][0] != filt["meaning"][0] and "filtered" in text_of(filt).lower()


def test_api_relationship_focus_uses_the_computed_pair_detail(ds_id):
    r = client.post(f"/api/datasets/{ds_id}/explain", json={"page": "relationships", "focus": {"x": "tenure_months", "y": "total_charges"}}).json()
    detail = client.post(f"/api/datasets/{ds_id}/relationship", json={"x": "tenure_months", "y": "total_charges"}).json()
    assert detail["interpretation"] in r["meaning"]


def test_api_rejects_unknown_pages(ds_id):
    assert client.post(f"/api/datasets/{ds_id}/explain", json={"page": "nope"}).status_code == 422
    assert client.post("/api/datasets/missing/explain", json={"page": "overview"}).status_code == 404
