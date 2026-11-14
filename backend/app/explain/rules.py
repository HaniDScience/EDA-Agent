"""Deterministic, data-driven explanations, one function per page.

Every sentence is assembled from values in the computed bundle (or from engine-written strings in it). Wording follows
the evidence: "is associated with", "tends to", "is consistent with"; never "causes". Pages return None when they do not
apply (for example Time Series without a datetime column).
"""
from __future__ import annotations

from typing import Any, Callable

from app.explain.writer import Explanation, Writer, f, frac_pct, i, join, names, p_text, pct, q

Bundle = dict[str, Any]
Meta = dict[str, Any]

SEVERITY_ORDER = ["Critical", "High", "Medium", "Low", "Informational"]
SUSPICIOUS_TYPES = {"invalid_range", "sentinel_values", "inconsistent_labels", "whitespace_padding", "mixed_types", "duplicate_ids", "constant", "near_constant"}


def _num(b: Bundle) -> dict[str, Any]:
    return (b.get("numeric") or {}).get("columns", {}) or {}


def _cat(b: Bundle) -> dict[str, Any]:
    return (b.get("categorical") or {}).get("columns", {}) or {}


def _scope_note(b: Bundle) -> str | None:
    """Filters and sampling change what every number refers to, so the explanation says so."""
    ov, parts = b["overview"], []
    if ov.get("filtered"):
        parts.append(f"These figures describe the filtered view ({i(ov['rows'])} of {i(ov['total_rows'])} rows), not the whole file")
    s = b.get("sampling") or {}
    if s.get("sampled"):
        parts.append(f"the heaviest steps ran on a random sample of {i(s['sample_size'])} rows")
    return ("; ".join(parts) + ".").capitalize() if parts else None


def _issues(b: Bundle, *types: str) -> list[dict[str, Any]]:
    return [x for x in (b.get("quality") or {}).get("issues", []) if not types or x["type"] in types]


# --------------------------------------------------------------------------------------------- overview
def overview(b: Bundle, m: Meta) -> Explanation:
    w, ov = Writer("overview"), b["overview"]
    k = ov["kinds"]
    kinds = [f"{k[key]} {label}" for key, label in [("numeric", "numeric"), ("categorical", "categorical"), ("datetime", "datetime"), ("id", "identifier-like"), ("text", "free-text"), ("constant", "constant or empty")] if k.get(key)]
    w.p(f"The dataset has {i(ov['rows'])} rows and {ov['columns']} columns ({join(kinds)}).")
    w.ev("Rows", ov["rows"]); w.ev("Columns", ov["columns"])

    if not ov["missing_cells"]:
        w.p("No cells are missing, so every analysis can use all of the records without filling gaps.")
    else:
        top = ov.get("top_missing", [])[:2]
        gaps = join([f"{q(t['column'])} ({pct(t['missing_pct'])})" for t in top])
        w.p(f"{pct(ov['missing_pct'])} of all cells ({i(ov['missing_cells'])}) are missing, spread over {ov['columns_with_missing']} column(s); the largest gaps are in {gaps}. "
            f"{pct(ov['complete_rows_pct'])} of rows are fully complete.")
        w.ev("Missing cells", ov["missing_cells"]); w.ev("Complete rows", pct(ov["complete_rows_pct"]))
    if not ov["duplicate_rows"]:
        w.p("There are no exact duplicate rows.")
    else:
        w.p(f"{i(ov['duplicate_rows'])} rows ({pct(ov['duplicate_pct'])}) are exact copies of an earlier row, which can give some records extra weight in averages and models.")
        w.ev("Duplicate rows", ov["duplicate_rows"])

    ins = b.get("insights") or []
    if ins:
        w.p("The most important findings so far: " + "; ".join(x["title"].rstrip(".") for x in ins[:2]) + ".")
    tc = ov.get("target_candidates") or []
    if tc:
        w.p(f"{q(tc[0]['column'])} looks like a possible target variable ({tc[0]['role'].replace('_', ' ')}). Relationships with it are described as associations in this dataset, not as cause and effect.")
    skipped = [s for s in (b.get("plan") or {}).get("steps", []) if not s.get("run")]
    if skipped:
        w.p("Some analyses were skipped because the data did not support them: " + "; ".join(f"{s['label']} ({s['reason'].replace('Skipped. ', '').rstrip('.')})" for s in skipped) + ".")

    counts = (b["quality"]["summary"] or {}).get("issue_counts", {})
    serious = counts.get("Critical", 0) + counts.get("High", 0)
    n_issues = b["quality"]["summary"]["n_issues"]
    if serious:
        first = next((x for x in _issues(b) if x["severity"] in {"Critical", "High"}), None)
        w.take(f"{serious} high-priority data-quality issue(s) need review before drawing conclusions" + (f", starting with: {first['title'].rstrip('.')}." if first else "."))
        w.derive(serious)
    elif n_issues:
        w.take(f"No serious problems were found, but {n_issues} smaller point(s) are worth a look on the Data Quality page.")
    else:
        w.take("No data-quality problems were detected, so the analysis can use all records as they are.")
    if not ov["missing_cells"] and not ov["duplicate_rows"] and not serious:
        w.care("A structurally complete dataset is not necessarily an accurate one: these checks cannot tell whether the measurements themselves are right, and none of the patterns found here establish cause and effect.")
    else:
        w.care("Missing or repeated records can bias averages and relationships, and the patterns found here describe associations in this dataset, not cause and effect." + (" " + _scope_note(b) if _scope_note(b) else ""))
    return w.x


