"""Univariate outlier detection (IQR, z-score, modified z-score) with plausibility-based classification.

Outliers here are *statistical* observations that are extreme within a single column. Multivariate
anomalies (unusual combinations of values) are handled separately in `anomalies.py`.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.analysis.context import AnalysisContext
from app.analysis.quality import NONNEG_TOKENS, _tok
from app.core.errors import InvalidRequest
from app.core.sanitize import display_value, safe_float

SENTINEL_VALUES = {-1, -9, -99, -999, -9999, 999, 9999, 99999, 999999, 9999999}
CLASS_LABELS = {
    "potentially_erroneous": "Potentially erroneous",
    "legitimate_extreme": "Legitimate extreme (long tail)",
    "statistical_outlier": "Statistical outlier",
}


def eligible_columns(ctx: AnalysisContext) -> list[str]:
    out = []
    for c in ctx.schema.numeric():
        cs = ctx.schema[c]
        if cs.n_unique > 10 and cs.n - cs.n_missing >= 8:
            out.append(c)
    return out


def _flags(v: np.ndarray) -> dict[str, Any]:
    q1, q3 = np.quantile(v, [0.25, 0.75])
    iqr = q3 - q1
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    elo, ehi = q1 - 3 * iqr, q3 + 3 * iqr
    mean, std = v.mean(), v.std(ddof=1) if len(v) > 1 else 0.0
    z = (v - mean) / std if std > 0 else np.zeros_like(v)
    med = np.median(v)
    mad = np.median(np.abs(v - med))
    if mad > 0:
        mz = 0.6745 * (v - med) / mad
    else:  # fall back to mean absolute deviation (Iglewicz & Hoaglin)
        meanad = np.mean(np.abs(v - med))
        mz = (v - med) / (1.253314 * meanad) if meanad > 0 else np.zeros_like(v)
    return {"q1": q1, "q3": q3, "iqr": iqr, "lo": lo, "hi": hi, "elo": elo, "ehi": ehi, "z": z, "mz": mz, "med": med, "mad": mad,
            "iqr_flag": (v < lo) | (v > hi) if iqr > 0 else np.zeros(len(v), bool),
            "extreme_flag": (v < elo) | (v > ehi) if iqr > 0 else np.zeros(len(v), bool),
            "z_flag": np.abs(z) > 3, "mz_flag": np.abs(mz) > 3.5}


def _classify(name: str, v: np.ndarray, f: dict[str, Any], skew: float | None) -> np.ndarray:
    """Heuristic class per element: 0 = statistical, 1 = potentially erroneous, 2 = legitimate extreme."""
    cls = np.zeros(len(v), dtype=int)
    toks = _tok(name)
    if toks & NONNEG_TOKENS:
        cls[v < 0] = 1
    if "age" in toks:
        cls[v > 120] = 1
    if toks & {"percent", "pct", "percentage"}:
        cls[(v > 100) | (v < 0)] = 1
    sent = np.isin(v, list(SENTINEL_VALUES))
    cls[sent & f["iqr_flag"]] = 1
    if v.min() > 0 and skew is not None and skew > 1:
        lv = np.log10(v)
        lf = _flags(lv)
        legit = f["iqr_flag"] & ~lf["iqr_flag"] & (cls == 0)
        cls[legit] = 2
    return cls


def column_outliers(ctx: AnalysisContext, name: str) -> dict[str, Any]:
    x = ctx.num(name)
    valid = x.replace([np.inf, -np.inf], np.nan).dropna()
    v = valid.to_numpy(dtype=float)
    n = len(v)
    f = _flags(v)
    skew = None
    if n > 2 and v.std() > 0:
        from scipy import stats as _st
        skew = float(_st.skew(v, bias=False))
    cls = _classify(name, v, f, skew)
    iq = f["iqr_flag"]
    methods_hit = f["iqr_flag"].astype(int) + f["z_flag"].astype(int) + f["mz_flag"].astype(int)
    out = {
        "column": name, "n": n,
        "fences": {"lower": float(f["lo"]), "upper": float(f["hi"]), "extreme_lower": float(f["elo"]), "extreme_upper": float(f["ehi"]),
                   "q1": float(f["q1"]), "q3": float(f["q3"]), "iqr": float(f["iqr"]), "median": float(f["med"]), "mad": float(f["mad"])},
        "iqr": {"count": int(iq.sum()), "pct": 100 * float(iq.mean()) if n else 0.0, "low": int((v < f["lo"]).sum()) if f["iqr"] > 0 else 0,
                "high": int((v > f["hi"]).sum()) if f["iqr"] > 0 else 0, "extreme": int(f["extreme_flag"].sum())},
        "zscore": {"count": int(f["z_flag"].sum()), "pct": 100 * float(f["z_flag"].mean()) if n else 0.0},
        "modified_z": {"count": int(f["mz_flag"].sum()), "pct": 100 * float(f["mz_flag"].mean()) if n else 0.0},
        "consensus": int((methods_hit >= 2).sum()),
        "classes": {"potentially_erroneous": int(((cls == 1) & iq).sum()), "legitimate_extreme": int(((cls == 2) & iq).sum()),
                    "statistical_outlier": int(((cls == 0) & iq).sum())},
        "skew": skew,
    }
    # most extreme values
    if iq.any():
        dist = np.where(v < f["lo"], f["lo"] - v, np.where(v > f["hi"], v - f["hi"], 0))
        order = np.argsort(-dist)[:5]
        out["top_values"] = [{"index": int(valid.index[i]), "value": float(v[i]), "class": ["statistical_outlier", "potentially_erroneous", "legitimate_extreme"][cls[i]]} for i in order]
    else:
        out["top_values"] = []
    out["_valid_index"] = valid.index
    out["_iqr_mask"] = iq
    return out


def run(ctx: AnalysisContext) -> dict[str, Any]:
    cols = eligible_columns(ctx)
    res: dict[str, Any] = {}
    flagged_rows: dict[int, int] = {}
    for c in cols:
        r = column_outliers(ctx, c)
        idx = r.pop("_valid_index")
        mask = r.pop("_iqr_mask")
        for i in idx[mask]:
            flagged_rows[int(i)] = flagged_rows.get(int(i), 0) + 1
        res[c] = r
    n = ctx.n_rows
    multi = sorted(((i, k) for i, k in flagged_rows.items() if k >= 2), key=lambda t: -t[1])
    skipped = [{"column": c, "reason": ("identifier" if ctx.schema[c].role == "id" else "binary / few distinct values" if ctx.schema[c].role in {"binary", "boolean", "numeric_discrete"} else ctx.schema[c].role)}
               for c in ctx.schema.columns if c not in cols and ctx.schema[c].role in {"id", "binary", "boolean", "numeric_discrete", "constant"} and (ctx.schema[c].is_numeric or ctx.schema[c].role in {"id", "binary", "constant"})]
    return {
        "columns": res, "order": sorted(cols, key=lambda c: -res[c]["iqr"]["pct"]),
        "affected_rows": len(flagged_rows), "affected_rows_pct": 100 * len(flagged_rows) / n if n else 0.0,
        "rows_flagged_in_multiple_columns": len(multi),
        "top_multi_rows": [{"index": i, "columns_flagged": k} for i, k in multi[:20]],
        "total_outlier_values": int(sum(r["iqr"]["count"] for r in res.values())),
        "skipped": skipped[:30],
    }


def rows(ctx: AnalysisContext, column: str, method: str = "iqr", limit: int = 100, offset: int = 0,
         side: str = "both", context_columns: int = 8) -> dict[str, Any]:
    if column not in ctx.schema.columns or column not in eligible_columns(ctx):
        raise InvalidRequest(f"Outlier detection is not available for '{column}'", hint="Choose a continuous numeric column.")
    if method not in {"iqr", "zscore", "modified_z", "extreme"}:
        raise InvalidRequest("Unknown method", hint="Use iqr, zscore, modified_z or extreme.")
    x = ctx.num(column).replace([np.inf, -np.inf], np.nan).dropna()
    v = x.to_numpy(dtype=float)
    f = _flags(v)
    skew = None
    if len(v) > 2 and v.std() > 0:
        from scipy import stats as _st
        skew = float(_st.skew(v, bias=False))
    cls = _classify(column, v, f, skew)
    mask = {"iqr": f["iqr_flag"], "zscore": f["z_flag"], "modified_z": f["mz_flag"], "extreme": f["extreme_flag"]}[method]
    if side == "low":
        mask = mask & (v < f["med"])
    elif side == "high":
        mask = mask & (v > f["med"])
    pos = np.flatnonzero(mask)
    dist = np.where(v < f["lo"], f["lo"] - v, np.where(v > f["hi"], v - f["hi"], 0))
    pos = pos[np.argsort(-np.maximum(dist[pos], np.abs(f["z"][pos])))]
    total = len(pos)
    page = pos[offset: offset + limit]
    others = [c for c in ctx.df.columns if c != column][:context_columns]
    recs = []
    for i in page:
        label = x.index[i]
        row = ctx.df.loc[label, others] if others else pd.Series(dtype=object)
        recs.append({"index": int(label), "value": float(v[i]), "z": safe_float(f["z"][i]), "modified_z": safe_float(f["mz"][i]),
                     "side": "high" if v[i] > f["med"] else "low",
                     "class": ["statistical_outlier", "potentially_erroneous", "legitimate_extreme"][cls[i]],
                     "context": {c: display_value(row[c]) for c in others}})
    return {"column": column, "method": method, "total": total, "offset": offset, "limit": limit, "rows": recs, "context_columns": others,
            "fences": {"lower": float(f["lo"]), "upper": float(f["hi"])}}
