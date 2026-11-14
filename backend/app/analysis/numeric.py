"""Numerical analysis: descriptive statistics and distribution data for charts."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats
from scipy.signal import find_peaks

from app.analysis.context import AnalysisContext
from app.core.errors import InvalidRequest
from app.core.sanitize import safe_float

PERCENTILES = [0.01, 0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99]


def _clean(x: pd.Series) -> np.ndarray:
    v = pd.to_numeric(x, errors="coerce").to_numpy(dtype=float)
    return v[np.isfinite(v)]


def shape_label(skew: float | None, kurt: float | None, n_modes: int) -> str:
    parts = []
    if n_modes >= 2:
        parts.append(f"{n_modes}-modal")
    if skew is None:
        return "n/a"
    a = abs(skew)
    if a < 0.5:
        parts.append("approximately symmetric")
    else:
        strength = "strongly" if a >= 1 else "moderately"
        parts.append(f"{strength} {'right' if skew > 0 else 'left'}-skewed")
    if kurt is not None and kurt > 7:
        parts.append("heavy-tailed")
    return ", ".join(parts)


def _modes(v: np.ndarray, seed: int = 42) -> int:
    if len(v) < 50 or np.std(v) == 0 or len(np.unique(v)) < 8:
        return 1
    rng = np.random.default_rng(seed)
    sv = v if len(v) <= 5000 else rng.choice(v, 5000, replace=False)
    try:
        kde = stats.gaussian_kde(sv)
        grid = np.linspace(np.percentile(sv, 0.5), np.percentile(sv, 99.5), 256)
        y = kde(grid)
        peaks, _ = find_peaks(y, prominence=0.08 * y.max())
        return max(1, len(peaks))
    except Exception:
        return 1


def numeric_stats(x: pd.Series, n_total: int, seed: int = 42, deep: bool = True) -> dict[str, Any]:
    v = _clean(x)
    n = len(v)
    out: dict[str, Any] = {"count": n, "missing": int(n_total - int(pd.Series(x).notna().sum())), "n_infinite": int(np.isinf(pd.to_numeric(x, errors="coerce").to_numpy(dtype=float)).sum())}
    if n == 0:
        return out
    q = np.quantile(v, PERCENTILES)
    mean, std = float(v.mean()), float(v.std(ddof=1)) if n > 1 else 0.0
    q1, med, q3 = float(q[3]), float(q[4]), float(q[5])
    skew = safe_float(stats.skew(v, bias=False)) if n > 2 and std > 0 else None
    kurt = safe_float(stats.kurtosis(v, bias=False)) if n > 3 and std > 0 else None
    out.update({
        "mean": mean, "median": med, "std": std, "var": std ** 2, "min": float(v.min()), "max": float(v.max()),
        "range": float(v.max() - v.min()), "q1": q1, "q3": q3, "iqr": q3 - q1,
        "p01": float(q[0]), "p05": float(q[1]), "p10": float(q[2]), "p90": float(q[6]), "p95": float(q[7]), "p99": float(q[8]),
        "skew": skew, "kurtosis": kurt, "sem": std / np.sqrt(n) if n > 1 else None,
        "zeros": int((v == 0).sum()), "zeros_pct": 100.0 * float((v == 0).mean()),
        "negatives_pct": 100.0 * float((v < 0).mean()), "n_unique": int(len(np.unique(v))),
        "mode": safe_float(pd.Series(v).mode().iloc[0]),
    })
    out["ci95"] = [mean - 1.96 * out["sem"], mean + 1.96 * out["sem"]] if out["sem"] else None
    # coefficient of variation only when it is meaningful (ratio scale, mean away from 0)
    out["cv"] = std / mean if (v.min() >= 0 and mean > 1e-12) else None
    if deep:
        n_modes = _modes(v, seed)
        out["n_modes"] = n_modes
        out["shape"] = shape_label(skew, kurt, n_modes)
        if n >= 8 and std > 0:
            rng = np.random.default_rng(seed)
            sv = v if n <= 5000 else rng.choice(v, 5000, replace=False)
            try:
                w, p = stats.shapiro(sv)
                out["shapiro_w"], out["shapiro_p"] = float(w), float(p)
                out["normality_n"] = int(len(sv))
            except Exception:
                pass
        counts, edges = np.histogram(v, bins=20)
        out["mini_hist"] = {"counts": counts.tolist(), "edges": edges.tolist()}
    return out


def run(ctx: AnalysisContext) -> dict[str, Any]:
    cols = ctx.schema.numeric()
    res: dict[str, Any] = {}
    for c in cols:
        s = ctx.df[c]
        if len(s) > 200_000:
            ctx.sampled_tools.add("numeric: normality & modality")
        res[c] = numeric_stats(s, ctx.n_rows, ctx.seed)
    return {"columns": res, "order": cols}


def distribution(ctx: AnalysisContext, column: str, bins: int | str = "auto", scale: str = "linear",
                 max_values: int = 3000) -> dict[str, Any]:
    cs = ctx.schema.columns.get(column)
    if cs is None:
        raise InvalidRequest(f"Unknown column '{column}'")
    if cs.role not in {"numeric_continuous", "numeric_discrete", "binary", "boolean"}:
        raise InvalidRequest(f"'{column}' is not numeric", hint="Pick a numeric column, or use Categorical Analysis for categories.")
    x = ctx.num(column)
    v_all = _clean(x)
    if len(v_all) == 0:
        raise InvalidRequest(f"'{column}' has no numeric values after filtering")
    excluded = 0
    v = v_all
    if scale == "log":
        excluded = int((v_all <= 0).sum())
        v = v_all[v_all > 0]
        if len(v) == 0:
            raise InvalidRequest("Log scale needs positive values", hint="Switch to the linear scale.")
    rng = np.random.default_rng(ctx.seed)
    # histogram
    if isinstance(bins, str):
        nb = int(min(120, max(10, len(np.histogram_bin_edges(v if len(v) < 200000 else rng.choice(v, 200000, replace=False), bins="fd")) - 1))) if len(np.unique(v)) > 1 else 1
    else:
        nb = int(max(2, min(300, bins)))
    if cs.role == "numeric_discrete" or len(np.unique(v)) <= 20 and cs.is_integer:
        uniq = np.unique(v)
        if len(uniq) <= 40:
            edges = np.concatenate([uniq - 0.5, [uniq[-1] + 0.5]])
            nb = len(uniq)
        else:
            edges = np.histogram_bin_edges(v, bins=nb)
    elif scale == "log":
        edges = np.logspace(np.log10(v.min()), np.log10(v.max()), nb + 1)
    else:
        edges = np.histogram_bin_edges(v, bins=nb)
    counts, edges = np.histogram(v, bins=edges)
    centers = (edges[:-1] + edges[1:]) / 2
    # kde
    kde = None
    sv = v if len(v) <= 20000 else rng.choice(v, 20000, replace=False)
    if len(np.unique(sv)) > 5 and np.std(sv) > 0:
        try:
            if scale == "log":
                lv = np.log10(sv)
                g = np.linspace(lv.min(), lv.max(), 256)
                y = stats.gaussian_kde(lv)(g)
                kde = {"x": (10 ** g).tolist(), "y": y.tolist(), "space": "log10"}
            else:
                g = np.linspace(sv.min(), sv.max(), 256)
                kde = {"x": g.tolist(), "y": stats.gaussian_kde(sv)(g).tolist(), "space": "linear"}
        except Exception:
            kde = None
    # ecdf (quantile-downsampled)
    srt = np.sort(v)
    if len(srt) > 500:
        idx = np.unique(np.linspace(0, len(srt) - 1, 500).astype(int))
        ex, ey = srt[idx], (idx + 1) / len(srt)
    else:
        ex, ey = srt, np.arange(1, len(srt) + 1) / len(srt)
    q1, med, q3 = np.quantile(v, [0.25, 0.5, 0.75])
    iqr = q3 - q1
    lo_f, hi_f = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    inside = v[(v >= lo_f) & (v <= hi_f)]
    box = {"q1": float(q1), "median": float(med), "q3": float(q3), "lower_fence": float(lo_f), "upper_fence": float(hi_f),
           "whisker_low": float(inside.min()) if len(inside) else float(q1), "whisker_high": float(inside.max()) if len(inside) else float(q3),
           "n_outliers": int(len(v) - len(inside)), "mean": float(v.mean())}
    pct = {f"{int(p * 100)}": float(np.quantile(v, p)) for p in PERCENTILES}
    vals = v if len(v) <= max_values else rng.choice(v, max_values, replace=False)
    st = numeric_stats(pd.Series(v_all), len(x), ctx.seed)
    return {
        "column": column, "n": int(len(v)), "scale": scale, "excluded_nonpositive": excluded, "is_discrete": cs.role == "numeric_discrete",
        "hist": {"edges": edges.tolist(), "counts": counts.tolist(), "centers": centers.tolist()},
        "kde": kde, "ecdf": {"x": ex.tolist(), "y": ey.tolist()}, "box": box, "percentiles": pct,
        "values": vals.tolist(), "sampled_values": len(v) > max_values, "stats": st,
    }