# --------------------------------------------------------------------------------------------- variables
def variables(b: Bundle, m: Meta) -> Explanation:
    w, ov, vs = Writer("variables"), b["overview"], b["variables"]
    k = ov["kinds"]
    w.p(f"Each column is typed by what its values mean, not only by how they are stored: {k['numeric']} numeric (measurements), {k['categorical']} categorical (labels or groups)"
        + (f", {k['datetime']} datetime (dates and times)" if k.get("datetime") else "") + ".")
    ids = [v for v in vs if v["role"] == "id"]
    for v in ids[:2]:
        w.p(f"{q(v['name'])} has {i(v['n_unique'])} distinct values across {i(ov['rows'])} rows, so it looks like an identifier. Identifiers label records rather than measure anything, which is why they are left out of correlations and outlier checks and should not be used as predictive features.")
        w.ev("Distinct values", v["n_unique"], v["name"])
    consts = [v["name"] for v in vs if v["role"] in {"constant", "empty"}]
    if consts:
        w.p(f"{names(consts)} {'is' if len(consts) == 1 else 'are'} constant or empty, so {'it carries' if len(consts) == 1 else 'they carry'} no information for comparing records.")
    hc = [v["name"] for v in vs if v["role"] in {"high_cardinality", "text"}]
    if hc:
        w.p(f"{names(hc)} {'has' if len(hc) == 1 else 'have'} too many distinct values to treat as a category, so {'it is' if len(hc) == 1 else 'they are'} handled as free text or a key.")
    sem = [v for v in vs if v.get("semantic")][:3]
    if sem:
        w.p("Some columns were recognised by name and content: " + join([f"{q(v['name'])} as a {v['semantic']}" for v in sem]) + ".")
    disc = [v for v in vs if v["role"] == "numeric_discrete"][:2]
    if disc:
        w.p(join([f"{q(v['name'])} is a count-like number with {v['n_unique']} distinct values" for v in disc]) + ", so it is summarised as a number but behaves partly like a category.")
    tc = ov.get("target_candidates") or []
    if tc:
        w.p("Possible targets: " + "; ".join(f"{q(t['column'])} ({t['reason'].replace('Possible target: ', '').rstrip('.')})" for t in tc[:3]) + ". These are guesses from names and structure.")
    set_aside = bool(ids or consts or hc)
    w.take("Identifier-like, constant and free-text columns were set aside, so the other pages work with the remaining measurable columns." if set_aside
           else "Every column is usable for analysis; none was set aside as an identifier, constant or free text.")
    w.care("Types are inferred from names and values, so check them against the data dictionary: a numeric-looking code such as a zip code or an account number is a label, not a quantity."
           + (" A guessed target may not be the outcome you care about." if tc else ""))
    return w.x


# --------------------------------------------------------------------------------------------- data quality
def quality(b: Bundle, m: Meta) -> Explanation:
    w, q_ = Writer("quality"), b["quality"]
    s = q_["summary"]
    sev = join([f"{v} {k.lower()}" for k, v in s["issue_counts"].items() if v])
    if s["n_issues"]:
        w.p(f"The checks found {s['n_issues']} issue(s): {sev}. They are ranked so the ones most likely to change your conclusions come first.")
    else:
        w.p("The checks found no issues.")
    if not s["missing_cells"]:
        w.p(f"No values are missing across {i(s['total_cells'])} cells, so completeness is not a limitation here.")
    else:
        miss = [x for x in q_["missing_by_column"] if x["missing"]][:3]
        w.p(f"{pct(s['missing_pct'])} of cells ({i(s['missing_cells'])}) are missing; {pct(s['complete_rows_pct'])} of rows are complete. The largest gaps: " + join([f"{q(x['column'])} ({pct(x['missing_pct'])})" for x in miss]) + ".")
        w.ev("Missing cells", s["missing_cells"]); w.ev("Complete rows", pct(s["complete_rows_pct"]))
    if s["duplicate_rows"]:
        w.p(f"{i(s['duplicate_rows'])} rows ({pct(s['duplicate_pct'])}) duplicate an earlier row exactly.")
    sus = [x for x in q_["issues"] if x["type"] in SUSPICIOUS_TYPES][:4]
    if sus:
        w.p("Suspicious patterns: " + " ".join(f"{x['what'].rstrip('.')}." for x in sus[:3]))
    pairs = q_.get("nullity_pairs") or []
    if pairs:
        p0 = pairs[0]
        w.p(f"Values are missing together in {q(p0['a'])} and {q(p0['b'])} (correlation of missingness {f(p0['corr'], 2)}), which suggests the gaps share a source rather than being random.")
    top = next(iter(q_["issues"]), None)
    if top and top["severity"] in {"Critical", "High", "Medium"}:
        w.take(f"Start with: {top['title'].rstrip('.')}. {top['investigate']}")
    elif not s["n_issues"]:
        w.take("The data is clean on every check run here, so quality is unlikely to be a major limitation for the analyses on the other pages.")
    else:
        w.take("Only minor issues were found; they are unlikely to change the main conclusions but are worth tidying.")
    w.care("These checks flag values that look suspicious by rule. Only someone who knows how the data was collected can say whether a flagged value is an error or a real observation, and no data was changed.")
    return w.x


