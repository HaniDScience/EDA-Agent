"""Correlation analysis (Pearson / Spearman) with multicollinearity diagnostics."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from app.analysis.context import AnalysisContext
from app.core.errors import InvalidRequest
from app.core.sanitize import safe_float

MAX_COLS = 40
CAUSATION_NOTE = "This indicates an association in this dataset; it does not establish a causal relationship."


def strength_label(r: float | None) -> str:
    if r is None:
        return "undefined"
    a = abs(r)
    if a < 0.1:
        return "negligible"
    if a < 0.3:
        return "weak"
    if a < 0.5:
        return "moderate"
    if a < 0.7:
        return "strong"
    return "very strong"


def describe_pair(a: str, b: str, r: float, n: int, method: str, other: float | None = None) -> str:
    direction = "positive" if r > 0 else "negative"
    sym = "Pearson r" if method == "pearson" else "Spearman ρ"
    txt = f"'{a}' and '{b}' show a {strength_label(r)} {direction} association ({sym} = {r:.2f}, n = {n:,}). "
    if other is not None and abs(r - other) > 0.2:
        alt = "Spearman ρ" if method == "pearson" else "Pearson r"
        txt += f"The {alt} is {other:.2f}, a notable gap that suggests a non-linear relationship or influential outliers. "
    return txt + CAUSATION_NOTE


def _frame(ctx: AnalysisContext, cols: list[str], df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({c: ctx.num(c, df) for c in cols})


def eligible_columns(ctx: AnalysisContext, columns: list[str] | None = None) -> tuple[list[str], list[dict[str, str]]]:
    excluded: list[dict[str, str]] = []
    for c, cs in ctx.schema.columns.items():
        if cs.role == "id":
            excluded.append({"column": c, "reason": "Identifier: numeric values carry no quantitative meaning."})
        elif cs.role in {"constant", "empty"}:
            excluded.append({"column": c, "reason": "No variation."})
    cols = ctx.schema.correlatable()
    if columns:
        cols = [c for c in cols if c in set(columns)]
    if len(cols) > MAX_COLS:
        order = sorted(cols, key=lambda c: ctx.schema[c].missing_pct)[:MAX_COLS]
        for c in cols:
            if c not in order:
                excluded.append({"column": c, "reason": f"Not shown: only {MAX_COLS} columns at a time (select columns to include it)."})
        cols = order
    return cols, excluded


def vif_table(df_num: pd.DataFrame, max_cols: int = 25) -> list[dict[str, Any]]:
    try:
        from statsmodels.stats.outliers_influence import variance_inflation_factor
        import statsmodels.api as sm
    except Exception:
        return []
    d = df_num.dropna()
    d = d.loc[:, d.std() > 0]
    if d.shape[1] < 2 or len(d) < max(30, 3 * d.shape[1]):
        return []
    if d.shape[1] > max_cols:
        d = d[list(d.var().sort_values(ascending=False).index[:max_cols])] if False else d.iloc[:, :max_cols]
    if len(d) > 20000:
        d = d.sample(20000, random_state=1)
    X = sm.add_constant((d - d.mean()) / d.std(), has_constant="add")
    out = []
    for i, c in enumerate(d.columns, start=1):
        try:
            v = float(variance_inflation_factor(X.to_numpy(), i))
        except Exception:
            v = float("inf")
        out.append({"column": c, "vif": v if np.isfinite(v) else None, "infinite": not np.isfinite(v)})
    return sorted(out, key=lambda r: -(r["vif"] if r["vif"] is not None else 1e18))


def run(ctx: AnalysisContext, method: str = "pearson", columns: list[str] | None = None, min_abs: float = 0.0,
        with_vif: bool = True) -> dict[str, Any]:
    if method not in {"pearson", "spearman"}:
        raise InvalidRequest("Unknown correlation method", hint="Use 'pearson' or 'spearman'.")
    cols, excluded = eligible_columns(ctx, columns)
    if len(cols) < 2:
        return {"method": method, "columns": cols, "matrix": [], "n_matrix": [], "pairs": [], "vif": [], "excluded": excluded,
                "note": "At least two numeric (non-identifier) columns are needed for correlation analysis."}
    df = ctx.sample("correlation (Spearman)") if method == "spearman" and ctx.is_sampled else ctx.df
    num = _frame(ctx, cols, df)
    corr = num.corr(method=method, min_periods=3)
    notna = num.notna().astype(int).to_numpy()
    n_mat = notna.T @ notna
    cm = corr.to_numpy()
    pairs = []
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            r = safe_float(cm[i, j])
            if r is None or abs(r) < min_abs:
                continue
            pairs.append({"a": cols[i], "b": cols[j], "r": r, "n": int(n_mat[i, j]), "strength": strength_label(r),
                          "direction": "positive" if r > 0 else "negative"})
    pairs.sort(key=lambda p: -abs(p["r"]))
    pairs = pairs[:400]
    # significance + the other method for the strongest pairs
    for p in pairs[:60]:
        d = num[[p["a"], p["b"]]].dropna()
        if len(d) >= 4 and d[p["a"]].std() > 0 and d[p["b"]].std() > 0:
            try:
                pr = stats.pearsonr(d[p["a"]], d[p["b"]])
                sr = stats.spearmanr(d[p["a"]], d[p["b"]])
                p["pearson"], p["spearman"] = safe_float(pr[0]), safe_float(sr[0])
                p["p_value"] = safe_float(pr[1] if method == "pearson" else sr[1])
                other = p["spearman"] if method == "pearson" else p["pearson"]
                p["gap_flag"] = other is not None and abs(p["r"] - other) > 0.2
                p["text"] = describe_pair(p["a"], p["b"], p["r"], len(d), method, other)
            except Exception:
                pass
    vif = []
    if with_vif:
        cont = [c for c in cols if ctx.schema[c].role in {"numeric_continuous", "numeric_discrete"}]
        if len(cont) >= 2:
            vif = vif_table(_frame(ctx, cont, ctx.sample("VIF") if ctx.is_sampled else ctx.df))
    return {"method": method, "columns": cols, "matrix": [[safe_float(v) for v in row] for row in cm],
            "n_matrix": n_mat.tolist(), "pairs": pairs, "vif": vif, "excluded": excluded, "note": CAUSATION_NOTE,
            "sampled": bool(method == "spearman" and ctx.is_sampled)}
