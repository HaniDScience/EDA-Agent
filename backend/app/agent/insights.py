"""Deterministic insight engine. Every insight is generated from computed results and carries its evidence."""
from __future__ import annotations

from typing import Any

from app.analysis.methodology import causes_for
from app.analysis.quality import SEV_ORDER

PAGE_FOR_TYPE = {"missing": "quality", "duplicates": "quality"}


def _ev(label: str, value: Any, column: str | None = None) -> dict[str, Any]:
    return {"label": label, "value": value, "column": column}


def _fmt(v: float | None, nd: int = 3) -> str:
    if v is None:
        return "n/a"
    a = abs(v)
    if a != 0 and (a >= 1e6 or a < 1e-3):
        return f"{v:.3g}"
    return f"{v:,.{nd}g}" if a < 1000 else f"{v:,.0f}"


class Insight(dict):
    pass


def _mk(id_: str, title: str, sev: str, cat: str, what: str, evidence: list[dict[str, Any]], why: str, nxt: str,
        columns: list[str] | None = None, page: str = "overview", method: str | None = None, score: float = 0.0) -> dict[str, Any]:
    return {"id": id_, "title": title, "severity": sev, "category": cat, "what": what, "evidence": evidence, "why": why, "causes": causes_for(id_),
            "next": nxt, "columns": columns or [], "page": page, "method": method, "score": float(score)}


def from_quality(quality: dict[str, Any]) -> list[dict[str, Any]]:
    out, low_count = [], 0
    for i in quality["issues"]:
        if i["severity"] == "Informational":
            continue
        if i["severity"] == "Low":
            low_count += 1
            if low_count > 6:
                continue
        ev = []
        for k, v in i["evidence"].items():
            if isinstance(v, (int, float, str)) and not isinstance(v, bool):
                ev.append(_ev(k.replace("_", " "), v, i["columns"][0] if i["columns"] else None))
        out.append(_mk(i["type"] + ":" + i["id"], i["title"], i["severity"], "Data quality", i["what"], ev, i["why"], i["investigate"],
                       i["columns"], "quality", i.get("method"), SEV_ORDER[i["severity"]]))
    return out