# --------------------------------------------------------------------------------------------- distributions
def distributions(b: Bundle, m: Meta) -> Explanation | None:
    w, num = Writer("distributions"), _num(b)
    if not num:
        return None
    cols = list(num.items())
    right = sorted([(c, v) for c, v in cols if (v.get("skew") or 0) >= 1], key=lambda t: -t[1]["skew"])
    left = sorted([(c, v) for c, v in cols if (v.get("skew") or 0) <= -1], key=lambda t: t[1]["skew"])
    sym = [(c, v) for c, v in cols if v.get("skew") is not None and abs(v["skew"]) < 0.5]
    focus = m.get("focus", {}).get("column")
    if focus in num:
        v = num[focus]
        gap = abs(v["mean"] - v["median"]) / abs(v["median"]) if v.get("median") else 0
        rel = "close to" if gap < 0.1 else ("above" if v["mean"] > v["median"] else "below")
        w.p(f"For {q(focus)}, the mean ({f(v['mean'])}) is {rel} the median ({f(v['median'])}); the shape is described as {v['shape']} (skewness {f(v['skew'], 2)}, excess kurtosis {f(v['kurtosis'], 2)}).")
        w.ev("Skewness", v["skew"], focus); w.ev("Mean", v["mean"], focus); w.ev("Median", v["median"], focus)
    if right:
        w.p("Right-skewed (most values are low, with a long tail of high ones): " + join([f"{q(c)} (skewness {f(v['skew'], 2)})" for c, v in right[:3]]) + ".")
        for c, v in right[:3]:
            w.ev("Skewness", v["skew"], c)
    if left:
        w.p("Left-skewed (most values are high, with a tail of low ones): " + join([f"{q(c)} (skewness {f(v['skew'], 2)})" for c, v in left[:3]]) + ".")
    if sym:
        w.p("Roughly symmetric: " + join([f"{q(c)} (skewness {f(v['skew'], 2)})" for c, v in sym[:3]]) + ", so their mean and median tell a similar story.")
    multi = [c for c, v in cols if (v.get("n_modes") or 1) > 1]
    if multi:
        w.p(f"{names(multi)} {'shows' if len(multi) == 1 else 'show'} more than one peak, which is consistent with a mix of different groups in the same column.")
    zero = [(c, v) for c, v in cols if (v.get("zeros_pct") or 0) >= 20]
    if zero:
        w.p("A large share of exact zeros: " + join([f"{q(c)} ({pct(v['zeros_pct'])})" for c, v in zero[:3]]) + ".")
    heavy = [(c, v) for c, v in cols if (v.get("kurtosis") or 0) >= 7 and (c, v) not in right]
    if heavy:
        c, v = heavy[0]
        w.p(f"{q(c)} has heavy tails (excess kurtosis {f(v['kurtosis'], 1)}): extreme values are more common than a bell curve would predict.")
    if right or left:
        c = (right or left)[0][0]
        w.take(f"{q(c)} is far from symmetric, so its median describes a typical value better than its mean, and a log scale or another transformation may help before modelling.")
    else:
        w.take("The distributions are close to symmetric, so means and standard deviations summarise them well.")
    bad = [x for x in _issues(b, "invalid_range") if x["columns"] and x["columns"][0] in num]
    extra = f" The values flagged in {names([x['columns'][0] for x in bad])} break plausibility rules and can distort that shape." if bad else ""
    w.care("A histogram's shape depends on how wide the bins are, and skewness and kurtosis are sensitive to a handful of extreme values (see the Outliers page), so read them as a description of this sample." + extra)
    return w.x


