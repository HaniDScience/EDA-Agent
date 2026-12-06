"""REST API routes.

Every handler that touches a dataset receives it from the AccessGateway through a dependency (viewer / editor / owner), so a
route cannot reach data without a permission check. Required roles:

    viewer  read results: status, analysis, charts, filters, records, explanations, reports; anomalies with default settings
    editor  + AI Analyst questions, custom anomaly settings, a different sample size (new compute / changed analysis settings)
    owner   + delete (and, later, share)
"""
from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, Depends, File, Header, UploadFile
from fastapi.responses import HTMLResponse, Response

from app import __version__
from app.analysis import anomalies, categorical, correlation, numeric, outliers, relationships, timeseries
from app.analysis.methodology import METHODS
from app.api import schemas as S
from app.api.context import AppContext
from app.api.services import get_bundle, get_ctx, scope_key, start_initial_analysis
from app.auth.access import Granted
from app.auth.policy import authz
from app.auth.principal import DEMO_OWNER_ID, Principal
from app.core.errors import DatasetNotFound, Forbidden, InvalidRequest, UploadError
from app.core.filters import apply_filters
from app.core.sanitize import display_value, to_py
from app.explain.service import PAGES as EXPLAIN_PAGES
from app.explain.service import explain as explain_page
from app.ingestion.coercion import build_analysis_view
from app.ingestion.loader import LoadReport, load_csv
from app.llm.analyst import AIAnalyst
from app.llm.facts import FactStore
from app.profiling.schema import understand_schema
from app.projects.demo import DEMO_ID, DEMO_NAME
from app.projects.quota import describe as describe_quota, effective_quota
from app.projects.versions import ANALYSIS_VERSION
from app.reporting import exporters
from app.reporting.builder import build_report
from app.persistence.projects import utcnow as utcnow_iso
from app.sample import make_demo


