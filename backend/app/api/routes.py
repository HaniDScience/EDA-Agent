"""REST API routes."""
from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, File, UploadFile
from fastapi.responses import HTMLResponse, Response

from app import __version__
from app.analysis import anomalies, categorical, correlation, numeric, outliers, relationships, timeseries
from app.analysis.methodology import METHODS
from app.api import schemas as S
from app.api.services import get_bundle, get_ctx, scope_key, start_initial_analysis
from app.core.config import get_settings
from app.core.dataset import DatasetStore
from app.core.errors import DatasetNotFound, InvalidRequest, UploadError
from app.core.filters import apply_filters
from app.core.sanitize import display_value, to_py
from app.ingestion.coercion import build_analysis_view
from app.ingestion.loader import load_csv
from app.explain.service import PAGES as EXPLAIN_PAGES
from app.explain.service import explain as explain_page
from app.llm.analyst import AIAnalyst
from app.llm.facts import FactStore
from app.llm.providers import get_provider
from app.profiling.schema import understand_schema
from app.projects.service import ProjectService
from app.projects.versions import ANALYSIS_VERSION
from app.reporting import exporters
from app.reporting.builder import build_report
from app.sample import make_demo

settings = get_settings()
store = DatasetStore(settings.max_datasets_in_memory, settings.dataset_ttl_minutes)
projects = ProjectService.create(settings, store) if settings.persist_projects else None
provider = get_provider(settings)
router = APIRouter(prefix="/api")


# ------------------------------------------------------------------ meta
@router.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "version": __version__}


@router.get("/config")
def config() -> dict[str, Any]:
    return {"version": __version__, "ai": {"enabled": provider.available, "provider": provider.name, "model": provider.model},
            "persistence": {"enabled": projects is not None, "analysis_version": ANALYSIS_VERSION},
            "limits": {"max_upload_mb": settings.max_upload_mb, "max_rows": settings.max_rows, "sample_size": settings.sample_size}}


@router.get("/methodology")
def methodology() -> dict[str, Any]:
    return METHODS


# ------------------------------------------------------------------ datasets
def _register(df: pd.DataFrame, name: str, report: dict[str, Any]) -> dict[str, Any]:
    raw = df
    view, coercions = build_analysis_view(raw)
    schema = understand_schema(view, coercions)
    ds = store.add(name, raw, view, schema, coercions, report)
    if projects is not None:
        project = projects.register(ds).to_api()  # saves the project and starts its analysis
    else:
        project = None
        start_initial_analysis(ds, settings)
    return {"id": ds.id, "name": name, "rows": len(raw), "columns": raw.shape[1], "load": report, "project": project}


@router.post("/datasets")
def upload(file: UploadFile = File(...)) -> dict[str, Any]:
    name = Path(file.filename or "dataset.csv").name  # never trust client paths
    workdir = settings.upload_path / uuid.uuid4().hex  # isolated per upload
    workdir.mkdir(parents=True, exist_ok=True)
    target = workdir / "data.csv"
    limit = settings.max_upload_mb * 1024 * 1024
    written = 0
    try:
        with open(target, "wb") as out:
            while chunk := file.file.read(1024 * 1024):
                written += len(chunk)
                if written > limit:
                    raise UploadError(f"The file is larger than the {settings.max_upload_mb} MB limit",
                                      f"Received more than {settings.max_upload_mb} MB.", "Upload a smaller file or a sample of the data.", status=413)
                out.write(chunk)
        df, report = load_csv(target, name, settings)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)  # uploaded bytes are never kept on disk
    return _register(df, name, report.to_dict())


@router.post("/datasets/demo")
def demo() -> dict[str, Any]:
    from app.ingestion.loader import LoadReport
    df = make_demo()
    rep = LoadReport(filename="demo_customers.csv", size_bytes=int(df.memory_usage(deep=True).sum()), encoding="utf-8", delimiter=",", has_header=True)
    rep.max_rows = settings.max_rows
    return _register(df, "demo_customers.csv", rep.to_dict())