# --------------------------------------------------------------------------------------------- numerical
def numerical(b: Bundle, m: Meta) -> Explanation | None:
    w, num = Writer("numerical"), _num(b)
    if not num:
        return None
    cols = list(num.items())
    cv = sorted([(c, v) for c, v in cols if v.get("cv") is not None], key=lambda t: -t[1]["cv"])
    if cv:
        hi, lo = cv[0], cv[-1]
        w.p(f"Relative to its average, {q(hi[0])} varies the most (coefficient of variation {f(hi[1]['cv'], 2)}) and {q(lo[0])} the least ({f(lo[1]['cv'], 2)}).")
        w.ev("Coefficient of variation", hi[1]["cv"], hi[0]); w.ev("Coefficient of variation", lo[1]["cv"], lo[0])
    for c, v in cols[:3]:
        w.p(f"{q(c)}: typical value (median) {f(v['median'])}, middle half of values between {f(v['q1'])} and {f(v['q3'])}, full range {f(v['min'])} to {f(v['max'])}.")
    gaps = sorted([(c, v) for c, v in cols if v.get("median") and abs(v["mean"] - v["median"]) / abs(v["median"]) >= 0.15], key=lambda t: -abs(t[1]["mean"] - t[1]["median"]) / abs(t[1]["median"]))
    if gaps:
        c, v = gaps[0]
        w.p(f"For {q(c)} the mean ({f(v['mean'])}) and median ({f(v['median'])}) differ noticeably, a sign that a few large or small values pull the average.")
    miss = sorted([(c, v) for c, v in cols if v.get("missing")], key=lambda t: -t[1]["missing"])
    if miss:
        w.p("Missing values: " + join([f"{q(c)} ({i(v['missing'])})" for c, v in miss[:3]]) + "; each summary uses only the values that are present.")
    scales = [(c, abs(v["median"])) for c, v in cols if v.get("median")]
    if len(scales) >= 2:
        big, small = max(scales, key=lambda t: t[1]), min(scales, key=lambda t: t[1])
        w.take(f"The variables sit on very different scales (the typical {q(big[0])} is {f(big[1])}, the typical {q(small[0])} is {f(small[1])}), so compare their spread with the coefficient of variation, or standardise them, rather than comparing raw standard deviations.")
    elif cv:
        w.take(f"{q(cv[0][0])} is the most variable column relative to its size.")
    else:
        w.take("The numeric columns are summarised above; use the median and quartiles for a typical value.")
    neg = [c for c, v in cols if v.get("cv") is None and (v.get("min") or 0) < 0]
    w.care("Means and standard deviations are pulled by extreme values in skewed columns, so lean on medians and quartiles there."
           + (f" The coefficient of variation is only meaningful for non-negative measurements, so it is not shown for {names(neg)}." if neg else ""))
    return w.x


# --------------------------------------------------------------------------------------------- categorical
def categorical(b: Bundle, m: Meta) -> Explanation | None:
    w, cat = Writer("categorical"), _cat(b)
    if not cat:
        return None
    cols = list(cat.items())
    focus = m.get("focus", {}).get("column")
    if focus in cat:
        v = cat[focus]
        w.p(f"For {q(focus)}: {v['n_unique']} categories; the most common, {q(v['top_value'])}, covers {frac_pct(v['top_share'])} of the rows, and {v['categories_for_80pct']} categor{'y' if v['categories_for_80pct'] == 1 else 'ies'} together cover 80% of them.")
        w.ev("Top category share", frac_pct(v["top_share"]), focus)
    dom = sorted([(c, v) for c, v in cols if v["top_share"] >= 0.5 and v["n_unique"] > 2], key=lambda t: -t[1]["top_share"])
    if dom:
        w.p("Dominated by one category: " + join([f"{q(c)} ({q(v['top_value'])}, {frac_pct(v['top_share'])})" for c, v in dom[:3]]) + ".")
    tc = set((b.get("overview") or {}).get("target_candidates", []) and [t["column"] for t in b["overview"]["target_candidates"]])
    for c, v in cols:
        if c in tc and v["n_unique"] == 2 and len(v.get("top", [])) == 2:
            a, o = v["top"][0], v["top"][1]
            w.p(f"{q(c)} splits into {q(a['value'])} ({pct(a['pct'])}) and {q(o['value'])} ({pct(o['pct'])}), " + ("a clear imbalance: a model that always guesses the majority class would already look accurate." if o["pct"] < 20 else "a fairly balanced split."))
            w.ev("Class share", pct(o["pct"]), c)
            break
    imb = sorted([(c, v) for c, v in cols if (v.get("imbalance_ratio") or 0) >= 5], key=lambda t: -t[1]["imbalance_ratio"])
    if imb:
        c, v = imb[0]
        w.p(f"The spread between common and rare categories is widest in {q(c)}: the most common value is about {f(v['imbalance_ratio'], 1)} times as frequent as the rarest.")
    rare = [(c, v) for c, v in cols if v.get("rare_categories")]
    if rare:
        w.p("Rare categories: " + join([f"{q(c)} has {v['rare_categories']} covering only {frac_pct(v['rare_share'])} of rows" for c, v in rare[:3]]) + "; they are easy to over-read and often worth grouping.")
    cardinal = join([f"{q(c)} ({v['n_unique']})" for c, v in cols[:4]])
    w.p(f"Number of distinct categories: {cardinal}.")
    labels = _issues(b, "inconsistent_labels")
    if labels:
        w.p("Some labels are spelled inconsistently: " + " ".join(f"{x['what'].rstrip('.')}." for x in labels[:2]) + " Counts for those columns are therefore split across variants.")
    if dom:
        c, v = dom[0]
        w.take(f"{q(c)} is dominated by {q(v['top_value'])} ({frac_pct(v['top_share'])} of rows), so results for the smaller groups rest on fewer records.")
    elif imb:
        w.take(f"Category sizes are uneven, most of all in {q(imb[0][0])}, so compare groups by percentage and keep their sizes in mind.")
    else:
        w.take("The categories are reasonably evenly sized, so group comparisons are not dominated by one label.")
    w.care("Percentages for small categories are unstable, and inconsistent spellings or whitespace can split one real category into several. Clean the labels before comparing groups." + (f" {_scope_note(b)}" if _scope_note(b) else ""))
    return w.x


