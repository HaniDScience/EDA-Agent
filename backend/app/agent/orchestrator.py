"""Orchestrator: runs the plan, aggregates tool results into a dashboard bundle."""
from __future__ import annotations

import time
import traceback
from typing import Any, Callable

from app.agent import insights as insight_engine
from app.agent.overview import build_overview, variables_table
from app.agent.planner import Plan, make_plan
from app.agent.tools import TOOL_INDEX
from app.analysis import relationships, timeseries
from app.analysis.context import AnalysisContext
from app.analysis.methodology import METHODS
from app.core.dataset import JobState
from app.core.sanitize import to_py

STAGE_ORDER = ["quality", "stats", "relationships", "outliers"]


def _run_tool(ctx: AnalysisContext, plan: Plan, name: str, results: dict[str, Any]) -> None:
    step = next(s for s in plan.steps if s.tool == name)
    if not step.run:
        return
    t0 = time.time()
    try:
        results[name] = TOOL_INDEX[name].run(ctx)
        step.status = "done"
    except Exception as exc:  # isolate failures: one broken tool must not kill the dashboard
        step.status = "failed"
        step.error = f"{type(exc).__name__}: {str(exc)[:200]}"
        traceback.print_exc()
    step.seconds = round(time.time() - t0, 2)


def run_pipeline(ctx: AnalysisContext, job: JobState | None = None, emit: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Execute profile -> plan -> tools -> insights and return the JSON-safe dashboard bundle."""
    def start(k: str) -> None:
        if job:
            job.start_step(k)

    def finish(k: str, note: str | None = None) -> None:
        if job:
            job.finish_step(k, note)

    results: dict[str, Any] = {}
    start("profile")
    plan = make_plan(ctx)
    finish("profile", f"{len(ctx.schema.columns)} columns typed")

    for stage in STAGE_ORDER:
        start(stage)
        for t in [s.tool for s in plan.steps if s.stage == stage]:
            _run_tool(ctx, plan, t, results)
        finish(stage)

    start("insights")
    rel_details: dict[str, Any] = {}
    rec = results.get("relationships", {})
    for it in rec.get("items", [])[:10]:
        try:
            d = relationships.relationship(ctx, it["x"], it["y"], max_points=800, per_group_values=50)
            if d.get("kind") in {"cat_num", "cat_cat"}:
                rel_details[f"{it['x']}|{it['y']}"] = d
        except Exception:
            continue
    ts_default = None
    ov_ts = results.get("timeseries")
    if ov_ts and ov_ts.get("active"):
        try:
            ts_default = timeseries.series(ctx)
        except Exception:
            ts_default = None
    results["timeseries_default"] = ts_default
    quality_res = results["quality"]
    overview = build_overview(ctx, quality_res)
    insights = insight_engine.run(ctx, results, rel_details)
    finish("insights", f"{len(insights)} insights")

    start("dashboard")
    bundle = {
        "dataset": {"name": ctx.name, "filtered": ctx.filtered, "filters": ctx.filters_desc, "rows": ctx.n_rows, "total_rows": ctx.n_total_rows},
        "overview": overview,
        "plan": plan.to_dict(),
        "schema": ctx.schema.to_dict(),
        "variables": variables_table(ctx, results.get("numeric", {}), results.get("categorical", {})),
        "quality": quality_res,
        "numeric": results.get("numeric"),
        "categorical": results.get("categorical"),
        "correlation": results.get("correlation"),
        "recommendations": rec or None,
        "relationship_details": {k: {kk: vv for kk, vv in v.items() if kk not in {"points", "lowess"}} for k, v in rel_details.items()},
        "outliers": results.get("outliers"),
        "anomalies": results.get("anomalies"),
        "timeseries": results.get("timeseries"),
        "timeseries_default": ts_default,
        "insights": insights,
        "sampling": ctx.sampling_info(),
    }
    finish("dashboard")
    return to_py(bundle)