@router.get("/datasets/{ds_id}/status")
def status(ds_id: str) -> dict[str, Any]:
    ds = store.get(ds_id)
    return {"id": ds.id, "name": ds.name, **ds.job.to_dict()}


@router.delete("/datasets/{ds_id}")
def delete(ds_id: str) -> dict[str, str]:
    if projects is not None:
        projects.delete(ds_id)
    else:
        store.delete(ds_id)
    return {"status": "deleted"}


# ------------------------------------------------------------------ projects (saved analyses)
def _projects() -> ProjectService:
    if projects is None:
        raise InvalidRequest("Project history is turned off", "The server runs with PERSIST_PROJECTS=false.", "Enable it in backend/.env to keep analyses.", status=404)
    return projects


@router.get("/projects")
def list_projects() -> dict[str, Any]:
    items = [p.to_api() for p in _projects().list()]
    return {"projects": items, "count": len(items), "analysis_version": ANALYSIS_VERSION}


@router.get("/projects/{project_id}")
def get_project(project_id: str) -> dict[str, Any]:
    rec = _projects().get(project_id)
    if rec is None:
        raise DatasetNotFound("Project not found", "It may have been deleted.", "Choose another project or upload a dataset.")
    return rec.to_api()


@router.post("/projects/{project_id}/open")
def open_project(project_id: str) -> dict[str, Any]:
    """Restore a saved project into memory (no re-upload; the analysis is recomputed only if it was interrupted or outdated)."""
    return _projects().open(project_id).to_api()


@router.delete("/projects/{project_id}")
def delete_project(project_id: str) -> dict[str, str]:
    if not _projects().delete(project_id):
        raise DatasetNotFound("Project not found", "It may already have been deleted.", "Refresh the list.")
    return {"status": "deleted"}


# ------------------------------------------------------------------ analysis
@router.post("/datasets/{ds_id}/analysis")
def analysis(ds_id: str, req: S.AnalysisReq) -> dict[str, Any]:
    ds = store.get(ds_id)
    if ds.job.status in {"pending", "running"}:
        raise InvalidRequest("The analysis is still running", "Wait for the progress indicator to finish.", status=409)
    if ds.job.status == "error":
        raise InvalidRequest(ds.job.error["title"], ds.job.error["detail"], ds.job.error["hint"], status=500)
    return get_bundle(ds, req.filters, req.sample_size, settings)


@router.post("/datasets/{ds_id}/distribution")
def distribution(ds_id: str, req: S.DistributionReq) -> dict[str, Any]:
    ds = store.get(ds_id)
    key = f"dist:{scope_key(req.filters, req.sample_size, settings)}:{req.column}:{req.bins}:{req.scale}"
    return ds.cached(key, lambda: to_py(numeric.distribution(get_ctx(ds, req.filters, req.sample_size, settings), req.column, req.bins, req.scale)))


@router.post("/datasets/{ds_id}/categorical")
def categorical_detail(ds_id: str, req: S.CategoricalReq) -> dict[str, Any]:
    ds = store.get(ds_id)
    return to_py(categorical.detail(get_ctx(ds, req.filters, req.sample_size, settings), req.column, req.top_n, req.sort))


@router.post("/datasets/{ds_id}/relationship")
def relationship(ds_id: str, req: S.RelationshipReq) -> dict[str, Any]:
    ds = store.get(ds_id)
    key = f"rel:{scope_key(req.filters, req.sample_size, settings)}:{req.x}:{req.y}"
    return ds.cached(key, lambda: to_py(relationships.relationship(get_ctx(ds, req.filters, req.sample_size, settings), req.x, req.y)))


@router.post("/datasets/{ds_id}/correlation")
def correlation_matrix(ds_id: str, req: S.CorrelationReq) -> dict[str, Any]:
    ds = store.get(ds_id)
    key = f"corr:{scope_key(req.filters, req.sample_size, settings)}:{req.method}:{','.join(req.columns or [])}:{req.min_abs}"
    return ds.cached(key, lambda: to_py(correlation.run(get_ctx(ds, req.filters, req.sample_size, settings), req.method, req.columns, req.min_abs)))