# --------------------------------------------------------------------------------------------- relationships
def relationships(b: Bundle, m: Meta) -> Explanation | None:
    w = Writer("relationships")
    rec = b.get("recommendations") or {}
    items = rec.get("items") or []
    det = m.get("detail")
    fx = m.get("focus", {})
    if det:
        w.p(det.get("interpretation"))
        if det.get("slope_text"):
            w.p(det["slope_text"])
        tests = det.get("tests") or {}
        if tests.get("eta_squared") is not None:
            w.p(f"Group membership accounts for about {frac_pct(tests['eta_squared'])} of the variation in {q(det.get('numeric'))} (an effect size described as {tests.get('eta_label')}).")
            w.ev("Eta squared", tests["eta_squared"], det.get("numeric"))
        groups = det.get("groups") or []
        if det.get("kind") == "cat_num" and len(groups) >= 2:
            gs = sorted(groups, key=lambda g: g["mean"])
            w.p(f"Average {q(det['numeric'])} is lowest for {q(gs[0]['group'])} ({f(gs[0]['mean'])}, n = {i(gs[0]['count'])}) and highest for {q(gs[-1]['group'])} ({f(gs[-1]['mean'])}, n = {i(gs[-1]['count'])}).")
    if items:
        lead = items[0]
        if not det:
            w.p(f"The planner compared {rec.get('n_candidates', len(items))} candidate pair(s) and ranked the most informative first. The strongest is {q(lead['x'])} with {q(lead['y'])}: a {lead['strength']} association ({lead['metric']} = {f(lead['score'], 2)}).")
        for it in items[1:3]:
            w.p(f"Next: {q(it['x'])} with {q(it['y'])}, a {it['strength']} association ({it['metric']} = {f(it['score'], 2)}).")
        for it in items[:2]:
            d = (b.get("relationship_details") or {}).get(f"{it['x']}|{it['y']}")
            if d and d.get("kind") == "cat_num" and len(d.get("groups") or []) >= 2 and not det:
                gs = sorted(d["groups"], key=lambda g: g["mean"])
                w.p(f"In the data, average {q(d['numeric'])} is {f(gs[0]['mean'])} for {q(gs[0]['group'])} and {f(gs[-1]['mean'])} for {q(gs[-1]['group'])} (grouped by {q(d['category'])}).")
                break
        w.ev(f"{lead['metric']}", lead["score"], f"{lead['x']} × {lead['y']}")
        w.take(f"{q(lead['x'])} and {q(lead['y'])} have the clearest association" + (", and it involves a possible target variable" if lead.get("involves_target") else "") + ". Treat it as a starting point for investigation, not a finding about cause and effect.")
    elif not det:
        return Explanation("relationships", ["No pair of variables reached the association thresholds used for recommendations, so no relationship stands out in this data."],
                           "No strong pairwise relationship was found.", "A weak overall pattern does not rule out relationships that involve more than two variables or that are not monotonic.")
    else:
        w.take("This pair is explained above.")
    w.care("An association means the two variables move together in this dataset; it does not show cause and effect, because a third factor or the way the data was collected may explain it. "
           "With thousands of rows, even a tiny difference can be statistically significant, so read the effect size alongside the p-value." + (f" {_scope_note(b)}" if _scope_note(b) else ""))
    return w.x


