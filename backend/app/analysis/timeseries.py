"""Datetime / time-series analysis: aggregation, rolling stats, trend, seasonality, gaps and spikes."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from app.analysis.context import AnalysisContext
from app.core.errors import InvalidRequest
from app.core.sanitize import safe_float

FREQS = {"hourly": "h", "daily": "D", "weekly": "W", "monthly": "MS", "quarterly": "QS", "yearly": "YS"}
PERIOD_SECONDS = {"hourly": 3600, "daily": 86400, "weekly": 604800, "monthly": 2629800, "quarterly": 7889400, "yearly": 31557600}
SEASONAL_LAG = {"hourly": 24, "daily": 7, "weekly": 52, "monthly": 12, "quarterly": 4, "yearly": None}
MAX_PERIODS = 5000
AGGS = {"count", "sum", "mean", "median", "min", "max"}


def suggest_freq(lo: pd.Timestamp, hi: pd.Timestamp, has_time: bool) -> str:
    span = max((hi - lo).total_seconds(), 1.0)
    names = list(FREQS)
    for name in names[0 if has_time else 1:]:
        if span / PERIOD_SECONDS[name] <= 400:
            return name
    return "yearly"


def _col_overview(ctx: AnalysisContext, c: str) -> dict[str, Any]:
    s = ctx.df[c]
    nn = s.dropna()
    if nn.empty:
        return {"column": c, "n_valid": 0, "n_null": int(len(s))}
    lo, hi = nn.min(), nn.max()
    has_time = bool((nn.dt.hour != 0).any() or (nn.dt.minute != 0).any())
    diffs = nn.sort_values().diff().dropna()
    med = diffs[diffs > pd.Timedelta(0)].median() if (diffs > pd.Timedelta(0)).any() else pd.NaT
    return {"column": c, "n_valid": int(len(nn)), "n_null": int(len(s) - len(nn)), "min": str(lo), "max": str(hi),
            "span_days": float((hi - lo).total_seconds() / 86400), "has_time_of_day": has_time, "n_unique": int(nn.nunique()),
            "duplicate_timestamps": int(nn.duplicated().sum()), "median_gap": None if pd.isna(med) else str(med),
            "is_sorted": bool(nn.is_monotonic_increasing), "suggested_freq": suggest_freq(lo, hi, has_time)}


def overview(ctx: AnalysisContext) -> dict[str, Any]:
    cols = ctx.schema.datetimes()
    infos = [_col_overview(ctx, c) for c in cols]
    infos = [i for i in infos if i.get("n_valid", 0) > 1]
    infos.sort(key=lambda i: (-i["n_valid"], -i.get("n_unique", 0)))
    metrics = [c for c in ctx.schema.numeric()]
    return {"active": bool(infos), "columns": infos, "primary": infos[0]["column"] if infos else None, "metrics": metrics,
            "freqs": list(FREQS), "aggs": sorted(AGGS)}


def _gaps(idx: pd.DatetimeIndex, empty: np.ndarray, freq_name: str) -> list[dict[str, Any]]:
    gaps, i, n = [], 0, len(empty)
    while i < n:
        if empty[i]:
            j = i
            while j + 1 < n and empty[j + 1]:
                j += 1
            gaps.append({"start": str(idx[i]), "end": str(idx[j]), "periods": int(j - i + 1)})
            i = j + 1
        else:
            i += 1
    return sorted(gaps, key=lambda g: -g["periods"])[:10]


def series(ctx: AnalysisContext, date_col: str | None = None, freq: str | None = None, metric: str | None = None,
           agg: str = "count", window: int | None = None) -> dict[str, Any]:
    ov = overview(ctx)
    if not ov["active"]:
        raise InvalidRequest("No datetime column was detected", hint="Time-series analysis needs a column that parses as dates.")
    date_col = date_col or ov["primary"]
    info = next((i for i in ov["columns"] if i["column"] == date_col), None)
    if info is None:
        raise InvalidRequest(f"'{date_col}' is not a usable datetime column")
    if agg not in AGGS:
        raise InvalidRequest("Unknown aggregation", hint=f"Use one of {sorted(AGGS)}.")
    if metric is None or metric == "":
        metric, agg = None, "count"
    elif metric not in ctx.schema.numeric():
        raise InvalidRequest(f"'{metric}' is not a numeric metric")
    freq = freq or info["suggested_freq"]
    if freq not in FREQS:
        raise InvalidRequest("Unknown frequency", hint=f"Use one of {list(FREQS)}.")
    d = ctx.df[[date_col]].copy()
    if metric:
        d[metric] = ctx.num(metric)
    d = d.dropna(subset=[date_col]).set_index(date_col).sort_index()
    lo, hi = d.index.min(), d.index.max()
    coarsened = False
    order = list(FREQS)
    while (hi - lo).total_seconds() / PERIOD_SECONDS[freq] > MAX_PERIODS and order.index(freq) < len(order) - 1:
        freq = order[order.index(freq) + 1]
        coarsened = True
    rule = FREQS[freq]
    obs = d.resample(rule).size()
    if agg == "count" and metric is None:
        y = obs.astype(float)
    else:
        grp = d[metric].resample(rule)
        y = getattr(grp, agg)().astype(float)
    y = y.where(obs > 0, 0.0 if agg in {"count", "sum"} and metric is None else np.nan)
    if metric and agg == "sum":
        y = y.where(obs > 0, 0.0)
    idx = y.index
    n = len(y)
    empty = (obs.to_numpy() == 0)
    w = int(window) if window else int(max(3, min(52, round(n / 20))))
    w = max(2, min(w, max(2, n)))
    yv = y.to_numpy(dtype=float)
    ys = pd.Series(yv, index=idx)
    r_mean = ys.rolling(w, min_periods=max(1, w // 2)).mean()
    r_std = ys.rolling(w, min_periods=max(2, w // 2)).std()
    res: dict[str, Any] = {
        "date_column": date_col, "metric": metric, "agg": agg, "freq": freq, "freq_requested_coarsened": coarsened, "n_periods": n, "window": w,
        "x": [str(t) for t in idx], "y": [safe_float(v) for v in yv], "n_obs": obs.tolist(),
        "rolling_mean": [safe_float(v) for v in r_mean], "rolling_std": [safe_float(v) for v in r_std],
        "gaps": _gaps(idx, empty, freq), "n_empty_periods": int(empty.sum()), "empty_pct": 100 * float(empty.mean()) if n else 0.0,
        "range": {"start": str(lo), "end": str(hi)},
    }
    ok = ~np.isnan(yv)
    # trend
    if ok.sum() >= 8:
        t = np.arange(n)[ok]
        lr = stats.linregress(t, yv[ok])
        tau, tp = stats.kendalltau(t, yv[ok])
        mean_y = float(np.nanmean(yv))
        change = float(lr.slope * (n - 1)) / abs(mean_y) * 100 if abs(mean_y) > 1e-12 else None
        res["trend"] = {"slope_per_period": float(lr.slope), "r2": float(lr.rvalue ** 2), "kendall_tau": safe_float(tau), "p_value": safe_float(tp),
                        "relative_change_pct": safe_float(change),
                        "direction": "upward" if lr.slope > 0 else "downward", "significant": bool(tp is not None and tp < 0.05 and lr.rvalue ** 2 >= 0.05)}
    else:
        res["trend"] = None
    # seasonality via ACF + calendar profiles
    lag = SEASONAL_LAG[freq]
    seas: dict[str, Any] = {"lag": lag, "acf_at_lag": None, "threshold": None, "indicated": False, "profiles": {}}
    if lag and n >= 2 * lag + 2 and ok.sum() >= 2 * lag:
        try:
            from statsmodels.tsa.stattools import acf
            filled = ys.interpolate(limit_direction="both").to_numpy()
            a = acf(filled, nlags=lag, fft=True)
            seas["acf_at_lag"] = float(a[lag])
            seas["threshold"] = float(1.96 / np.sqrt(n))
            seas["indicated"] = bool(a[lag] > seas["threshold"] and a[lag] > 0.2)
        except Exception:
            pass
    if freq in {"hourly", "daily"} and n >= 14:
        prof = ys.groupby(idx.dayofweek).mean()
        base = float(np.nanmean(yv)) or 1.0
        names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        seas["profiles"]["day_of_week"] = [{"label": names[int(k)], "mean": safe_float(v), "index": safe_float(v / base)} for k, v in prof.items()]
    if freq == "hourly" and n >= 48:
        prof = ys.groupby(idx.hour).mean()
        base = float(np.nanmean(yv)) or 1.0
        seas["profiles"]["hour_of_day"] = [{"label": f"{int(k):02d}:00", "mean": safe_float(v), "index": safe_float(v / base)} for k, v in prof.items()]
    if freq in {"daily", "weekly", "monthly"} and (hi - lo).days >= 700:
        prof = ys.groupby(idx.month).mean()
        base = float(np.nanmean(yv)) or 1.0
        mn = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        seas["profiles"]["month_of_year"] = [{"label": mn[int(k) - 1], "mean": safe_float(v), "index": safe_float(v / base)} for k, v in prof.items()]
    res["seasonality"] = seas
    # spikes / drops vs rolling median (robust z)
    spikes = []
    if ok.sum() >= 12:
        rw = max(5, min(w, n // 2) | 1)
        rmed = ys.rolling(rw, center=True, min_periods=max(3, rw // 2)).median()
        resid = (ys - rmed).to_numpy()
        mad = np.nanmedian(np.abs(resid[~np.isnan(resid)] - np.nanmedian(resid)))
        if mad and mad > 0:
            score = 0.6745 * (resid - np.nanmedian(resid)) / mad
            for i in np.flatnonzero(np.abs(np.nan_to_num(score)) > 3.5):
                spikes.append({"x": str(idx[i]), "y": safe_float(yv[i]), "score": safe_float(score[i], 2), "kind": "spike" if score[i] > 0 else "drop"})
            spikes.sort(key=lambda s: -abs(s["score"]))
    res["spikes"] = spikes[:15]
    res["n_spikes"] = len(spikes)
    res["summary_stats"] = {"mean": safe_float(np.nanmean(yv)) if ok.any() else None, "min": safe_float(np.nanmin(yv)) if ok.any() else None,
                            "max": safe_float(np.nanmax(yv)) if ok.any() else None,
                            "peak_period": str(idx[int(np.nanargmax(yv))]) if ok.any() else None}
    return res