@router.post("/datasets/{ds_id}/outliers/rows")
def outlier_rows(ds_id: str, req: S.OutlierRowsReq) -> dict[str, Any]:
    ds = store.get(ds_id)
    return to_py(outliers.rows(get_ctx(ds, req.filters, req.sample_size, settings), req.column, req.method, req.limit, req.offset, req.side))


@router.post("/datasets/{ds_id}/anomalies")
def anomaly_run(ds_id: str, req: S.AnomalyReq) -> dict[str, Any]:
    ds = store.get(ds_id)
    key = f"anom:{scope_key(req.filters, req.sample_size, settings)}:{req.contamination}:{req.n_neighbors}"
    return ds.cached(key, lambda: to_py(anomalies.run(get_ctx(ds, req.filters, req.sample_size, settings), req.contamination, req.n_neighbors, settings.anomaly_sample_size)))


@router.post("/datasets/{ds_id}/timeseries")
def timeseries_run(ds_id: str, req: S.TimeSeriesReq) -> dict[str, Any]:
    ds = store.get(ds_id)
    ctx = get_ctx(ds, req.filters, req.sample_size, settings)
    return to_py(timeseries.series(ctx, req.date_column, req.freq, req.metric, req.agg, req.window))


@router.get("/datasets/{ds_id}/filter-options")
def filter_options(ds_id: str) -> dict[str, Any]:
    """Describe every filterable column (always computed on the unfiltered data)."""
    ds = store.get(ds_id)

    def build() -> dict[str, Any]:
        cols = []
        for c, cs in ds.schema.columns.items():
            s = ds.df[c]
            if cs.role in {"categorical", "boolean", "binary", "high_cardinality"}:
                vc = s.value_counts().head(60)
                vals = [{"value": (str(int(v)) if isinstance(v, float) and float(v).is_integer() else str(v)), "count": int(k)} for v, k in vc.items()]
                cols.append({"column": c, "type": "categorical", "values": vals, "n_unique": cs.n_unique, "has_missing": bool(s.isna().any()), "truncated": cs.n_unique > 60})
            elif cs.is_numeric:
                nn = pd.to_numeric(s, errors="coerce").dropna()
                if len(nn):
                    cols.append({"column": c, "type": "numeric", "min": float(nn.min()), "max": float(nn.max()), "has_missing": bool(s.isna().any())})
            elif cs.role == "datetime":
                nn = s.dropna()
                if len(nn):
                    cols.append({"column": c, "type": "date", "min": str(nn.min())[:10], "max": str(nn.max())[:10], "has_missing": bool(s.isna().any())})
        return {"columns": to_py(cols)}
    return ds.cached("filter-options", build)


@router.post("/datasets/{ds_id}/records")
def records(ds_id: str, req: S.RecordsReq) -> dict[str, Any]:
    ds = store.get(ds_id)
    ctx = get_ctx(ds, req.filters, req.sample_size, settings)
    view = ctx.df
    if req.indices is not None:
        idx = [i for i in dict.fromkeys(req.indices) if i in view.index][:5000]
        view = view.loc[idx]
    if req.where:
        view = apply_filters(view, req.where)
    total = len(view)
    page = view.iloc[req.offset: req.offset + req.limit]
    raw = ctx.raw.loc[page.index]
    cols = [c for c in (req.columns or list(raw.columns)) if c in raw.columns]
    rows = [{"__index": int(i), **{c: display_value(raw.at[i, c], 80) for c in cols}} for i in raw.index]
    return {"total": total, "offset": req.offset, "limit": req.limit, "columns": cols, "rows": rows}


# ------------------------------------------------------------------ AI analyst & report
def _analyst(ds, req: S.Scoped) -> AIAnalyst:
    bundle = get_bundle(ds, req.filters, req.sample_size, settings)
    return ds.cached("analyst:" + scope_key(req.filters, req.sample_size, settings), lambda: AIAnalyst(provider, bundle))