# --------------------------------------------------------------------------------------------- correlations
def correlations(b: Bundle, m: Meta) -> Explanation | None:
    w, c = Writer("correlations"), b.get("correlation")
    if not c or not c.get("pairs"):
        return None
    pairs = sorted(c["pairs"], key=lambda p: -abs(p["r"]))
    top = pairs[0]

    def move(p: dict[str, Any]) -> str:
        return f"{q(p['b'])} tends to {'rise' if p['r'] > 0 else 'fall'} as {q(p['a'])} rises"
    w.p(f"The strongest association is between {q(top['a'])} and {q(top['b'])}: r = {f(top['r'], 2)}, a {top['strength']} {top['direction']} relationship (Spearman ρ = {f(top['spearman'], 2)}, n = {i(top['n'])}). In practice, {move(top)}.")
    w.ev("Pearson r", top["r"], f"{top['a']} × {top['b']}"); w.ev("Spearman ρ", top["spearman"], f"{top['a']} × {top['b']}")
    for p in pairs[1:3]:
        if abs(p["r"]) >= 0.1:
            w.p(f"{q(p['a'])} and {q(p['b'])}: r = {f(p['r'], 2)} ({p['strength']}, {p['direction']}).")
    weakish = abs(pairs[1]["r"]) < 0.1 if len(pairs) > 1 else True
    if weakish:
        w.p("Every other pair is close to zero, so the remaining variables are largely unrelated in a straight-line sense.")
    gap = [p for p in pairs if p.get("gap_flag")][:2]
    if gap:
        w.p("Pearson and Spearman disagree noticeably for " + join([f"{q(p['a'])} and {q(p['b'])} (r = {f(p['r'], 2)}, ρ = {f(p['spearman'], 2)})" for p in gap]) + ", which is consistent with a curved relationship or a few extreme values driving the result.")
    vif = [v for v in c.get("vif") or [] if v.get("infinite") or (v.get("vif") or 0) >= 5]
    if vif:
        v = vif[0]
        w.p(f"{q(v['column'])} is largely predictable from the other numeric variables (variance inflation factor {'infinite' if v.get('infinite') else f(v['vif'], 1)}), so it adds little independent information to a linear model.")
    ex = c.get("excluded") or []
    if ex:
        w.p(f"{names([e['column'] for e in ex], 3)} {'was' if len(ex) == 1 else 'were'} left out on purpose ({ex[0]['reason'].split(':')[0].lower()}).")
    w.take(f"{q(top['a'])} and {q(top['b'])} are the pair to look at first (r = {f(top['r'], 2)}); the rest of the matrix is weak by comparison." if not weakish
           else f"The strongest correlation is only r = {f(top['r'], 2)}, so no pair of numeric variables is strongly related.")
    w.care("Correlation measures how closely two variables move together, and says nothing about cause and effect. A strong value can arise because one column is computed from the other, because both follow a third factor, or by coincidence, and a low value does not rule out a curved relationship."
           + (f" {_scope_note(b)}" if _scope_note(b) else ""))
    return w.x


# --------------------------------------------------------------------------------------------- outliers
def outliers(b: Bundle, m: Meta) -> Explanation | None:
    w, o = Writer("outliers"), b.get("outliers")
    if not o or not o.get("columns"):
        return Explanation("outliers", ["No continuous numeric columns were eligible for outlier detection."], "Outlier checks did not apply to this data.",
                           "Categorical, identifier and very low-variation columns are not checked with these methods.") if o is not None else None
    cols = o["columns"]
    w.p(f"An outlier is a value far from the bulk of its column. {i(o['total_outlier_values'])} values fall outside the IQR fences, touching {i(o['affected_rows'])} rows ({pct(o['affected_rows_pct'])} of the data).")
    w.ev("Rows affected", o["affected_rows"]); w.ev("Outlier values (IQR)", o["total_outlier_values"])
    ranked = sorted(cols.items(), key=lambda t: -(t[1]["iqr"]["pct"]))
    w.p("Most outliers by share: " + join([f"{q(c)} ({pct(d['iqr']['pct'])})" for c, d in ranked[:3]]) + ".")
    err = [(c, d["classes"].get("potentially_erroneous", 0)) for c, d in cols.items() if d["classes"].get("potentially_erroneous")]
    if err:
        w.p("Some values break plausibility rules (impossible range or sentinel-like codes) and may be data errors: " + join([f"{q(c)} ({n})" for c, n in err]) + ". These deserve checking against the source.")
    leg = sorted([(c, d["classes"].get("legitimate_extreme", 0), d.get("skew") or 0) for c, d in cols.items() if d["classes"].get("legitimate_extreme")], key=lambda t: -t[1])
    if leg:
        c, n, sk = leg[0]
        w.p(f"In {q(c)}, {i(n)} outlying values form a smooth long tail (skewness {f(sk, 1)}), which looks like a legitimate extreme of a skewed measurement rather than a mistake.")
    if o.get("rows_flagged_in_multiple_columns"):
        w.p(f"{i(o['rows_flagged_in_multiple_columns'])} rows are outliers in more than one column, which makes them the most unusual records overall.")
    foc = m.get("focus", {}).get("column")
    if foc in cols:
        d = cols[foc]
        w.p(f"For {q(foc)}: the IQR rule flags {i(d['iqr']['count'])} values ({pct(d['iqr']['pct'])}), the z-score rule {i(d['zscore']['count'])} and the modified z-score {i(d['modified_z']['count'])}; the rules differ because they measure distance from the centre in different ways.")
    if err:
        w.take(f"Check the implausible values in {names([c for c, _ in err])} first; the other outliers look like ordinary extremes.")
    else:
        w.take("The outliers found look like ordinary extremes rather than impossible values, but each is worth a quick look before modelling.")
    w.care("An outlier is unusual, not necessarily wrong. Deleting values just because a rule flags them can discard real, important cases (the highest spenders, the rare failures) and bias results; decide case by case, and consider robust methods instead of removal.")
    return w.x


