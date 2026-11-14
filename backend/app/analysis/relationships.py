"""Bivariate relationship analysis, plus automatic recommendation of which pairs deserve a look."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from app.analysis.context import AnalysisContext
from app.analysis.correlation import CAUSATION_NOTE, describe_pair, strength_label
from app.core.errors import InvalidRequest
from app.core.sanitize import fmt_p, safe_float

NUM_ROLES = {"numeric_continuous", "numeric_discrete"}
CAT_ROLES = {"categorical", "boolean", "binary", "high_cardinality"}


def kind_of(ctx: AnalysisContext, col: str) -> str:
    cs = ctx.schema.columns.get(col)
    if cs is None:
        raise InvalidRequest(f"Unknown column '{col}'")
    if cs.role in NUM_ROLES:
        return "numeric"
    if cs.role in CAT_ROLES:
        return "categorical"
    reason = {"id": "is an identifier", "text": "is free text", "datetime": "is a date (use the Time Series page)",
              "constant": "is constant", "empty": "is empty"}.get(cs.role, "cannot be analysed")
    raise InvalidRequest(f"'{col}' {reason}", hint="Choose a numeric or categorical column.")


def cat_labels(ctx: AnalysisContext, col: str, df: pd.DataFrame) -> pd.Series:
    s = df[col]
    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        return s.map(lambda v: np.nan if pd.isna(v) else (str(int(v)) if float(v).is_integer() else str(v)))
    return s.astype("object").where(s.notna()).map(lambda v: v if pd.isna(v) else str(v))


# ------------------------------------------------------------------ numeric vs numeric
def _num_num(ctx: AnalysisContext, x: str, y: str, max_points: int) -> dict[str, Any]:
    d = pd.DataFrame({x: ctx.num(x), y: ctx.num(y)}).replace([np.inf, -np.inf], np.nan).dropna()
    n = len(d)
    if n < 3:
        raise InvalidRequest("Too few complete rows to relate these variables", f"Only {n} row(s) have both '{x}' and '{y}'.")
    res: dict[str, Any] = {"kind": "num_num", "x": x, "y": y, "n": n}
    if d[x].std() == 0 or d[y].std() == 0:
        res["note"] = "One of the variables is constant in the selected rows, so no correlation can be computed."
        return res
    pr, sr = stats.pearsonr(d[x], d[y]), stats.spearmanr(d[x], d[y])
    lr = stats.linregress(d[x], d[y])
    res.update({"pearson": {"r": float(pr[0]), "p": float(pr[1])}, "spearman": {"rho": float(sr[0]), "p": float(sr[1])},
                "regression": {"slope": float(lr.slope), "intercept": float(lr.intercept), "r2": float(lr.rvalue ** 2), "stderr": float(lr.stderr),
                               "x0": float(d[x].min()), "x1": float(d[x].max())}})
    pts = d if n <= max_points else d.sample(max_points, random_state=ctx.seed)
    if n > max_points:
        ctx.sampled_tools.add("relationship scatter")
    res["points"] = {"x": pts[x].tolist(), "y": pts[y].tolist(), "index": [int(i) for i in pts.index]}
    res["sampled_points"] = n > max_points
    try:
        from statsmodels.nonparametric.smoothers_lowess import lowess
        sm_pts = d if n <= 3000 else d.sample(3000, random_state=ctx.seed)
        lw = lowess(sm_pts[y], sm_pts[x], frac=0.5 if len(sm_pts) < 500 else 0.3, return_sorted=True)
        keep = np.unique(np.linspace(0, len(lw) - 1, min(150, len(lw))).astype(int))
        res["lowess"] = {"x": lw[keep, 0].tolist(), "y": lw[keep, 1].tolist()}
    except Exception:
        res["lowess"] = None
    res["interpretation"] = describe_pair(x, y, float(pr[0]), n, "pearson", float(sr[0]))
    res["slope_text"] = f"On a straight-line fit, each 1-unit increase in '{x}' goes with a {lr.slope:+.4g} change in '{y}' (R² = {lr.rvalue ** 2:.2f})."
    return res


# ------------------------------------------------------------------ categorical vs numeric
def _group_stats(g: np.ndarray) -> dict[str, float]:
    q1, med, q3 = np.quantile(g, [0.25, 0.5, 0.75])
    return {"count": int(len(g)), "mean": float(g.mean()), "median": float(med), "std": float(g.std(ddof=1)) if len(g) > 1 else 0.0,
            "min": float(g.min()), "max": float(g.max()), "q1": float(q1), "q3": float(q3)}


def _cat_num(ctx: AnalysisContext, cat: str, num: str, max_groups: int, per_group_values: int) -> dict[str, Any]:
    d = pd.DataFrame({"g": cat_labels(ctx, cat, ctx.df), "v": ctx.num(num)}).replace([np.inf, -np.inf], np.nan).dropna()
    if d.empty:
        raise InvalidRequest("No complete rows to compare", f"No row has both '{cat}' and '{num}'.")
    counts = d["g"].value_counts()
    keep = [g for g in counts.index[:max_groups] if counts[g] >= 2]
    omitted = int(len(counts) - len(keep))
    dd = d[d["g"].isin(keep)]
    groups = {g: dd.loc[dd["g"] == g, "v"].to_numpy() for g in keep}
    res: dict[str, Any] = {"kind": "cat_num", "category": cat, "numeric": num, "n": int(len(dd)), "n_groups": len(keep),
                           "omitted_groups": omitted, "groups": []}
    rng = np.random.default_rng(ctx.seed)
    for g in keep:
        arr = groups[g]
        vals = arr if len(arr) <= per_group_values else rng.choice(arr, per_group_values, replace=False)
        res["groups"].append({"group": g, **_group_stats(arr), "values": vals.tolist()})
    if len(keep) < 2:
        res["note"] = "At least two groups with 2+ observations are needed for a comparison."
        return res
    arrs = [groups[g] for g in keep]
    tot = np.concatenate(arrs)
    gm = tot.mean()
    ss_b = sum(len(a) * (a.mean() - gm) ** 2 for a in arrs)
    ss_t = float(((tot - gm) ** 2).sum())
    eta2 = float(ss_b / ss_t) if ss_t > 0 else 0.0
    tests: dict[str, Any] = {"eta_squared": eta2, "eta_label": "large" if eta2 >= 0.14 else "medium" if eta2 >= 0.06 else "small" if eta2 >= 0.01 else "negligible"}
    try:
        h, p = stats.kruskal(*arrs)
        tests["kruskal"] = {"H": float(h), "p": float(p)}
    except Exception:
        pass
    try:
        if all(np.std(a) > 0 for a in arrs):
            f, p = stats.f_oneway(*arrs)
            tests["anova"] = {"F": float(f), "p": float(p)}
    except Exception:
        pass
    if len(arrs) == 2:
        a, b = arrs
        try:
            u, p = stats.mannwhitneyu(a, b, alternative="two-sided")
            tests["mann_whitney"] = {"U": float(u), "p": float(p)}
            t, pt = stats.ttest_ind(a, b, equal_var=False)
            tests["welch_t"] = {"t": float(t), "p": float(pt)}
            sp = np.sqrt(((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / (len(a) + len(b) - 2))
            tests["cohens_d"] = float((a.mean() - b.mean()) / sp) if sp > 0 else None
        except Exception:
            pass
    res["tests"] = tests
    by_med = sorted(res["groups"], key=lambda g: g["median"])
    lo, hi = by_med[0], by_med[-1]
    p_main = tests.get("kruskal", {}).get("p")
    sig = "statistically significant" if p_main is not None and p_main < 0.05 else "not statistically significant"
    res["interpretation"] = (
        f"The median of '{num}' is highest in '{hi['group']}' ({hi['median']:.4g}) and lowest in '{lo['group']}' ({lo['median']:.4g}). "
        f"Group differences are {sig} (Kruskal-Wallis p {fmt_p(p_main)}) with a {tests['eta_label']} effect size (η² = {eta2:.2f}). "
        f"This describes association, not causation." if p_main is not None else f"Median ranges from {lo['median']:.4g} to {hi['median']:.4g}.")
    return res


# ------------------------------------------------------------------ categorical vs categorical
def cramers_v(table: np.ndarray) -> float:
    n = table.sum()
    if n == 0 or min(table.shape) < 2:
        return 0.0
    chi2 = stats.chi2_contingency(table, correction=False)[0]
    phi2 = chi2 / n
    r, k = table.shape
    phi2c = max(0.0, phi2 - (k - 1) * (r - 1) / (n - 1))
    rc, kc = r - (r - 1) ** 2 / (n - 1), k - (k - 1) ** 2 / (n - 1)
    denom = min(kc - 1, rc - 1)
    return float(np.sqrt(phi2c / denom)) if denom > 0 else 0.0


def _cat_cat(ctx: AnalysisContext, a: str, b: str, max_levels: int = 15) -> dict[str, Any]:
    d = pd.DataFrame({"a": cat_labels(ctx, a, ctx.df), "b": cat_labels(ctx, b, ctx.df)}).dropna()
    if d.empty:
        raise InvalidRequest("No complete rows to cross-tabulate")

    def collapse(s: pd.Series) -> tuple[pd.Series, int]:
        vc = s.value_counts()
        if len(vc) <= max_levels:
            return s, 0
        top = set(vc.index[:max_levels - 1])
        return s.where(s.isin(top), "(other)"), int(len(vc) - (max_levels - 1))
    ca, oa = collapse(d["a"])
    cb, ob = collapse(d["b"])
    ct = pd.crosstab(ca, cb)
    ct = ct.loc[ct.sum(axis=1).sort_values(ascending=False).index, ct.sum(axis=0).sort_values(ascending=False).index]
    tab = ct.to_numpy().astype(float)
    res: dict[str, Any] = {"kind": "cat_cat", "a": a, "b": b, "n": int(tab.sum()), "rows": ct.index.tolist(), "cols": ct.columns.tolist(),
                           "counts": ct.to_numpy().tolist(), "collapsed": {"a": oa, "b": ob}}
    rowp = ct.div(ct.sum(axis=1), axis=0) * 100
    res["row_pct"] = rowp.to_numpy().tolist()
    if tab.shape[0] < 2 or tab.shape[1] < 2:
        res["note"] = "Both variables need at least two levels to measure association."
        return res
    chi2, p, dof, exp = stats.chi2_contingency(tab, correction=False)
    v = cramers_v(tab)
    low_exp = float((exp < 5).mean())
    res.update({"chi2": float(chi2), "p_value": float(p), "dof": int(dof), "cramers_v": v, "strength": "strong" if v >= 0.5 else "moderate" if v >= 0.3 else "weak" if v >= 0.1 else "negligible",
                "share_expected_lt5": low_exp, "expected_warning": low_exp > 0.2,
                "std_residuals": ((tab - exp) / np.sqrt(np.where(exp > 0, exp, 1))).tolist()})
    res["interpretation"] = (f"'{a}' and '{b}' have a {res['strength']} association (Cramér's V = {v:.2f}, χ² p {fmt_p(p)}, n = {int(tab.sum()):,}). "
                             + ("Many cells have expected counts below 5, so the chi-square p-value is unreliable. " if low_exp > 0.2 else "")
                             + "This does not establish a causal relationship.")
    return res


def relationship(ctx: AnalysisContext, x: str, y: str, max_points: int = 5000, max_groups: int = 12, per_group_values: int = 400) -> dict[str, Any]:
    if x == y:
        raise InvalidRequest("Choose two different variables")
    kx, ky = kind_of(ctx, x), kind_of(ctx, y)
    if kx == "numeric" and ky == "numeric":
        return _num_num(ctx, x, y, max_points)
    if kx == "categorical" and ky == "categorical":
        return _cat_cat(ctx, x, y)
    cat, num = (x, y) if kx == "categorical" else (y, x)
    r = _cat_num(ctx, cat, num, max_groups, per_group_values)
    r["x"], r["y"] = x, y
    return r


# ------------------------------------------------------------------ recommendation
def _eta2_rank(groups: pd.Series, values: pd.Series) -> float:
    d = pd.DataFrame({"g": groups, "v": values}).dropna()
    if d["g"].nunique() < 2 or len(d) < 10:
        return 0.0
    r = d["v"].rank()
    gm = r.mean()
    g = r.groupby(d["g"])
    ss_b = (g.count() * (g.mean() - gm) ** 2).sum()
    ss_t = ((r - gm) ** 2).sum()
    return float(ss_b / ss_t) if ss_t > 0 else 0.0


def recommend(ctx: AnalysisContext, max_items: int = 12) -> dict[str, Any]:
    sch = ctx.schema
    df = ctx.sample("relationship recommendations") if ctx.is_sampled else ctx.df
    if len(df) > 30000:
        df = df.sample(30000, random_state=ctx.seed)
        ctx.sampled_tools.add("relationship recommendations")
    nums = sorted(sch.numeric(), key=lambda c: sch[c].missing_pct)[:30]
    cats = []
    for c in sch.by_role("categorical", "boolean", "binary"):
        if 2 <= sch[c].n_unique <= 20:
            cats.append(c)
    cats = sorted(cats, key=lambda c: sch[c].missing_pct)[:20]
    targets = set(sch.target_candidates)
    items: list[dict[str, Any]] = []
    if len(nums) >= 2:
        num = pd.DataFrame({c: ctx.num(c, df) for c in nums})
        cm = num.corr(method="spearman", min_periods=10).to_numpy()
        for i in range(len(nums)):
            for j in range(i + 1, len(nums)):
                r = cm[i, j]
                if np.isfinite(r) and abs(r) >= (0.1 if (nums[i] in targets or nums[j] in targets) else 0.3):
                    items.append({"kind": "num_num", "x": nums[i], "y": nums[j], "metric": "Spearman ρ", "score": float(abs(r)), "signed": float(r),
                                  "strength": strength_label(float(r)), "reason": f"{strength_label(float(r)).capitalize()} {'positive' if r > 0 else 'negative'} monotonic association (ρ = {r:.2f})."})
    labels = {c: cat_labels(ctx, c, df) for c in cats}
    numdf = {c: ctx.num(c, df) for c in nums}
    for c in cats:
        for v in nums:
            if c == v:
                continue
            e = _eta2_rank(labels[c], numdf[v])
            if e >= (0.01 if (c in targets or v in targets) else 0.06):
                items.append({"kind": "cat_num", "x": c, "y": v, "metric": "η² (rank)", "score": e, "strength": "large" if e >= 0.14 else "medium" if e >= 0.06 else "small",
                              "reason": f"'{v}' differs between groups of '{c}' (rank η² = {e:.2f}, {'large' if e >= 0.14 else 'medium' if e >= 0.06 else 'small'} effect)."})
    for i in range(len(cats)):
        for j in range(i + 1, len(cats)):
            a, b = cats[i], cats[j]
            d = pd.DataFrame({"a": labels[a], "b": labels[b]}).dropna()
            if len(d) < 20:
                continue
            ct = pd.crosstab(d["a"], d["b"]).to_numpy().astype(float)
            if min(ct.shape) < 2:
                continue
            v = cramers_v(ct)
            if v >= (0.1 if (a in targets or b in targets) else 0.2):
                items.append({"kind": "cat_cat", "x": a, "y": b, "metric": "Cramér's V", "score": v, "strength": "strong" if v >= 0.5 else "moderate" if v >= 0.3 else "weak",
                              "reason": f"Categories of '{a}' and '{b}' are associated (V = {v:.2f})."})
    for it in items:
        it["involves_target"] = it["x"] in targets or it["y"] in targets
    items.sort(key=lambda it: (-int(it["involves_target"]), -it["score"]))
    weak = False
    if not items:
        weak = True
    return {"items": items[:max_items], "n_candidates": len(items), "target_candidates": sch.target_candidates, "weak": weak,
            "evaluated": {"numeric": len(nums), "categorical": len(cats)}}