def build_router(ctx: AppContext) -> APIRouter:
    router = APIRouter(prefix="/api")
    settings = ctx.settings  # (store / projects / ctx.provider are read from ctx on every call, so they can be swapped in tests)

    # ------------------------------------------------------------------ who is calling
    @authz("optional")
    def optional_user(authorization: str | None = Header(default=None)) -> Principal:
        """Anonymous callers are allowed through here; only the public demo accepts them (the gateway enforces that)."""
        return ctx.admit(ctx.auth.authenticate(authorization, required=False))

    @authz("signed_in")
    def current_user(authorization: str | None = Header(default=None)) -> Principal:
        return ctx.admit(ctx.auth.authenticate(authorization, required=True))

    def dataset_access(need: str):
        @authz("dataset", need)
        def dep(ds_id: str, principal: Principal = Depends(optional_user)) -> Granted:
            return ctx.gateway.require(principal, ds_id, need)
        return dep

    def project_access(need: str):
        @authz("dataset", need)
        def dep(project_id: str, principal: Principal = Depends(optional_user)) -> Granted:
            return ctx.gateway.require(principal, project_id, need)
        return dep

    def meta_access(need: str):
        """Authorization only (no data is loaded): for the project record and for deleting, which must work even if files are damaged."""
        @authz("dataset", need)
        def dep(project_id: str, principal: Principal = Depends(optional_user)) -> tuple[str, str]:
            return project_id, ctx.gateway.authorize(principal, project_id, need)[0]
        return dep

    @authz("dataset", "owner")
    def dataset_meta_owner(ds_id: str, principal: Principal = Depends(optional_user)) -> tuple[str, str]:
        return ds_id, ctx.gateway.authorize(principal, ds_id, "owner")[0]

    viewer, editor = dataset_access("viewer"), dataset_access("editor")
    project_viewer, project_meta_viewer, project_meta_owner = project_access("viewer"), meta_access("viewer"), meta_access("owner")

    def scoped(g: Granted, req: S.Scoped):
        """Viewers look at the saved analysis. Changing the analysis sample is changing its settings, which needs editor access."""
        if g.role == "viewer" and req.sample_size not in (None, settings.sample_size):
            raise Forbidden("Viewers cannot change the analysis sample size", "That re-runs the analysis with different settings.", "Ask the owner for editor access.")
        return g.ds


    # ------------------------------------------------------------------ meta (public)
    @router.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__}

    @router.get("/config")
    def config() -> dict[str, Any]:
        ps = ctx.platform.get()
        return {"version": __version__, "ai": {"enabled": ctx.provider.available and ps["ai_analyst_enabled"], "provider": ctx.provider.name, "model": ctx.provider.model,
                                                "switched_off": not ps["ai_analyst_enabled"]},
                "persistence": {"enabled": ctx.projects is not None, "analysis_version": ANALYSIS_VERSION},
                "auth": {"mode": settings.auth_mode, "demo_public": ctx.demo is not None and ps["demo_enabled"]},
                "limits": {"max_upload_mb": ps["max_upload_mb"], "max_rows": settings.max_rows, "sample_size": settings.sample_size},
                # what the sign-in page and the app shell need before anyone is signed in (nothing sensitive)
                "platform": {"registration_enabled": ps["registration_enabled"], "google_auth_enabled": ps["google_auth_enabled"],
                             "maintenance": {"enabled": ps["maintenance_mode"], "message": ps["maintenance_message"] if ps["maintenance_mode"] else ""},
                             "features": {"ai_analyst": ps["ai_analyst_enabled"], "report_export": ps["report_export_enabled"], "demo": ps["demo_enabled"]}}}

    @router.get("/methodology")
    def methodology() -> dict[str, Any]:
        return METHODS

    @router.get("/me")
    def me(principal: Principal = Depends(current_user)) -> dict[str, Any]:
        return {"user": {**principal.to_api(), "super_admin": ctx.is_super_admin(principal)}}

    _last_beat: dict[str, float] = {}

    @router.post("/presence/heartbeat", status_code=204)
    def heartbeat(principal: Principal = Depends(current_user)) -> Response:
        """The browser calls this about once a minute while the tab is visible. It only stamps profiles.last_seen_at (throttled),
        which is what "online" and "active users" on the admin overview are computed from."""
        import time as _t
        if ctx.rest is not None and not principal.anonymous and settings.auth_mode == "supabase":
            now = _t.time()
            if now - _last_beat.get(principal.user_id, 0) >= 30:
                _last_beat[principal.user_id] = now
                try:
                    ctx.rest.update("profiles", {"id": f"eq.{principal.user_id}"}, {"last_seen_at": utcnow_iso()}, service=True)
                except Exception:
                    pass  # presence is best-effort and must never break the app
        return Response(status_code=204)

    # ------------------------------------------------------------------ datasets
    def _register(df: pd.DataFrame, name: str, report: dict[str, Any], owner_id: str, size_bytes: int = 0) -> dict[str, Any]:
        raw = df
        view, coercions = build_analysis_view(raw)
        schema = understand_schema(view, coercions)
        ds = ctx.store.add(name, raw, view, schema, coercions, report, owner_id=owner_id)
        if ctx.projects is not None:
            project = ctx.projects.register(ds, size_bytes).to_api()  # saves the project and starts its analysis
        else:
            project = None
            start_initial_analysis(ds, settings)
        return {"id": ds.id, "name": name, "rows": len(raw), "columns": raw.shape[1], "load": report, "project": project}

    @router.post("/datasets")
    def upload(file: UploadFile = File(...), principal: Principal = Depends(current_user)) -> dict[str, Any]:
        name = Path(file.filename or "dataset.csv").name  # never trust client paths
        q = effective_quota(ctx.rest, settings, principal.user_id) if ctx.projects is not None else None
        quota = q.bytes if q is not None else None          # None = no limit; 0 = uploads turned off
        used = ctx.projects.repo.usage(principal.user_id)[1] if (ctx.projects is not None and quota is not None) else 0
        if quota is not None and used >= quota:
            raise UploadError("Your storage quota is full" if quota else "Uploads are turned off for your account",
                              f"You have used {used // 1048576} MB of your {describe_quota(q)} quota." if quota else "Your storage quota is 0 MB.",
                              "Delete a dataset you no longer need, then upload again." if quota else "Contact the administrator if you need storage.", status=413)
        workdir = settings.upload_path / uuid.uuid4().hex  # isolated per upload
        workdir.mkdir(parents=True, exist_ok=True)
        target = workdir / "data.csv"
        max_mb = ctx.platform.get()["max_upload_mb"]
        limit = max_mb * 1024 * 1024
        written = 0
        try:
            with open(target, "wb") as out:
                while chunk := file.file.read(1024 * 1024):
                    written += len(chunk)
                    if quota is not None and used + written > quota:
                        raise UploadError("This file would exceed your storage quota", f"Your quota is {describe_quota(q)} and {used // 1048576} MB is already used.",
                                          "Delete a dataset you no longer need, or upload a smaller file.", status=413)
                    if written > limit:
                        raise UploadError(f"The file is larger than the {max_mb} MB limit",
                                          f"Received more than {max_mb} MB.", "Upload a smaller file or a sample of the data.", status=413)
                    out.write(chunk)
            df, report = load_csv(target, name, settings)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)  # uploaded bytes are never kept on disk
        if quota is not None and ctx.projects is not None and ctx.projects.repo.usage(principal.user_id)[1] + written > quota:   # (a parallel upload may have landed meanwhile)
            raise UploadError("This file would exceed your storage quota", f"Your quota is {describe_quota(q)}.", "Delete a dataset you no longer need, then upload again.", status=413)
        return _register(df, name, report.to_dict(), principal.user_id, written)

    @router.post("/datasets/demo")
    def demo(principal: Principal = Depends(optional_user)) -> dict[str, Any]:
        ctx.feature("demo_enabled", "The demo dataset")
        if ctx.demo is not None:  # accounts mode: the one shared, read-only demo; nothing is created for the caller
            ds = ctx.demo.ensure()
            return {"id": DEMO_ID, "name": DEMO_NAME, "rows": len(ds.raw), "columns": ds.raw.shape[1], "load": ds.load_report, "project": None, "read_only": True}
        df = make_demo()
        rep = LoadReport(filename=DEMO_NAME, size_bytes=int(df.memory_usage(deep=True).sum()), encoding="utf-8", delimiter=",", has_header=True)
        rep.max_rows = settings.max_rows
        return _register(df, DEMO_NAME, rep.to_dict(), principal.user_id, rep.size_bytes)

    @router.get("/datasets/{ds_id}/status")
    def status(g: Granted = Depends(viewer)) -> dict[str, Any]:
        return {"id": g.ds.id, "name": g.ds.name, "role": g.role, "read_only": g.role == "viewer", **g.ds.job.to_dict()}

    def _delete(ds_id: str) -> dict[str, str]:
        if ctx.projects is not None:
            ctx.projects.delete(ds_id)
        else:
            ctx.store.delete(ds_id)
        return {"status": "deleted"}

    @router.delete("/datasets/{ds_id}")
    def delete(grant: tuple[str, str] = Depends(dataset_meta_owner)) -> dict[str, str]:
        return _delete(grant[0])

    # ------------------------------------------------------------------ projects (saved analyses)
    def _projects():
        if ctx.projects is None:
            raise InvalidRequest("Project history is turned off", "The server runs with PERSIST_PROJECTS=false.", "Enable it in backend/.env to keep analyses.", status=404)
        return ctx.projects

    @router.get("/projects")
    def list_projects(principal: Principal = Depends(current_user)) -> dict[str, Any]:
        svc = _projects()
        items = [p.to_api("owner") for p in svc.list(principal.user_id)]
        shared = [p.to_api(role) for p, role in svc.repo.list_shared_with(principal.user_id)]
        return {"projects": items, "shared": shared, "count": len(items), "analysis_version": ANALYSIS_VERSION}

    @router.get("/dashboard")
    def dashboard(principal: Principal = Depends(current_user)) -> dict[str, Any]:
        """The caller's own numbers only: everything is computed from rows they own or that were shared with them."""
        svc = _projects()
        mine = svc.list(principal.user_id)
        shared = svc.repo.list_shared_with(principal.user_id)
        names = {p.id: p.name for p in mine}
        events = []
        for e in (svc.activity.recent(principal.user_id, 10) if svc.activity is not None else []):
            events.append({"at": e["created_at"], "event": e["event_type"], "dataset_id": e.get("entity_id"), "dataset_name": names.get(e.get("entity_id") or "")})
        return {"totals": {"datasets": len(mine), "analyses_completed": sum(1 for p in mine if p.status == "ready"), "shared_with_me": len(shared),
                           "storage_used_bytes": sum(p.size_bytes for p in mine), "storage_quota_bytes": effective_quota(ctx.rest, settings, principal.user_id).bytes},
                "recent_projects": [p.to_api("owner") for p in mine[:5]], "shared": [p.to_api(r) for p, r in shared[:5]], "recent_activity": events}

    @router.get("/projects/{project_id}")
    def get_project(grant: tuple[str, str] = Depends(project_meta_viewer)) -> dict[str, Any]:
        rec = _projects().get(grant[0])
        if rec is None:
            raise DatasetNotFound("Project not found", "It may have been deleted.", "Choose another project or upload a dataset.")
        return rec.to_api(grant[1])

    @router.post("/projects/{project_id}/open")
    def open_project(g: Granted = Depends(project_viewer)) -> dict[str, Any]:
        """Restore a saved project into memory (no re-upload; the analysis is recomputed only if it was interrupted or outdated)."""
        if g.ds.owner_id == DEMO_OWNER_ID:  # the shared demo has no saved project; it is simply ready to view
            return {"id": DEMO_ID, "name": DEMO_NAME, "status": "ready", "rows": len(g.ds.raw), "columns": g.ds.raw.shape[1], "role": "viewer",
                    "read_only": True, "created_at": None, "analyzed_at": None, "analysis_version": ANALYSIS_VERSION, "error": None, "warnings": 0}
        return _projects().open(g.ds.id).to_api(g.role)

    @router.delete("/projects/{project_id}")
    def delete_project(grant: tuple[str, str] = Depends(project_meta_owner)) -> dict[str, str]:
        _projects()
        return _delete(grant[0])

    # ------------------------------------------------------------------ analysis
    @router.post("/datasets/{ds_id}/analysis")
    def analysis(req: S.AnalysisReq, g: Granted = Depends(viewer)) -> dict[str, Any]:
        ds = scoped(g, req)
        if ds.job.status in {"pending", "running"}:
            raise InvalidRequest("The analysis is still running", "Wait for the progress indicator to finish.", status=409)
        if ds.job.status == "error":
            raise InvalidRequest(ds.job.error["title"], ds.job.error["detail"], ds.job.error["hint"], status=500)
        return get_bundle(ds, req.filters, req.sample_size, settings)

    @router.post("/datasets/{ds_id}/distribution")
    def distribution(req: S.DistributionReq, g: Granted = Depends(viewer)) -> dict[str, Any]:
        ds = scoped(g, req)
        key = f"dist:{scope_key(req.filters, req.sample_size, settings)}:{req.column}:{req.bins}:{req.scale}"
        return ds.cached(key, lambda: to_py(numeric.distribution(get_ctx(ds, req.filters, req.sample_size, settings), req.column, req.bins, req.scale)))

    @router.post("/datasets/{ds_id}/categorical")
    def categorical_detail(req: S.CategoricalReq, g: Granted = Depends(viewer)) -> dict[str, Any]:
        ds = scoped(g, req)
        return to_py(categorical.detail(get_ctx(ds, req.filters, req.sample_size, settings), req.column, req.top_n, req.sort))

    @router.post("/datasets/{ds_id}/relationship")
    def relationship(req: S.RelationshipReq, g: Granted = Depends(viewer)) -> dict[str, Any]:
        ds = scoped(g, req)
        key = f"rel:{scope_key(req.filters, req.sample_size, settings)}:{req.x}:{req.y}"
        return ds.cached(key, lambda: to_py(relationships.relationship(get_ctx(ds, req.filters, req.sample_size, settings), req.x, req.y)))

    @router.post("/datasets/{ds_id}/correlation")
    def correlation_matrix(req: S.CorrelationReq, g: Granted = Depends(viewer)) -> dict[str, Any]:
        ds = scoped(g, req)
        key = f"corr:{scope_key(req.filters, req.sample_size, settings)}:{req.method}:{','.join(req.columns or [])}:{req.min_abs}"
        return ds.cached(key, lambda: to_py(correlation.run(get_ctx(ds, req.filters, req.sample_size, settings), req.method, req.columns, req.min_abs)))

    @router.post("/datasets/{ds_id}/outliers/rows")
    def outlier_rows(req: S.OutlierRowsReq, g: Granted = Depends(viewer)) -> dict[str, Any]:
        ds = scoped(g, req)
        return to_py(outliers.rows(get_ctx(ds, req.filters, req.sample_size, settings), req.column, req.method, req.limit, req.offset, req.side))

    @router.post("/datasets/{ds_id}/anomalies")
    def anomaly_run(req: S.AnomalyReq, g: Granted = Depends(viewer)) -> dict[str, Any]:
        ds = scoped(g, req)
        d = S.AnomalyReq.model_fields
        if g.role == "viewer" and (req.contamination, req.n_neighbors) != (d["contamination"].default, d["n_neighbors"].default):
            raise Forbidden("Viewers cannot change the anomaly settings", "Custom settings run a new analysis.", "Ask the owner for editor access.")
        key = f"anom:{scope_key(req.filters, req.sample_size, settings)}:{req.contamination}:{req.n_neighbors}"
        return ds.cached(key, lambda: to_py(anomalies.run(get_ctx(ds, req.filters, req.sample_size, settings), req.contamination, req.n_neighbors, settings.anomaly_sample_size)))

    @router.post("/datasets/{ds_id}/timeseries")
    def timeseries_run(req: S.TimeSeriesReq, g: Granted = Depends(viewer)) -> dict[str, Any]:
        ds = scoped(g, req)
        actx = get_ctx(ds, req.filters, req.sample_size, settings)
        return to_py(timeseries.series(actx, req.date_column, req.freq, req.metric, req.agg, req.window))

    @router.get("/datasets/{ds_id}/filter-options")
    def filter_options(g: Granted = Depends(viewer)) -> dict[str, Any]:
        """Describe every filterable column (always computed on the unfiltered data)."""
        ds = g.ds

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
    def records(req: S.RecordsReq, g: Granted = Depends(viewer)) -> dict[str, Any]:
        ds = scoped(g, req)
        actx = get_ctx(ds, req.filters, req.sample_size, settings)
        view = actx.df
        if req.indices is not None:
            idx = [i for i in dict.fromkeys(req.indices) if i in view.index][:5000]
            view = view.loc[idx]
        if req.where:
            view = apply_filters(view, req.where)
        total = len(view)
        page = view.iloc[req.offset: req.offset + req.limit]
        raw = actx.raw.loc[page.index]
        cols = [c for c in (req.columns or list(raw.columns)) if c in raw.columns]
        rows = [{"__index": int(i), **{c: display_value(raw.at[i, c], 80) for c in cols}} for i in raw.index]
        return {"total": total, "offset": req.offset, "limit": req.limit, "columns": cols, "rows": rows}


    # ------------------------------------------------------------------ AI analyst & report
    def _analyst(ds, req: S.Scoped) -> AIAnalyst:
        bundle = get_bundle(ds, req.filters, req.sample_size, settings)
        prov = ctx.active_provider()
        return ds.cached(f"analyst:{prov.name}:" + scope_key(req.filters, req.sample_size, settings), lambda: AIAnalyst(prov, bundle))

    @router.post("/datasets/{ds_id}/assistant")
    def assistant(req: S.AssistantReq, g: Granted = Depends(editor)) -> dict[str, Any]:
        ctx.feature("ai_analyst_enabled", "The AI Analyst")
        ds = scoped(g, req)
        hist = [{"role": m["role"], "content": m["content"][:2000]} for m in req.history if m.get("role") in {"user", "assistant"} and m.get("content")]
        return to_py(_analyst(ds, req).answer(req.question, hist))

    @router.get("/datasets/{ds_id}/assistant/suggestions")
    def suggestions(g: Granted = Depends(viewer)) -> dict[str, Any]:
        ds = g.ds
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
        prov = ctx.active_provider()
        key = f"report:{prov.name}:" + scope_key(req.filters, req.sample_size, settings)

        def build():
            actx = get_ctx(ds, req.filters, req.sample_size, settings)
            return build_report(actx, get_bundle(ds, req.filters, req.sample_size, settings), prov)
        return ds.cached(key, build)

    @router.post("/datasets/{ds_id}/report")
    def report(req: S.ReportReq, g: Granted = Depends(viewer)) -> Response:
        ctx.feature("report_export_enabled", "Report export")
        ds = scoped(g, req)
        rep = _report(ds, req)
        base = Path(ds.name).stem.replace(" ", "_")[:60] or "dataset"
        if req.format == "pdf":
            return Response(exporters.to_pdf(rep), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{base}_eda_report.pdf"'})
        if req.format == "md":
            return Response(exporters.to_markdown_zip(rep), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{base}_eda_report_markdown.zip"'})
        return HTMLResponse(exporters.to_html(rep), headers={"Content-Disposition": f'inline; filename="{base}_eda_report.html"'})


    # ------------------------------------------------------------------ plain-English explanations
    @router.post("/datasets/{ds_id}/explain")
    def explain(req: S.ExplainReq, g: Granted = Depends(viewer)) -> dict[str, Any]:
        """A data-driven explanation for one page. Built from the computed bundle (and, for a selected pair, its computed detail)."""
        if req.page not in EXPLAIN_PAGES:
            raise InvalidRequest("Unknown page", f"Cannot explain '{req.page}'.", "Choose one of: " + ", ".join(EXPLAIN_PAGES), status=422)
        ds = scoped(g, req)
        focus = {k: v for k, v in req.focus.items() if k in {"column", "x", "y"}}
        prov = ctx.active_provider()
        key = f"explain:{scope_key(req.filters, req.sample_size, settings)}:{req.page}:{sorted(focus.items())}:{prov.name}"

        def build() -> dict[str, Any]:
            bundle = get_bundle(ds, req.filters, req.sample_size, settings)
            meta: dict[str, Any] = {"focus": focus, "ai": {"enabled": prov.available, "provider": prov.name, "model": prov.model}}
            if req.page == "analyst":
                meta["n_facts"] = len(FactStore(bundle).facts)
            if req.page == "relationships" and focus.get("x") and focus.get("y") and focus["x"] != focus["y"]:
                rk = f"rel:{scope_key(req.filters, req.sample_size, settings)}:{focus['x']}:{focus['y']}"
                try:  # same cache entry the Relationships page itself uses
                    meta["detail"] = ds.cached(rk, lambda: to_py(relationships.relationship(get_ctx(ds, req.filters, req.sample_size, settings), focus["x"], focus["y"])))
                except Exception:
                    meta["detail"] = None
            return to_py(explain_page(bundle, req.page, meta, prov))
        return ds.cached(key, build)

    return router