# --------------------------------------------------------------------------------------------- anomalies
def anomalies(b: Bundle, m: Meta) -> Explanation | None:
    w, a = Writer("anomalies"), b.get("anomalies")
    if a is None:  # the planner skipped the tool and recorded why
        step = next((s for s in (b.get("plan") or {}).get("steps", []) if s.get("tool") == "anomalies" and not s.get("run")), None)
        if step is None:
            return None
        a = {"active": False, "reason": step["reason"].replace("Skipped. ", "")}
    if not a.get("active"):
        return Explanation("anomalies", [f"Anomaly detection was not run: {a.get('reason', 'the data does not meet its requirements').rstrip('.')}. It looks for unusual combinations of several numeric values at once, so it needs enough rows and numeric features to learn what is normal."],
                           "No records were flagged because the method did not apply to this dataset.", "Single-column outliers are still covered on the Outliers page.")
    c, pc = a["counts"], a["pct"]
    cont = (a.get("config") or {}).get("contamination")
    w.p(f"An anomaly is a record whose combination of values is unusual compared with the rest, even if no single value is extreme. Across {i(a['n_rows_scored'])} records, Isolation Forest flagged {i(c['isolation_forest'])} ({pct(pc['isolation_forest'])}), Local Outlier Factor {i(c['lof'])} and Mahalanobis distance {i(c['mahalanobis'])}.")
    w.ev("Isolation Forest", c["isolation_forest"]); w.ev("LOF", c["lof"]); w.ev("Mahalanobis", c["mahalanobis"])
    w.p(f"The methods disagree on purpose: they define 'unusual' differently (isolated, locally sparse, or far from the centre). {i(c['any'])} records were flagged by at least one method, but only {i(c['consensus'])} ({pct(pc['consensus'])}) by two or more.")
    w.ev("Flagged by 2+ methods", c["consensus"])
    if cont:
        w.p(f"The detectors were set to flag about {pct(100 * cont)} of records, so the counts are a ranking cut-off rather than a measured error rate.")
    w.take(f"Start with the {i(c['consensus'])} records flagged by several methods: they are the most consistently unusual." if c["consensus"]
           else "No record was flagged by more than one method, so there is no strong consensus about which records are unusual.")
    w.care("An anomaly is a record worth investigating, not proof of an error: it may be a rare but genuine case. Each flagged record needs a look at its own values (the table shows why it was flagged) before any decision to keep, fix or remove it.")
    return w.x


# --------------------------------------------------------------------------------------------- time series
def timeseries(b: Bundle, m: Meta) -> Explanation | None:
    ts, d = b.get("timeseries"), b.get("timeseries_default")
    if not ts or not ts.get("active") or not d:
        return None
    w = Writer("timeseries")
    col = next((c for c in ts["columns"] if c["column"] == d["date_column"]), None) or ts["columns"][0]
    w.p(f"{q(d['date_column'])} spans {str(col['min'])[:10]} to {str(col['max'])[:10]} ({i(col['span_days'])} days). Aggregated {d['freq']}, that gives {i(d['n_periods'])} periods"
        + (f", {i(d['n_empty_periods'])} of them empty ({pct(d['empty_pct'])})." if d["n_empty_periods"] else ", none of them empty."))
    tr = d.get("trend")
    if tr:
        if tr["significant"]:
            w.p(f"There is a statistically detectable {tr['direction']} trend (Kendall τ = {f(tr['kendall_tau'], 2)}, {p_text(tr['p_value'])}), with the fitted line changing by {pct(tr['relative_change_pct'], 0)} over the period.")
        else:
            w.p(f"No reliable trend is detected (Kendall τ = {f(tr['kendall_tau'], 2)}, {p_text(tr['p_value'])}); the fitted line changes by {pct(tr['relative_change_pct'], 0)} across the period, but that cannot be told apart from random variation.")
        w.ev("Kendall tau", tr["kendall_tau"]); w.ev("p-value", tr["p_value"])
    se = d.get("seasonality") or {}
    if se.get("acf_at_lag") is not None:
        w.p(f"Seasonality {'is indicated' if se['indicated'] else 'is not detected'}: the autocorrelation at lag {se['lag']} is {f(se['acf_at_lag'], 2)} against a significance band of ±{f(se['threshold'], 2)}.")
    if d["n_spikes"]:
        first = d["spikes"][0]
        w.p(f"{d['n_spikes']} period(s) stand out as unusually high or low, for example {str(first['x'])[:10]} ({first['kind']}, value {f(first['y'])}).")
    w.take(("The series shows a " + tr["direction"] + " trend that is statistically distinguishable from noise." if tr and tr["significant"] else "The series is roughly flat over time apart from short-term swings.")
           + (" Look at the unusual periods first." if d["n_spikes"] else ""))
    w.care("A trend or seasonal pattern is a description of this window, not a forecast, and a short series or a change in how the data was collected can mimic either. Empty periods may mean no activity or simply missing data.")
    return w.x


