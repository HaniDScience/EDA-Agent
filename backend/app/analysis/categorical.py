"""Categorical analysis: frequencies, concentration, balance and rare levels."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.analysis.context import AnalysisContext
from app.core.errors import InvalidRequest
from app.core.sanitize import display_value

CATEGORICAL_ROLES = {"categorical", "boolean", "binary", "high_cardinality"}


def _label(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(display_value(v, 80))


def profile(s: pd.Series, n_total: int, top_n: int = 20, sort: str = "frequency", rare_threshold: float = 0.01) -> dict[str, Any]:
    nn = s.dropna()
    n = len(nn)
    out: dict[str, Any] = {"count": n, "missing": int(n_total - n), "n_unique": int(nn.nunique()) if n else 0}
    if n == 0:
        out.update({"top": [], "other_count": 0})
        return out
    vc = nn.value_counts()
    p = vc.to_numpy() / n
    k = len(vc)
    entropy = float(-(p * np.log(p)).sum())
    out["entropy_norm"] = float(entropy / np.log(k)) if k > 1 else 0.0
    out["gini_simpson"] = float(1 - (p ** 2).sum())
    out["effective_categories"] = float(np.exp(entropy))
    out["top_share"] = float(p[0])
    out["top3_share"] = float(p[: min(3, k)].sum())
    out["top_value"] = _label(vc.index[0])
    out["imbalance_ratio"] = float(vc.iloc[0] / vc.iloc[-1]) if k > 1 else None
    rare = vc[vc / n < rare_threshold]
    out["rare_categories"] = int(len(rare))
    out["rare_share"] = float(rare.sum() / n)
    out["singletons"] = int((vc == 1).sum())
    cum = np.cumsum(p)
    out["categories_for_80pct"] = int(np.searchsorted(cum, 0.8) + 1)
    out["categories_for_80pct_share"] = out["categories_for_80pct"] / k
    ordered = vc if sort == "frequency" else vc.sort_index(key=lambda idx: idx.map(str)) if sort == "alpha" else vc.sort_values()
    if sort == "frequency_asc":
        ordered = vc.sort_values(ascending=True)
    top = ordered.head(top_n)
    cum_by_freq = dict(zip(vc.index, cum))
    out["top"] = [{"value": _label(v), "raw": display_value(v, 80), "count": int(c), "pct": 100 * float(c) / n,
                   "cum_pct": 100 * float(cum_by_freq[v])} for v, c in top.items()]
    out["other_count"] = int(n - top.sum())
    out["other_pct"] = 100 * float(n - top.sum()) / n
    out["shown"] = int(len(top))
    return out


def run(ctx: AnalysisContext) -> dict[str, Any]:
    cols = [c for c in ctx.schema.columns if ctx.schema[c].role in CATEGORICAL_ROLES]
    res = {c: profile(ctx.df[c], ctx.n_rows, top_n=10) for c in cols}
    return {"columns": res, "order": cols}


def detail(ctx: AnalysisContext, column: str, top_n: int = 20, sort: str = "frequency") -> dict[str, Any]:
    cs = ctx.schema.columns.get(column)
    if cs is None:
        raise InvalidRequest(f"Unknown column '{column}'")
    if cs.role in {"id", "text", "datetime", "empty"} or cs.is_numeric and cs.n_unique > 60:
        raise InvalidRequest(f"'{column}' is not a categorical variable ({cs.role})", hint="Choose a categorical, boolean or binary column.")
    top_n = int(max(3, min(top_n, 200)))
    prof = profile(ctx.df[column], ctx.n_rows, top_n=top_n, sort=sort)
    prof["column"] = column
    prof["role"] = cs.role
    return prof
