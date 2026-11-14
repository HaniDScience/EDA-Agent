"""Fact store: flattens the structured EDA bundle into short, number-bearing, citable statements."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

PAGE_LABEL = {"overview": "Overview", "quality": "Data Quality", "variables": "Variables", "distributions": "Distributions",
              "relationships": "Relationships", "correlations": "Correlations", "categorical": "Categorical", "numerical": "Numerical",
              "outliers": "Outliers", "anomalies": "Anomalies", "timeseries": "Time Series", "insights": "Insights"}


def n(v: Any, nd: int = 4) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, int):
        return f"{v:,}"
    a = abs(v)
    if a >= 1000:
        return f"{v:,.0f}"
    if a >= 1:
        return f"{v:,.{min(nd, 3)}g}" if a < 100 else f"{v:,.1f}"
    return f"{v:.3g}"


@dataclass
class Fact:
    id: str
    topic: str
    text: str
    columns: list[str] = field(default_factory=list)
    page: str = "overview"
    severity: str | None = None
    weight: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "topic": self.topic, "text": self.text, "columns": self.columns, "page": self.page, "severity": self.severity}


class FactStore:
    def __init__(self, bundle: dict[str, Any]):
        self.facts: list[Fact] = []
        self.by_id: dict[str, Fact] = {}
        self._build(bundle)

    def _add(self, topic: str, text: str, columns: list[str] | None = None, page: str = "overview", severity: str | None = None, weight: float = 0.0) -> Fact:
        f = Fact(f"F{len(self.facts) + 1}", topic, text, columns or [], page, severity, weight)
        self.facts.append(f)
        self.by_id[f.id] = f
        return f

    def _build(self, b: dict[str, Any]) -> None:
        ov = b["overview"]
        self._add("overview", ov["summary"], [], "overview", weight=100)
        k = ov["kinds"]
        self._add("overview", f"Dataset '{ov['name']}': {n(ov['rows'])} rows, {ov['columns']} columns; {k['numeric']} numeric, {k['categorical']} categorical, {k['datetime']} datetime, "
                  f"{k['id']} identifier-like, {k['text']} free-text, {k['constant']} constant/empty. Memory {ov['memory_bytes'] / 1e6:.1f} MB.", [], "overview", weight=90)
        if ov.get("filtered"):
            self._add("overview", f"The analysis is based on a filtered view ({n(ov['rows'])} of {n(ov['total_rows'])} rows): " + "; ".join(ov["filters"]) + ".", [], "overview", weight=95)
        for t in ov.get("target_candidates", []):
            self._add("target", f"'{t['column']}' is a possible target variable. {t['reason']}", [t["column"]], "overview", weight=60)
        for s in b["plan"]["steps"]:
            if not s["run"]:
                self._add("plan", f"The analysis step '{s['label']}' was skipped: {s['reason']}", [], "overview", weight=20)
        # variables
        num = (b.get("numeric") or {}).get("columns", {})
        for v in b["variables"]:
            c = v["name"]
            base = f"'{c}' is a {v['role'].replace('_', ' ')} variable with {n(v['n_unique'])} distinct values and {v['missing_pct']:.1f}% missing"
            if v.get("semantic"):
                base += f" (looks like: {v['semantic']})"
            self._add("variable", base + ".", [c], "variables", weight=10)
            st = num.get(c)
            if st and st.get("count"):
                s = (f"'{c}' (numeric, n = {n(st['count'])}): mean {n(st['mean'])}, median {n(st['median'])}, standard deviation {n(st['std'])}, minimum {n(st['min'])}, "
                     f"maximum {n(st['max'])}, Q1 {n(st['q1'])}, Q3 {n(st['q3'])}, IQR {n(st['iqr'])}, skewness {n(st.get('skew'))}, excess kurtosis {n(st.get('kurtosis'))}")
                if st.get("cv") is not None:
                    s += f", coefficient of variation {n(st['cv'])}"
                s += f". Shape: {st.get('shape', 'n/a')}."
                if st.get("shapiro_p") is not None:
                    s += f" Shapiro-Wilk p {'< 0.001' if st['shapiro_p'] < 0.001 else '= ' + format(st['shapiro_p'], '.3f')} (n = {n(st['normality_n'])})."
                self._add("distribution", s, [c], "numerical", weight=30)
        cat = (b.get("categorical") or {}).get("columns", {})
        for c, st in cat.items():
            if not st.get("count"):
                continue
            top = ", ".join(f"{t['value']} ({t['pct']:.1f}%)" for t in st["top"][:5])
            s = (f"'{c}' (categorical, n = {n(st['count'])}, {n(st['n_unique'])} categories): most frequent {top}. Top category share {st['top_share'] * 100:.1f}%, "
                 f"normalised entropy {st['entropy_norm']:.2f}, {n(st['rare_categories'])} rare categories (<1%).")
            self._add("distribution", s, [c], "categorical", weight=30)
        # quality
        q = b["quality"]
        qs = q["summary"]
        self._add("quality", f"Data quality summary: {n(qs['missing_cells'])} of {n(qs['total_cells'])} cells missing ({qs['missing_pct']:.1f}%); {qs['complete_rows_pct']:.1f}% of rows are complete; "
                  f"{n(qs['duplicate_rows'])} duplicate rows ({qs['duplicate_pct']:.1f}%); issues by severity: " + ", ".join(f"{k} {v}" for k, v in qs["issue_counts"].items() if v) + ".", [], "quality", weight=80)
        sev_w = {"Critical": 70, "High": 60, "Medium": 40, "Low": 20, "Informational": 5}
        for i in q["issues"]:
            self._add("quality", f"[{i['severity']}] {i['title']}. {i['what']} Why it matters: {i['why']}", i["columns"], "quality", i["severity"], sev_w[i["severity"]])
        # correlations
        corr = b.get("correlation") or {}
        for p in corr.get("pairs", [])[:15]:
            self._add("correlation", f"{corr['method'].capitalize()} correlation between '{p['a']}' and '{p['b']}' is {p['r']:.3f} ({p['strength']} {p['direction']}, n = {n(p['n'])})."
                      + (f" Pearson {p['pearson']:.3f}, Spearman {p['spearman']:.3f}." if p.get("pearson") is not None else ""), [p["a"], p["b"]], "correlations", weight=35 + 30 * abs(p["r"]))
        for v in corr.get("vif", [])[:5]:
            self._add("correlation", f"Variance inflation factor of '{v['column']}' is {'infinite' if v['infinite'] else n(v['vif'])}.", [v["column"]], "correlations", weight=15)
        rec = b.get("recommendations") or {}
        for it in rec.get("items", [])[:10]:
            self._add("relationship", f"Recommended relationship: '{it['x']}' vs '{it['y']}' — {it['reason']}" + (" (involves a possible target)" if it.get("involves_target") else ""), [it["x"], it["y"]], "relationships", weight=40 + 40 * it["score"] + (20 if it.get("involves_target") else 0))
        for key, d in (b.get("relationship_details") or {}).items():
            if d.get("interpretation"):
                self._add("relationship", d["interpretation"], [d.get("x", ""), d.get("y", "")], "relationships", weight=30)
        # outliers
        out = b.get("outliers") or {}
        for c, o in out.get("columns", {}).items():
            cl = o["classes"]
            self._add("outliers", f"Outliers in '{c}' (n = {n(o['n'])}): IQR rule flags {n(o['iqr']['count'])} ({o['iqr']['pct']:.1f}%), {n(o['iqr']['extreme'])} beyond 3×IQR; z-score flags {n(o['zscore']['count'])}; "
                      f"modified z-score flags {n(o['modified_z']['count'])}. Fences [{n(o['fences']['lower'])}, {n(o['fences']['upper'])}]. Of the IQR outliers, {cl['potentially_erroneous']} look potentially erroneous, "
                      f"{cl['legitimate_extreme']} look like a legitimate long tail and {cl['statistical_outlier']} are plain statistical outliers.", [c], "outliers", weight=25 + o["iqr"]["pct"])
        an = b.get("anomalies") or {}
        if an.get("active"):
            c = an["counts"]
            self._add("anomalies", f"Anomaly detection on {len(an['features'])} numeric features ({n(an['n_rows_scored'])} rows scored, contamination {an['config']['contamination']}): Isolation Forest flagged {n(c['isolation_forest'])}, "
                      f"LOF {n(c['lof'])}, Mahalanobis {n(c['mahalanobis'])}; {n(c['consensus'])} flagged by at least two methods.", an["features"], "anomalies", weight=40)
        elif an:
            self._add("anomalies", f"Anomaly detection was not run: {an.get('reason', '')}", [], "anomalies", weight=10)
        ts = b.get("timeseries_default")
        if ts:
            tr = ts.get("trend") or {}
            s = (f"Time series of {'record count' if not ts['metric'] else ts['agg'] + ' of ' + ts['metric']} by '{ts['date_column']}' ({ts['freq']}, {n(ts['n_periods'])} periods, {ts['range']['start'][:10]} to {ts['range']['end'][:10]}): "
                 f"{n(ts['n_empty_periods'])} empty periods, {ts['n_spikes']} unusual spikes/drops.")
            if tr:
                s += f" Trend {tr['direction']} (Kendall τ {tr['kendall_tau']:.2f}, p {tr['p_value']:.3f}, {'significant' if tr['significant'] else 'not significant'})."
            sea = ts["seasonality"]
            if sea.get("acf_at_lag") is not None:
                s += f" Autocorrelation at seasonal lag {sea['lag']} is {sea['acf_at_lag']:.2f} ({'seasonality indicated' if sea['indicated'] else 'no clear seasonality'})."
            self._add("timeseries", s, [ts["date_column"]], "timeseries", weight=35)
        # insights (highest weight)
        w = {"Critical": 95, "High": 85, "Medium": 65, "Low": 45, "Informational": 25}
        for i in b["insights"]:
            ev = "; ".join(f"{e['label']} = {n(e['value']) if isinstance(e['value'], (int, float)) else e['value']}" for e in i["evidence"][:6])
            self._add("insight", f"[{i['severity']}] {i['title']}. {i['what']} Evidence: {ev}. Next: {i['next']}", i["columns"], i["page"], i["severity"], w[i["severity"]])

    # ------------------------------------------------------------------ retrieval
    TOPIC_WORDS = {
        "quality": r"quality|missing|null|duplicate|problem|issue|clean|wrong|error|invalid|suspicious|dirty|inconsisten",
        "correlation": r"correlat|related|relationship|associat|predict|depend|linked|connection|collinear|feature",
        "outliers": r"outlier|extreme|unusual value",
        "anomalies": r"anomal|isolation|weird|strange",
        "timeseries": r"time|trend|season|date|over time|spike|gap",
        "distribution": r"distribut|skew|histogram|normal|spread|shape|mean|median|variance|std",
        "insight": r"important|finding|insight|first|priorit|investigate|summar|key|biggest|main",
        "overview": r"summar|overview|dataset|describe|about",
        "target": r"target|predict|label|outcome|model",
    }

    def mentioned_columns(self, question: str, columns: list[str]) -> list[str]:
        q = question.lower()
        hits = [c for c in columns if re.search(r"(?<![a-z0-9_])" + re.escape(c.lower()) + r"(?![a-z0-9_])", q)]
        if not hits:  # tolerate spaces instead of underscores
            hits = [c for c in columns if c.lower().replace("_", " ") in q]
        return hits

    def retrieve(self, question: str, columns: list[str], k: int = 28) -> list[Fact]:
        q = question.lower()
        mentioned = set(self.mentioned_columns(question, columns))
        topics = {t for t, pat in self.TOPIC_WORDS.items() if re.search(pat, q)}
        scored: list[tuple[float, Fact]] = []
        for f in self.facts:
            s = f.weight / 10
            if mentioned & set(f.columns):
                s += 40
            if f.topic in topics:
                s += 18
            if f.topic == "insight":
                s += 6
            if f.topic == "overview":
                s += 4
            scored.append((s, f))
        scored.sort(key=lambda t: -t[0])
        return [f for _, f in scored[:k]]