# --------------------------------------------------------------------------------------------- insights
def insights(b: Bundle, m: Meta) -> Explanation | None:
    w, ins = Writer("insights"), b.get("insights") or []
    if not ins:
        return Explanation("insights", ["The rules found nothing notable enough to report."], "No findings were raised.", "That does not guarantee the data is free of problems; explore the other pages directly.")
    sev = [(s, sum(1 for x in ins if x["severity"] == s)) for s in SEVERITY_ORDER]
    sev = [(s, n) for s, n in sev if n]
    w.p(f"{len(ins)} finding(s) were generated from the computed results: " + join([f"{n} {s.lower()}" for s, n in sev]) + ". Each lists what was found, the evidence, why it matters and what to check next.")
    w.derive(len(ins), *[n for _, n in sev])
    for x in ins[:3]:
        w.p(f"{x['title'].rstrip('.')}. {x['what'].rstrip('.')}.")
    top = ins[0]
    w.take(f"Begin with the {top['severity'].lower()}-importance finding: {top['title'].rstrip('.')}." if top["severity"] in {"Critical", "High"} else "No finding is urgent; use the list as a checklist of what the data shows.")
    w.care("Findings come from fixed rules applied to computed statistics, so they are a good starting list rather than an exhaustive review, and the ones about relationships describe associations, not cause and effect." + (f" {_scope_note(b)}" if _scope_note(b) else ""))
    return w.x


# --------------------------------------------------------------------------------------------- AI analyst
def analyst(b: Bundle, m: Meta) -> Explanation:
    w, ov = Writer("analyst"), b["overview"]
    n = int(m.get("n_facts") or 0)
    ai = m.get("ai") or {}
    top = max((b.get("correlation") or {}).get("pairs", []), key=lambda p: abs(p["r"]), default=None)
    lead = (f"The assistant answers from {n} facts that were computed about this dataset (counts, quality issues, distributions, relationships, outliers). "
            if n else "The assistant answers from the facts computed about this dataset. ")
    w.p(lead + f"Figures such as {i(ov['rows'])} rows" + (f" or r = {f(top['r'], 2)} between {q(top['a'])} and {q(top['b'])}" if top else "")
        + " come straight from the statistical engine, and each answer cites the facts it used.")
    w.derive(n)
    if ai.get("enabled"):
        w.p(f"Wording is written by {ai.get('provider')}. Every number in a written answer is checked against the computed facts, and if one cannot be matched the answer is replaced by a rule-based one.")
    else:
        w.p("No language model is configured, so answers are assembled by rules from the same computed facts; they are plainer but equally grounded.")
    w.p("Computed findings are numbers and flags from the analysis. Interpretations are the explanations around them, and they stay cautious: associations are never presented as cause and effect. Uncertainty comes from the data itself: sample size, missing values, filters and anything the analysis could not measure.")
    w.take("Treat answers as a guided reading of the results already on these pages, not as new analysis.")
    w.care("The assistant cannot run new statistics or see anything outside the computed results, and it cannot tell you why something happened. Ask about columns by name for the most specific answers." + (f" {_scope_note(b)}" if _scope_note(b) else ""))
    return w.x


# --------------------------------------------------------------------------------------------- report
def report(b: Bundle, m: Meta) -> Explanation:
    w, ov = Writer("report"), b["overview"]
    has_ts = bool(b.get("timeseries_default"))
    n_sections = 11 + (1 if has_ts else 0)
    w.p(f"The report is a written record of this analysis: {n_sections} sections, from an executive summary through data quality, variables, distributions, relationships, correlations, outliers and anomalies"
        + (", time series" if has_ts else "") + ", to a methodology appendix. It covers " + (f"the filtered view ({i(ov['rows'])} of {i(ov['total_rows'])} rows)" if ov["filtered"] else f"all {i(ov['rows'])} rows") + f" and {len(b.get('insights') or [])} findings.")
    w.derive(n_sections, len(b.get("insights") or []))
    w.p("PDF is best for sharing, HTML keeps the charts crisp and self-contained, and the Markdown download includes the figures as separate image files for editing.")
    w.take("Read the executive summary first, then the data-quality section, because its issues limit how far the later results can be trusted.")
    w.care("The report is a snapshot of the current filters and sample settings. Every number in it is computed by the analysis engine; the wording is descriptive, and relationships are associations rather than evidence of cause and effect." + (f" {_scope_note(b)}" if _scope_note(b) else ""))
    return w.x


RULES: dict[str, Callable[[Bundle, Meta], Explanation | None]] = {
    "overview": overview, "variables": variables, "quality": quality, "distributions": distributions, "numerical": numerical,
    "categorical": categorical, "relationships": relationships, "correlations": correlations, "outliers": outliers, "anomalies": anomalies,
    "timeseries": timeseries, "insights": insights, "analyst": analyst, "report": report,
}
