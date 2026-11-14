"""Report builder: turns the computed bundle into a structured, evidence-based EDA report."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from app.analysis import numeric, relationships
from app.analysis.context import AnalysisContext
from app.analysis.methodology import METHODS
from app.llm.analyst import polish
from app.llm.facts import FactStore, n
from app.llm.providers import LLMProvider
from app.reporting import figures as F


@dataclass
class Block:
    kind: str  # h1 h2 h3 p ul ol table fig callout
    text: str = ""
    items: list[str] = field(default_factory=list)
    header: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    png: bytes | None = None
    caption: str = ""
    name: str = ""
    tone: str = "info"


@dataclass
class Report:
    title: str
    subtitle: str
    meta: dict[str, Any]
    blocks: list[Block] = field(default_factory=list)
    narrative_source: str = "deterministic"

    def figures(self) -> list[Block]:
        return [b for b in self.blocks if b.kind == "fig" and b.png]


class _B:
    def __init__(self) -> None:
        self.blocks: list[Block] = []
        self._fig = 0

    def h(self, level: int, text: str): self.blocks.append(Block(f"h{level}", text))
    def p(self, text: str): self.blocks.append(Block("p", text))
    def ul(self, items: list[str]):
        if items: self.blocks.append(Block("ul", items=items))
    def ol(self, items: list[str]):
        if items: self.blocks.append(Block("ol", items=items))
    def callout(self, text: str, tone: str = "info"): self.blocks.append(Block("callout", text, tone=tone))
    def table(self, header: list[str], rows: list[list[Any]], caption: str = ""):
        if rows: self.blocks.append(Block("table", header=header, rows=[[str(c) for c in r] for r in rows], caption=caption))
    def fig(self, png: bytes | None, caption: str):
        if png:
            self._fig += 1
            self.blocks.append(Block("fig", png=png, caption=f"Figure {self._fig}. {caption}", name=f"figure_{self._fig:02d}.png"))


def _pct(v: float | None, nd: int = 1) -> str:
    return "n/a" if v is None else f"{v:.{nd}f}%"


def _cols(cs: list[str], k: int = 4) -> str:
    cs = [f"'{c}'" for c in cs]
    return ", ".join(cs[:k]) + (f" and {len(cs) - k} more" if len(cs) > k else "")


def build_report(ctx: AnalysisContext, bundle: dict[str, Any], provider: LLMProvider) -> Report:
    ov, q, plan = bundle["overview"], bundle["quality"], bundle["plan"]
    rep = Report(title=f"Exploratory Data Analysis: {ov['name']}", subtitle="Automated EDA report", meta={
        "dataset": ov["name"], "rows": ov["rows"], "columns": ov["columns"], "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "filtered": ov["filtered"], "filters": ov["filters"], "sampled": bundle["sampling"]["sampled"]})
    b = _B()
    store = FactStore(bundle)

    # ---------------------------------------------------------------- 1 executive summary
    b.h(1, "1. Executive Summary")
    top = [i for i in bundle["insights"]][:6]
    fallback = ov["summary"] + (" The most important findings are: " + " ".join(f"({k}) {i['title'].rstrip('.')}." for k, i in enumerate(top[:4], 1)) if top else "")
    facts = [f.text for f in store.facts if f.topic in {"overview", "insight", "quality"}][:22]
    text, src = polish(provider, "Write a 120-180 word executive summary of this dataset for a data scientist: what it is, how clean it is, the 3-4 most important findings with their numbers, and the first thing to investigate.", facts, fallback, 450)
    rep.narrative_source = src
    b.p(text)
    b.p("**Key findings**")
    b.ul([f"**{i['severity']}** — {i['what'].split('. ')[0].rstrip('.')}." for i in top])
    if ov["filtered"]:
        b.callout("This report is based on a filtered view of the data: " + "; ".join(ov["filters"]) + f". It covers {n(ov['rows'])} of {n(ov['total_rows'])} rows.", "warn")
    if bundle["sampling"]["sampled"]:
        b.callout(f"Expensive steps ({', '.join(bundle['sampling']['tools_sampled']) or 'see Limitations'}) ran on a random sample of {n(bundle['sampling']['sample_size'])} rows.", "info")

    # ---------------------------------------------------------------- 2 overview
    b.h(1, "2. Dataset Overview")
    k = ov["kinds"]
    b.table(["Property", "Value"], [
        ["Rows × columns", f"{n(ov['rows'])} × {ov['columns']}"], ["Memory (analysis view)", f"{ov['memory_bytes'] / 1e6:.1f} MB"],
        ["Numeric / categorical / datetime", f"{k['numeric']} / {k['categorical']} / {k['datetime']}"],
        ["Identifier-like / free text / constant", f"{k['id']} / {k['text']} / {k['constant']}"],
        ["Missing cells", f"{n(ov['missing_cells'])} ({_pct(ov['missing_pct'])})"], ["Complete rows", _pct(ov["complete_rows_pct"])],
        ["Duplicate rows", f"{n(ov['duplicate_rows'])} ({_pct(ov['duplicate_pct'])})"],
        ["File", f"{ov['load'].get('filename', '')} · {ov['load'].get('encoding', '')} · delimiter {ov['load'].get('delimiter', ',')!r}"]])
    b.p(ov["summary"])
    roles: dict[str, list[str]] = {}
    for v in bundle["variables"]:
        roles.setdefault(v["role"].replace("_", " "), []).append(v["name"])
    b.table(["Inferred role", "Columns"], [[r, ", ".join(c[:12]) + (f" (+{len(c) - 12})" if len(c) > 12 else "")] for r, c in roles.items()], "How each column was typed (see Methodology: column type inference).")
    if ov["target_candidates"]:
        b.p("**Possible target variables:** " + "; ".join(f"'{t['column']}' ({t['reason'].replace('Possible target: ', '').rstrip('.')})" for t in ov["target_candidates"]) + ". These are guesses from names and structure; confirm with the data owner.")
    skipped = [s for s in plan["steps"] if not s["run"]]
    if skipped:
        b.p("**Analyses not run:** " + "; ".join(f"{s['label']} — {s['reason'].replace('Skipped. ', '')}" for s in skipped))
    for w in ov["load"].get("warnings", []):
        b.callout(w, "warn")

    # ---------------------------------------------------------------- 3 data quality
    b.h(1, "3. Data Quality Assessment")
    qs = q["summary"]
    sev = ", ".join(f"{v} {k.lower()}" for k, v in qs["issue_counts"].items() if v) or "no issues"
    b.p(f"{n(qs['missing_cells'])} of {n(qs['total_cells'])} cells ({_pct(qs['missing_pct'])}) are missing; {_pct(qs['complete_rows_pct'])} of rows are complete. {n(qs['duplicate_rows'])} rows are exact duplicates. The checks found {qs['n_issues']} issue(s): {sev}. No data was modified.")
    b.fig(F.missing_bar(q["missing_by_column"]), "Share of missing values by column (only columns with missing values).")
    b.table(["Severity", "Issue", "Columns"], [[i["severity"], i["title"], _cols(i["columns"], 3) or "dataset"] for i in q["issues"][:25]], "Detected issues, most severe first.")
    for i in [i for i in q["issues"] if i["severity"] in {"Critical", "High"}][:6]:
        b.h(3, f"{i['severity']}: {i['title']}")
        b.p(f"**What is wrong.** {i['what']}  \n**Why it matters.** {i['why']}  \n**What to investigate.** {i['investigate']}")
    if q["nullity_pairs"]:
        p0 = q["nullity_pairs"][0]
        b.p(f"Missingness is correlated between some columns (strongest: '{p0['a']}' and '{p0['b']}', r = {p0['corr']:.2f}), which suggests a shared cause rather than random gaps.")

    # ---------------------------------------------------------------- 4 variables
    b.h(1, "4. Variable Analysis")
    b.table(["Variable", "Role", "Unique", "Missing", "Examples"], [[v["name"], v["role"].replace("_", " ") + (f" ({v['semantic']})" if v.get("semantic") else ""), n(v["n_unique"]), _pct(v["missing_pct"]), ", ".join(str(e) for e in v["examples"][:3])] for v in bundle["variables"][:60]],
            "Inferred type, distinct values, missingness and example values." + (" Table truncated to the first 60 variables." if len(bundle["variables"]) > 60 else ""))
    notes = [f"'{v['name']}': {v['notes'][0]}" for v in bundle["variables"] if v["notes"]][:8]
    b.ul(notes)

    # ---------------------------------------------------------------- 5 numerical
    b.h(1, "5. Numerical Analysis")
    nm = (bundle.get("numeric") or {}).get("columns", {})
    if nm:
        b.table(["Variable", "n", "Mean", "Median", "Std", "Min", "Max", "Skew", "Kurt."], [[c, n(s["count"]), n(s["mean"]), n(s["median"]), n(s["std"]), n(s["min"]), n(s["max"]), n(s.get("skew")), n(s.get("kurtosis"))] for c, s in nm.items() if s.get("count")][:40],
                "Descriptive statistics for numeric variables (skewness and excess kurtosis).")
        notable = sorted([c for c, s in nm.items() if s.get("skew") is not None and ctx.schema[c].role == "numeric_continuous"], key=lambda c: -abs(nm[c]["skew"]))[:6]
        dists = []
        for c in notable:
            try:
                d = numeric.distribution(ctx, c, bins="auto", scale="log" if nm[c]["skew"] > 2 and nm[c]["min"] > 0 else "linear", max_values=10)
                dists.append(d)
            except Exception:
                pass
        b.fig(F.histograms(dists), "Distributions of the most skewed numeric variables, with mean and median marked.")
        for c in notable[:6]:
            s = nm[c]
            b.p(f"**{c}** is concentrated between {n(s['q1'])} and {n(s['q3'])} (median {n(s['median'])}, mean {n(s['mean'])}); the range is {n(s['min'])} to {n(s['max'])}. The distribution is {s.get('shape', 'n/a')} (skewness {n(s.get('skew'))}, excess kurtosis {n(s.get('kurtosis'))})."
                + (" Because the mean is pulled above the median by the right tail, the median is the better summary of a typical value." if s["skew"] and s["skew"] > 1 else ""))
    else:
        b.p("No numeric (non-identifier) variables were available.")

    # ---------------------------------------------------------------- 6 categorical
    b.h(1, "6. Categorical Analysis")
    cm = (bundle.get("categorical") or {}).get("columns", {})
    cm = {c: s for c, s in cm.items() if s.get("count")}
    if cm:
        b.table(["Variable", "Categories", "Most frequent", "Top share", "Balance (entropy)", "Rare (<1%)"], [[c, n(s["n_unique"]), s["top_value"], _pct(100 * s["top_share"]), f"{s['entropy_norm']:.2f}", n(s["rare_categories"])] for c, s in cm.items()][:40])
        sel = [{"column": c, "top": s["top"]} for c, s in list(cm.items()) if ctx.schema[c].role != "high_cardinality"][:6]
        b.fig(F.category_bars(sel), "Most frequent categories (share of non-missing rows).")
        for c, s in cm.items():
            if s["top_share"] >= 0.8 and s["n_unique"] > 2:
                b.p(f"**{c}** is dominated by '{s['top_value']}' ({_pct(100 * s['top_share'])}).")
            elif s["n_unique"] >= 10 and s["categories_for_80pct_share"] <= 0.2:
                b.p(f"In **{c}**, {n(s['categories_for_80pct'])} of {n(s['n_unique'])} categories account for 80% of rows, leaving a long tail of {n(s['rare_categories'])} rare categories.")
    else:
        b.p("No categorical variables were available.")

    # ---------------------------------------------------------------- 7 relationships
    b.h(1, "7. Relationship Analysis")
    rec = bundle.get("recommendations") or {}
    items = rec.get("items", [])
    if items:
        b.p("The planner ranked variable pairs by association strength instead of testing every combination" + (f"; pairs with possible target {_cols(rec['target_candidates'], 2)} are listed first." if rec.get("target_candidates") else "."))
        b.table(["Pair", "Type", "Metric", "Score", "Reading"], [[f"{i['x']} × {i['y']}", i["kind"].replace("_", "–"), i["metric"], f"{i['score']:.2f}", i["strength"]] for i in items])
        shown = 0
        for it in items:
            if shown >= 3:
                break
            try:
                d = relationships.relationship(ctx, it["x"], it["y"], max_points=2500)
            except Exception:
                continue
            b.fig(F.relationship_fig(d), f"{it['x']} vs {it['y']}.")
            if d.get("interpretation"):
                b.p(d["interpretation"])
            shown += 1
    else:
        b.p("No pair of variables reached the association thresholds used for recommendations.")

    # ---------------------------------------------------------------- 8 correlation
    b.h(1, "8. Correlation Findings")
    corr = bundle.get("correlation")
    if corr and corr.get("pairs"):
        b.fig(F.corr_heatmap(corr["columns"], corr["matrix"], corr["method"]), f"{corr['method'].capitalize()} correlation matrix ({len(corr['columns'])} variables; identifiers and constants excluded).")
        b.table(["Variable A", "Variable B", "r", "Strength", "n"], [[p["a"], p["b"], f"{p['r']:.2f}", f"{p['strength']} {p['direction']}", n(p["n"])] for p in corr["pairs"][:12]], "Strongest pairwise associations.")
        strong = [p for p in corr["pairs"] if abs(p["r"]) >= 0.7]
        b.p((f"{len(strong)} pair(s) have |r| ≥ 0.7. " if strong else "No pair reaches |r| ≥ 0.7. ") + corr["note"])
        vif = [v for v in corr.get("vif", []) if v["infinite"] or (v["vif"] or 0) >= 5][:5]
        if vif:
            b.p("Variance inflation factors indicate redundancy for " + ", ".join(f"'{v['column']}' ({'∞' if v['infinite'] else format(v['vif'], '.1f')})" for v in vif) + ".")
    else:
        b.p("Fewer than two correlatable numeric variables were available.")

    # ---------------------------------------------------------------- 9 outliers
    b.h(1, "9. Outlier Analysis")
    out = bundle.get("outliers")
    if out and out["columns"]:
        b.p(f"Outliers were detected per column with the IQR rule (Q1 − 1.5×IQR, Q3 + 1.5×IQR), the z-score (|z| > 3) and the modified z-score (|M| > 3.5). {n(out['total_outlier_values'])} values in {n(out['affected_rows'])} rows ({_pct(out['affected_rows_pct'])}) are outside the IQR fences. Each flagged value is labelled as potentially erroneous, legitimate extreme (long tail) or statistical outlier; the labels are heuristics, not verdicts.")
        b.fig(F.outlier_bars(out["columns"], out["order"]), "Share of values outside the IQR fences.")
        b.table(["Variable", "IQR", "%", "Extreme", "z > 3", "Mod. z", "Erroneous?", "Long tail", "Statistical"], [[c, n(o["iqr"]["count"]), _pct(o["iqr"]["pct"]), n(o["iqr"]["extreme"]), n(o["zscore"]["count"]), n(o["modified_z"]["count"]), n(o["classes"]["potentially_erroneous"]), n(o["classes"]["legitimate_extreme"]), n(o["classes"]["statistical_outlier"])] for c, o in ((c, out["columns"][c]) for c in out["order"][:20])])
    else:
        b.p("No continuous numeric columns were eligible for outlier detection.")

    # ---------------------------------------------------------------- 10 anomalies
    b.h(1, "10. Anomaly Findings")
    an = bundle.get("anomalies")
    if an and an.get("active"):
        c = an["counts"]
        b.p(f"Multivariate anomaly detection ran on {len(an['features'])} numeric features and {n(an['n_rows_scored'])} rows" + (" (a random sample)" if an["sampled"] else "") + f". Isolation Forest flagged {n(c['isolation_forest'])} records, Local Outlier Factor {n(c['lof'])} and Mahalanobis distance {n(c['mahalanobis'])}; {n(c['consensus'])} were flagged by at least two methods. Counts depend on the contamination setting ({an['config']['contamination']}) and are a ranking cut-off, not an error rate.")
        b.fig(F.anomaly_projection(an), "Flagged records in a two-component PCA projection.")
        b.table(["Row", "Flagged by", "Why (largest deviations)"], [[r["index"], ", ".join(r["flagged_by"]) or "—", "; ".join(f"{x['column']} {x['direction']} typical ({x['robust_z']} robust SD)" for x in r["reasons"][:2])] for r in an["rows"][:8]], "Highest-scoring anomalies and the features that deviate most.")
    else:
        b.p("Anomaly detection was not run. " + (an.get("reason", "") if an else ""))

    # ---------------------------------------------------------------- 11 time series
    ts = bundle.get("timeseries_default")
    if ts:
        b.h(1, "11. Time-Series Findings")
        b.fig(F.timeseries_fig(ts), f"{ts['freq'].capitalize()} {'record count' if not ts['metric'] else ts['agg'] + ' of ' + ts['metric']}, with a {ts['window']}-period rolling mean; red dots mark unusual spikes/drops.")
        tr = ts.get("trend")
        b.ul([
            f"Coverage: {ts['range']['start'][:10]} to {ts['range']['end'][:10]} in {n(ts['n_periods'])} {ts['freq']} periods; {n(ts['n_empty_periods'])} are empty ({_pct(ts['empty_pct'])})." + (f" Longest gap: {ts['gaps'][0]['periods']} period(s) from {ts['gaps'][0]['start'][:10]}." if ts["gaps"] else ""),
            (f"Trend: {tr['direction']} (Kendall τ = {tr['kendall_tau']:.2f}, p = {tr['p_value']:.3f}; {'statistically distinguishable from no trend' if tr['significant'] else 'not statistically significant'})." if tr else "Trend: too few periods to test."),
            (f"Seasonality: autocorrelation at lag {ts['seasonality']['lag']} is {ts['seasonality']['acf_at_lag']:.2f} (band ±{ts['seasonality']['threshold']:.2f}) — {'seasonal pattern indicated' if ts['seasonality']['indicated'] else 'no clear seasonal pattern'}." if ts["seasonality"].get("acf_at_lag") is not None else "Seasonality: not enough periods to test."),
            f"{ts['n_spikes']} period(s) deviate strongly from the rolling median" + (f"; the largest is a {ts['spikes'][0]['kind']} at {ts['spikes'][0]['x'][:10]}." if ts["spikes"] else ".")])

    # ---------------------------------------------------------------- 12 insights
    b.h(1, "12. Key Insights" if ts else "11. Key Insights")
    b.table(["Importance", "Finding", "Evidence"], [[i["severity"], i["title"], "; ".join(f"{e['label']}: {n(e['value']) if isinstance(e['value'], (int, float)) else e['value']}" for e in i["evidence"][:3])] for i in bundle["insights"][:30]], "All insights are generated from computed statistics.")

    # ---------------------------------------------------------------- next steps
    b.h(1, "13. Recommended Next Steps" if ts else "12. Recommended Next Steps")
    steps, seen = [], set()
    for i in bundle["insights"]:
        key = i["next"]
        if key in seen:
            continue
        seen.add(key)
        steps.append(f"**{i['title']}** — {i['next']}")
        if len(steps) >= 8:
            break
    b.ol(steps)

    # ---------------------------------------------------------------- limitations
    b.h(1, "14. Limitations" if ts else "13. Limitations")
    lim = ["All statistics describe this dataset only. Associations and correlations do not establish causal relationships.",
           "Outlier and anomaly labels are heuristics. Flagged values may be legitimate; none were removed or altered.",
           "Severity levels and thresholds (for example 5% / 20% / 50% missing, |r| ≥ 0.7, 1.5×IQR) are conventions, not universal rules.",
           "Missingness mechanisms (random vs. systematic) cannot be determined from the data alone; domain knowledge is needed.",
           "With large samples, tiny effects become statistically significant; effect sizes are reported alongside p-values."]
    if bundle["sampling"]["sampled"]:
        lim.append(f"Some steps ran on a random sample of {n(bundle['sampling']['sample_size'])} of {n(ov['rows'])} rows ({', '.join(bundle['sampling']['tools_sampled'])}).")
    if ov["filtered"]:
        lim.append("The report reflects a filtered subset and may not generalise to the full dataset.")
    if ov["load"].get("truncated"):
        lim.append("The file was truncated on load; results describe only the loaded rows.")
    lim.append("Narrative text is " + ("written by an LLM from the computed facts and verified so that every number appears in the results." if src == "llm" else "generated deterministically from the computed results (no LLM was used for this report)."))
    b.ul(lim)

    # ---------------------------------------------------------------- appendix
    used = {i.get("method") for i in q["issues"]} | {i.get("method") for i in bundle["insights"]} | {"iqr", "zscore", "modified_z", "skewness", "kurtosis", "pearson", "spearman", "dtype_inference", "sampling"}
    b.h(1, "Appendix: Methodology")
    for k_ in [k for k in METHODS if k in used]:
        m = METHODS[k_]
        b.p(f"**{m['title']}.** {m['body']}" + (f" Formula: {m['formula']}." if m["formula"] else ""))
    rep.blocks = b.blocks
    return rep
