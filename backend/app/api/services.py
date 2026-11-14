"""Service layer: builds (cached) analysis contexts and bundles for a dataset + filter scope."""
from __future__ import annotations

import threading
import time
import traceback
from collections import OrderedDict
from typing import Any, Callable

from app.agent.orchestrator import run_pipeline
from app.analysis.context import AnalysisContext
from app.core.config import Settings
from app.core.dataset import Dataset
from app.core.errors import InvalidRequest
from app.core.filters import FilterSpec, apply_filters, describe, filters_key

_CTX_LOCK = threading.Lock()


def scope_key(filters: list[FilterSpec], sample_size: int | None, settings: Settings) -> str:
    return f"{filters_key(filters)}:{sample_size or settings.sample_size}"


def get_ctx(ds: Dataset, filters: list[FilterSpec], sample_size: int | None, settings: Settings) -> AnalysisContext:
    key = scope_key(filters, sample_size, settings)
    with _CTX_LOCK:
        lru: OrderedDict[str, AnalysisContext] = ds.cache.setdefault("_ctx_lru", OrderedDict())
        if key in lru:
            lru.move_to_end(key)
            return lru[key]
    df = apply_filters(ds.df, filters)
    if len(df) == 0:
        raise InvalidRequest("No rows match the current filters", "The selected filters exclude every row.", "Relax or clear a filter.")
    ctx = AnalysisContext(
        name=ds.name, df=df, raw=ds.raw.loc[df.index] if filters else ds.raw, schema=ds.schema, coercions=ds.coercions, load_report=ds.load_report,
        n_total_rows=len(ds.df), filters_desc=[describe(f) for f in filters], sample_size=sample_size or settings.sample_size)
    with _CTX_LOCK:
        lru = ds.cache.setdefault("_ctx_lru", OrderedDict())
        lru[key] = ctx
        while len(lru) > 4:
            lru.popitem(last=False)
    return ctx


def get_bundle(ds: Dataset, filters: list[FilterSpec], sample_size: int | None, settings: Settings) -> dict[str, Any]:
    key = "bundle:" + scope_key(filters, sample_size, settings)
    return ds.cached(key, lambda: run_pipeline(get_ctx(ds, filters, sample_size, settings)))


def default_bundle_key(settings: Settings) -> str:
    """Cache key of the unfiltered, default-sample bundle (the one the initial analysis computes)."""
    return "bundle:" + scope_key([], None, settings)


def start_initial_analysis(ds: Dataset, settings: Settings, before: Callable[[Dataset], None] | None = None,
                           on_done: Callable[[Dataset, dict[str, Any]], None] | None = None,
                           on_error: Callable[[Dataset, dict[str, Any]], None] | None = None) -> None:
    """Run the full pipeline in a background thread, reporting progress through ds.job.

    The optional hooks let a caller react without this module knowing about persistence:
    `before` runs first, `on_done` receives the finished bundle, `on_error` the readable error.
    A failing hook is logged and never breaks the analysis.
    """
    def hook(fn: Callable[..., None] | None, *args: Any) -> None:
        if fn is None:
            return
        try:
            fn(*args)
        except Exception:
            traceback.print_exc()

    def work() -> None:
        job = ds.job
        job.status = "running"
        job.start_step("upload")
        hook(before, ds)
        job.finish_step("upload")
        try:
            ctx = get_ctx(ds, [], None, settings)
            bundle = run_pipeline(ctx, job)
            with ds.lock:
                ds.cache[default_bundle_key(settings)] = bundle
            hook(on_done, ds, bundle)  # persist first, so "done" always means "saved"
            job.status = "done"
        except Exception as exc:  # surfaced to the UI as a readable error
            traceback.print_exc()
            job.status = "error"
            job.error = {"title": "The analysis failed", "detail": f"{type(exc).__name__}: {str(exc)[:300]}",
                         "hint": "Try a smaller file or check the data for unusual structure."}
            hook(on_error, ds, job.error)
        finally:
            job.finished = time.time()

    threading.Thread(target=work, daemon=True, name=f"eda-{ds.id}").start()