def run(ctx, results: dict[str, Any], rel_details: dict[str, Any]) -> list[dict[str, Any]]:
    ins: list[dict[str, Any]] = []
    if "quality" in results:
        ins += from_quality(results["quality"])
    n = ctx.n_rows

    # ---------- distribution shape ----------
    num = results.get("numeric", {}).get("columns", {})
    skewed = []
    for c, st in num.items():
        cs = ctx.schema[c]
        if cs.role != "numeric_continuous" or st.get("count", 0) < 30 or st.get("skew") is None:
            continue
        if abs(st["skew"]) >= 1:
            skewed.append((c, st))
    skewed.sort(key=lambda t: -abs(t[1]["skew"]))
    for c, st in skewed[:5]:
        side = "right" if st["skew"] > 0 else "left"
        ratio = st["mean"] / st["median"] if st["median"] not in (0, None) else None
        what = (f"'{c}' is {'strongly' if abs(st['skew']) >= 2 else 'moderately'} {side}-skewed (skewness {st['skew']:.2f}): the mean ({_fmt(st['mean'])}) "
                f"{'exceeds' if st['mean'] > st['median'] else 'is below'} the median ({_fmt(st['median'])}), and values run from {_fmt(st['min'])} to {_fmt(st['max'])} "
                f"with 99% below {_fmt(st['p99'])}.")
        nxt = ("Consider a log or Box-Cox transform for models that assume symmetry; describe the typical value with the median."
               if st["skew"] > 0 and st["min"] > 0 else "Check whether the long tail is real (legitimate extremes) or caused by errors, then decide on a transform or robust methods.")
        ins.append(_mk(f"skew-{c}", f"'{c}' is {side}-skewed", "Medium" if abs(st["skew"]) >= 2 else "Low", "Distribution", what,
                       [_ev("skewness", round(st["skew"], 2), c), _ev("mean", st["mean"], c), _ev("median", st["median"], c), _ev("excess kurtosis", st.get("kurtosis"), c), _ev("p99", st["p99"], c)],
                       "Skewed variables break the normality assumption of many statistical tests and linear models, and the mean misrepresents the typical value.", nxt,
                       [c], "numerical", "skewness", abs(st["skew"])))
    if len(skewed) > 5:
        ins.append(_mk("skew-more", f"{len(skewed) - 5} more skewed numeric variables", "Informational", "Distribution",
                       "Other strongly skewed columns: " + ", ".join(f"'{c}'" for c, _ in skewed[5:10]) + ("…" if len(skewed) > 10 else "") + ".",
                       [_ev("skewed columns", len(skewed))], "Skew affects transformations and model choice across all of them.", "Review them on the Numerical page.", [c for c, _ in skewed[5:10]], "numerical", "skewness"))
    multimodal = [(c, st) for c, st in num.items() if st.get("n_modes", 1) >= 2 and ctx.schema[c].role == "numeric_continuous"]
    for c, st in multimodal[:3]:
        ins.append(_mk(f"modes-{c}", f"'{c}' has {st['n_modes']} distinct peaks", "Low", "Distribution",
                       f"The density estimate of '{c}' shows {st['n_modes']} modes (median {_fmt(st['median'])}, mean {_fmt(st['mean'])}).",
                       [_ev("modes", st["n_modes"], c), _ev("median", st["median"], c)],
                       "Several peaks usually mean the data mixes subpopulations; a single mean/SD then describes none of them.",
                       "Look for a categorical variable that separates the groups (Relationships page).", [c], "distributions", "kde"))

    # ---------- outliers ----------
    outs = results.get("outliers", {}).get("columns", {})
    for c, o in sorted(outs.items(), key=lambda t: -t[1]["iqr"]["pct"]):
        pct, cnt = o["iqr"]["pct"], o["iqr"]["count"]
        cl = o["classes"]
        if cl["potentially_erroneous"] > 0:
            ins.append(_mk(f"err-{c}", f"'{c}' has potentially erroneous extreme values", "High", "Outliers",
                           f"{cl['potentially_erroneous']:,} flagged value(s) in '{c}' break plausibility rules (impossible range or sentinel-like codes).",
                           [_ev("potentially erroneous", cl["potentially_erroneous"], c), _ev("IQR outliers", cnt, c), _ev("max", o["fences"]["upper"], c)],
                           "Impossible values distort means, correlations and models.", "Open the Outliers page, inspect these rows and confirm against the source.", [c], "outliers", "outlier_classification", 10 + cl["potentially_erroneous"]))
        if pct >= 5 or (o["iqr"]["extreme"] / max(o["n"], 1) >= 0.01):
            ins.append(_mk(f"out-{c}", f"'{c}' contains many potential outliers", "Medium" if pct >= 5 else "Low", "Outliers",
                           f"{cnt:,} of {o['n']:,} values in '{c}' ({pct:.1f}%) fall outside the IQR fences [{_fmt(o['fences']['lower'])}, {_fmt(o['fences']['upper'])}]; "
                           f"{o['iqr']['extreme']:,} are extreme (beyond 3×IQR). {cl['legitimate_extreme']:,} look like a legitimate long tail.",
                           [_ev("IQR outliers", cnt, c), _ev("share", f"{pct:.1f}%", c), _ev("extreme (3×IQR)", o["iqr"]["extreme"], c), _ev("flagged by z-score", o["zscore"]["count"], c), _ev("flagged by modified z", o["modified_z"]["count"], c)],
                           "A large outlier share can come from skew, mixed populations or errors; each cause calls for a different treatment.",
                           "Inspect the most extreme rows; if the variable is right-skewed, check outliers on a log scale before removing anything.", [c], "outliers", "iqr", pct))
    # ---------- correlations ----------
    corr = results.get("correlation", {})
    strong = [p for p in corr.get("pairs", []) if abs(p["r"]) >= 0.7][:5]
    for p in strong:
        sev = "High" if abs(p["r"]) >= 0.9 else "Medium"
        ins.append(_mk(f"corr-{p['a']}-{p['b']}", f"'{p['a']}' and '{p['b']}' are strongly associated", sev, "Relationships",
                       f"'{p['a']}' and '{p['b']}' have a {p['strength']} {p['direction']} {'Pearson' if corr['method'] == 'pearson' else 'Spearman'} association ({p['r']:.2f}, n = {p['n']:,}). "
                       "These variables show a strong association in this dataset, but this does not establish a causal relationship.",
                       [_ev("correlation", round(p["r"], 3)), _ev("n", p["n"]), _ev("Pearson", p.get("pearson")), _ev("Spearman", p.get("spearman"))],
                       "Near-duplicate information inflates model coefficients and can leak a derived column into a predictor." if abs(p["r"]) >= 0.9 else "Strongly associated variables are candidates for feature selection or for explaining each other.",
                       "Plot the pair, check whether one is computed from the other, and think about a common driver.", [p["a"], p["b"]], "correlations", corr["method"], abs(p["r"])))
    for v in corr.get("vif", []):
        if v["infinite"] or (v["vif"] or 0) >= 10:
            vif_txt = "infinite" if v["infinite"] else format(v["vif"], ".1f")
            ins.append(_mk(f"vif-{v['column']}", f"'{v['column']}' is highly collinear with other variables", "Medium", "Relationships",
                           f"The variance inflation factor of '{v['column']}' is {vif_txt}: it can be almost fully predicted from the other numeric variables.",
                           [_ev("VIF", None if v["infinite"] else round(v["vif"], 1), v["column"])],
                           "Multicollinearity makes linear-model coefficients unstable and hard to interpret.", "Drop or combine redundant variables, or use regularisation.", [v["column"]], "correlations", "vif", v["vif"] or 1e6))
            break
    gaps = [p for p in corr.get("pairs", []) if p.get("gap_flag")][:2]
    for p in gaps:
        ins.append(_mk(f"gap-{p['a']}-{p['b']}", f"Pearson and Spearman disagree for '{p['a']}' vs '{p['b']}'", "Low", "Relationships",
                       f"Pearson r = {p['pearson']:.2f} while Spearman ρ = {p['spearman']:.2f}.", [_ev("Pearson", round(p["pearson"], 3)), _ev("Spearman", round(p["spearman"], 3))],
                       "A gap this large usually means a non-linear but monotonic relationship, or a few influential outliers.", "Look at the scatter plot with the LOWESS trend.", [p["a"], p["b"]], "relationships", "spearman"))
    # ---------- categorical ----------
    cat = results.get("categorical", {}).get("columns", {})
    for c, st in cat.items():
        cs = ctx.schema[c]
        if st.get("count", 0) == 0:
            continue
        if cs.role in {"binary", "boolean"} or st["n_unique"] == 2:
            minority = 1 - st["top_share"]
            if minority < 0.2:
                ins.append(_mk(f"imb-{c}", f"'{c}' is imbalanced ({minority:.1%} minority)", "Medium" if c in ctx.schema.target_candidates else "Low", "Categorical",
                               f"'{st['top_value']}' accounts for {st['top_share']:.1%} of '{c}'; the other class has {minority:.1%} ({int(round(minority * st['count'])):,} rows).",
                               [_ev("majority share", f"{st['top_share']:.1%}", c), _ev("rows", st["count"], c)],
                               "For a target variable this affects metric choice (accuracy is misleading) and may require stratified splits or class weights.",
                               "Use precision/recall/AUC rather than accuracy; check the minority class has enough examples.", [c], "categorical", "entropy", minority))
        elif st["top_share"] >= 0.8:
            ins.append(_mk(f"dom-{c}", f"One category dominates '{c}'", "Low", "Categorical",
                           f"'{st['top_value']}' makes up {st['top_share']:.1%} of '{c}' ({st['n_unique']:,} categories).", [_ev("top share", f"{st['top_share']:.1%}", c), _ev("categories", st["n_unique"], c)],
                           "A dominant category leaves little variation to learn from and makes the remaining levels sparse.", "Consider grouping the minor levels.", [c], "categorical", "entropy", st["top_share"]))
        elif st["n_unique"] >= 10 and st["categories_for_80pct_share"] <= 0.2:
            ins.append(_mk(f"pareto-{c}", f"A few categories account for most of '{c}'", "Informational", "Categorical",
                           f"{st['categories_for_80pct']:,} of {st['n_unique']:,} categories in '{c}' cover 80% of observations; {st['rare_categories']:,} categories are rare (<1% each).",
                           [_ev("categories for 80%", st["categories_for_80pct"], c), _ev("total categories", st["n_unique"], c), _ev("rare categories", st["rare_categories"], c)],
                           "Long tails of rare categories create sparse groups and unstable per-category statistics.", "Group rare levels into 'Other' for modelling.", [c], "categorical", "pareto", 1 - st["categories_for_80pct_share"]))
    # ---------- relationships & target ----------
    rec = results.get("relationships", {})
    items = rec.get("items", [])
    tgt = ctx.schema.target_candidates[0] if ctx.schema.target_candidates else None
    if tgt:
        top = [i for i in items if i["x"] == tgt or i["y"] == tgt][:5]
        if top:
            names = [(i["y"] if i["x"] == tgt else i["x"]) for i in top]
            ins.append(_mk(f"target-{tgt}", f"Variables most associated with '{tgt}'", "Medium", "Relationships",
                           f"Treating '{tgt}' as a possible target, the strongest associated variables are " + ", ".join(f"'{n_}' ({i['metric']} {i['score']:.2f})" for n_, i in zip(names, top)) + ".",
                           [_ev(i["metric"], round(i["score"], 3), n_) for n_, i in zip(names, top)],
                           "These are the first candidates for predictive features; associations do not imply the variable causes the outcome.",
                           "Check each for leakage (is it known before the outcome?) and compare in the Relationships page.", names, "relationships", "spearman", 5))
    seen = 0
    for key, d in rel_details.items():
        if d.get("kind") == "cat_num" and d.get("tests") and d["tests"].get("eta_squared", 0) >= 0.14 and (d["tests"].get("kruskal", {}).get("p", 1) < 0.01):
            hi = max(d["groups"], key=lambda g: g["median"]); lo = min(d["groups"], key=lambda g: g["median"])
            ins.append(_mk(f"grp-{d['category']}-{d['numeric']}", f"'{d['numeric']}' differs between groups of '{d['category']}'", "Medium", "Relationships",
                           f"The median of '{d['numeric']}' is {_fmt(hi['median'])} in '{hi['group']}' versus {_fmt(lo['median'])} in '{lo['group']}' (η² = {d['tests']['eta_squared']:.2f}, a {d['tests']['eta_label']} effect; Kruskal-Wallis p < 0.01).",
                           [_ev("η²", round(d["tests"]["eta_squared"], 3)), _ev("highest median", hi["median"], hi["group"]), _ev("lowest median", lo["median"], lo["group"]), _ev("groups", d["n_groups"])],
                           "A categorical split that explains this much variance is a strong segmentation or predictor variable.", "Compare full distributions per group and check group sizes.", [d["category"], d["numeric"]], "relationships", "anova", d["tests"]["eta_squared"]))
            seen += 1
        elif d.get("kind") == "cat_cat" and d.get("cramers_v", 0) >= 0.3 and d.get("p_value", 1) < 0.01 and not d.get("expected_warning"):
            ins.append(_mk(f"cc-{d['a']}-{d['b']}", f"'{d['a']}' and '{d['b']}' are associated", "Low", "Relationships",
                           f"Categories of '{d['a']}' and '{d['b']}' show a {d['strength']} association (Cramér's V = {d['cramers_v']:.2f}, n = {d['n']:,}).",
                           [_ev("Cramér's V", round(d["cramers_v"], 3)), _ev("n", d["n"])], "Associated categorical variables may be redundant or reflect a hierarchy.", "Inspect the cross-tab for the cells driving the association.", [d["a"], d["b"]], "relationships", "cramers_v", d["cramers_v"]))
        if seen >= 3:
            pass
    # ---------- anomalies ----------
    an = results.get("anomalies")
    if an and an.get("active"):
        c = an["counts"]
        ins.append(_mk("anom", f"{c['consensus']:,} records are flagged as anomalies by multiple methods", "Medium" if c["consensus"] else "Informational", "Anomalies",
                       f"Isolation Forest flagged {c['isolation_forest']:,} of {an['n_rows_scored']:,} scored records, LOF {c['lof']:,} and Mahalanobis distance {c['mahalanobis']:,}; {c['consensus']:,} were flagged by at least two methods.",
                       [_ev("Isolation Forest", c["isolation_forest"]), _ev("LOF", c["lof"]), _ev("Mahalanobis", c["mahalanobis"]), _ev("consensus (≥2)", c["consensus"]), _ev("contamination", an["config"]["contamination"])],
                       "Anomalies are unusual combinations of values: possible errors, fraud-like behaviour or genuinely rare cases. The flagged share is set by the contamination parameter.",
                       "Inspect the top-ranked records and their per-feature explanations on the Anomalies page.", an["features"][:5], "anomalies", "isolation_forest", c["consensus"]))
    # ---------- time series ----------
    ts = results.get("timeseries_default")
    if ts:
        tr = ts.get("trend")
        if tr and tr["significant"]:
            ins.append(_mk("ts-trend", f"A {tr['direction']} trend over time in {'record count' if not ts['metric'] else ts['metric']}", "Medium", "Time series",
                           f"The {ts['freq']} {ts['agg']} of {'records' if not ts['metric'] else repr(ts['metric'])} by '{ts['date_column']}' trends {tr['direction']} "
                           f"({_fmt(tr['relative_change_pct'], 3) + '% change across the period' if tr['relative_change_pct'] is not None else ''}; Kendall τ = {tr['kendall_tau']:.2f}, p = {tr['p_value']:.3f}).",
                           [_ev("slope per period", tr["slope_per_period"]), _ev("Kendall τ", round(tr["kendall_tau"], 3)), _ev("R²", round(tr["r2"], 3)), _ev("periods", ts["n_periods"])],
                           "A trend means the series is non-stationary; naive averages and train/test splits can mislead.", "Check whether it reflects growth, changed collection, or a one-off shift.", [ts["date_column"]], "timeseries", "trend", abs(tr["kendall_tau"])))
        if ts["seasonality"]["indicated"]:
            s = ts["seasonality"]
            ins.append(_mk("ts-season", "Repeating seasonal pattern detected", "Low", "Time series", f"The autocorrelation at the seasonal lag ({s['lag']} periods) is {s['acf_at_lag']:.2f}, above the significance band of ±{s['threshold']:.2f}.",
                           [_ev("ACF at lag", round(s["acf_at_lag"], 3)), _ev("lag", s["lag"])], "Seasonality must be modelled or removed before forecasting or anomaly detection on time.", "Inspect the calendar profile.", [ts["date_column"]], "timeseries", "seasonality", s["acf_at_lag"]))
        if ts["n_spikes"]:
            top = ts["spikes"][0]
            ins.append(_mk("ts-spikes", f"{ts['n_spikes']} unusual spike/drop period(s)", "Low", "Time series", f"The largest is a {top['kind']} at {top['x'][:10]} (value {_fmt(top['y'])}, robust score {top['score']}).",
                           [_ev("unusual periods", ts["n_spikes"]), _ev("largest score", top["score"])], "Spikes can be real events, batch loads or logging errors.", "Check what happened at those dates.", [ts["date_column"]], "timeseries", "spikes", abs(top["score"])))
        if ts["gaps"] and (ts["empty_pct"] >= 5 or ts["gaps"][0]["periods"] >= 3):
            g = ts["gaps"][0]
            ins.append(_mk("ts-gaps", f"{ts['n_empty_periods']} {ts['freq']} period(s) have no records", "Medium" if ts["empty_pct"] >= 10 else "Low", "Time series",
                           f"{ts['empty_pct']:.1f}% of {ts['freq']} periods are empty; the longest gap is {g['periods']} period(s) starting {g['start'][:10]}.", [_ev("empty periods", ts["n_empty_periods"]), _ev("longest gap", g["periods"])],
                           "Missing periods can mean outages in collection, which bias aggregates and trends.", "Confirm whether there was truly no activity.", [ts["date_column"]], "timeseries", "missingness", ts["empty_pct"]))
    ins.sort(key=lambda i: (-SEV_ORDER[i["severity"]], -i["score"]))
    seen_ids, unique = set(), []
    for i in ins:
        if i["id"] not in seen_ids:
            seen_ids.add(i["id"])
            unique.append(i)
    return unique[:45]