@router.post("/datasets/{ds_id}/assistant")
def assistant(ds_id: str, req: S.AssistantReq) -> dict[str, Any]:
    ds = store.get(ds_id)
    hist = [{"role": m["role"], "content": m["content"][:2000]} for m in req.history if m.get("role") in {"user", "assistant"} and m.get("content")]
    return to_py(_analyst(ds, req).answer(req.question, hist))


@router.get("/datasets/{ds_id}/assistant/suggestions")
def suggestions(ds_id: str) -> dict[str, Any]:
    ds = store.get(ds_id)
    tgt = ds.schema.target_candidates[0] if ds.schema.target_candidates else None
    num = ds.schema.numeric()
    qs = ["What are the biggest data-quality problems?", "What should I investigate first?", "Which variables are most strongly related?",
          "What are the most important findings?", "Summarize this dataset for a data scientist."]
    if num:
        qs.insert(3, f"Explain the distribution of {num[0]}.")
    if tgt:
        qs.insert(4, f"Which columns might be useful for predicting {tgt}?")
    return {"questions": qs[:7]}


def _report(ds, req: S.Scoped):
    key = "report:" + scope_key(req.filters, req.sample_size, settings)

    def build():
        ctx = get_ctx(ds, req.filters, req.sample_size, settings)
        return build_report(ctx, get_bundle(ds, req.filters, req.sample_size, settings), provider)
    return ds.cached(key, build)


@router.post("/datasets/{ds_id}/report")
def report(ds_id: str, req: S.ReportReq) -> Response:
    ds = store.get(ds_id)
    rep = _report(ds, req)
    base = Path(ds.name).stem.replace(" ", "_")[:60] or "dataset"
    if req.format == "pdf":
        return Response(exporters.to_pdf(rep), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{base}_eda_report.pdf"'})
    if req.format == "md":
        return Response(exporters.to_markdown_zip(rep), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{base}_eda_report_markdown.zip"'})
    return HTMLResponse(exporters.to_html(rep), headers={"Content-Disposition": f'inline; filename="{base}_eda_report.html"'})


# ------------------------------------------------------------------ plain-English explanations
@router.post("/datasets/{ds_id}/explain")
def explain(ds_id: str, req: S.ExplainReq) -> dict[str, Any]:
    """A data-driven explanation for one page. Built from the computed bundle (and, for a selected pair, its computed detail)."""
    if req.page not in EXPLAIN_PAGES:
        raise InvalidRequest("Unknown page", f"Cannot explain '{req.page}'.", "Choose one of: " + ", ".join(EXPLAIN_PAGES), status=422)
    ds = store.get(ds_id)
    focus = {k: v for k, v in req.focus.items() if k in {"column", "x", "y"}}
    key = f"explain:{scope_key(req.filters, req.sample_size, settings)}:{req.page}:{sorted(focus.items())}:{provider.name}"

    def build() -> dict[str, Any]:
        bundle = get_bundle(ds, req.filters, req.sample_size, settings)
        meta: dict[str, Any] = {"focus": focus, "ai": {"enabled": provider.available, "provider": provider.name, "model": provider.model}}
        if req.page == "analyst":
            meta["n_facts"] = len(FactStore(bundle).facts)
        if req.page == "relationships" and focus.get("x") and focus.get("y") and focus["x"] != focus["y"]:
            rk = f"rel:{scope_key(req.filters, req.sample_size, settings)}:{focus['x']}:{focus['y']}"
            try:  # same cache entry the Relationships page itself uses
                meta["detail"] = ds.cached(rk, lambda: to_py(relationships.relationship(get_ctx(ds, req.filters, req.sample_size, settings), focus["x"], focus["y"])))
            except Exception:
                meta["detail"] = None
        return to_py(explain_page(bundle, req.page, meta, provider))
    return ds.cached(key, build)
