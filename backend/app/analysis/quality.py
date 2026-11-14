"""Data-quality analysis. Detects and *reports* problems; never modifies the user's data."""
from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from app.analysis.context import AnalysisContext
from app.analysis.methodology import causes_for
from app.core.sanitize import display_value, safe_float
from app.ingestion.coercion import is_text

SEV_ORDER = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1, "Informational": 0}
PLACEHOLDER_TOKENS = {"?", "-", "--", "---", "unknown", "unk", "missing", "not available", "none", "nil", "undefined",
                      "tbd", "n.a.", "n.a", "#n/a", "null", "nan", "na", "n/a", "not specified", "unspecified", "."}
SENTINELS = [-1, -9, -99, -999, -9999, 99, 999, 9999, 99999, 0]
NONNEG_TOKENS = {"age", "price", "cost", "qty", "quantity", "count", "amount", "salary", "income", "revenue", "sales",
                 "height", "weight", "distance", "duration", "area", "size", "population", "views", "clicks", "length"}
DATE_NAME_TOKENS = {"date", "time", "timestamp", "datetime", "dt", "created", "updated", "at"}


def _tok(name: str) -> set[str]:
    return set(re.split(r"[^a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name).lower()))


def severity_for_missing(pct: float) -> str:
    if pct >= 80:
        return "Critical"
    if pct >= 50:
        return "High"
    if pct >= 20:
        return "Medium"
    if pct >= 5:
        return "Low"
    return "Informational"


def _issue(kind: str, severity: str, title: str, what: str, why: str, investigate: str,
           columns: list[str] | None = None, evidence: dict[str, Any] | None = None, method: str | None = None) -> dict[str, Any]:
    return {"id": f"{kind}:{','.join(columns or [])}", "type": kind, "severity": severity, "title": title, "what": what,
            "why": why, "causes": causes_for(kind), "investigate": investigate, "columns": columns or [], "evidence": evidence or {}, "method": method}


def _norm_label(v: str) -> str:
    return re.sub(r"[\s_\-./]+", " ", v.strip().lower())


def run(ctx: AnalysisContext) -> dict[str, Any]:
    df, raw, schema = ctx.df, ctx.raw, ctx.schema
    n, p = len(df), df.shape[1]
    issues: list[dict[str, Any]] = []
    per_col: dict[str, dict[str, Any]] = {c: {"column": c} for c in df.columns}

    # ---------------- load-level problems ----------------
    lr = ctx.load_report
    if lr.get("truncated"):
        issues.append(_issue("truncated", "High", "Dataset was truncated on load",
                             f"The file has more than {lr['max_rows']:,} rows; only the first {lr['max_rows']:,} were analysed.",
                             "Every statistic describes a prefix of the file, which may not be representative if the file is sorted.",
                             "Raise MAX_ROWS or analyse a random sample of the full file.", evidence={"rows_loaded": lr["max_rows"]}))
    if lr.get("bad_lines"):
        issues.append(_issue("malformed_rows", "Medium" if lr["bad_lines"] / max(n, 1) < 0.01 else "High", "Malformed rows were skipped",
                             f"{lr['bad_lines']:,} row(s) had an unexpected number of fields and were skipped while parsing.",
                             "Skipped rows are silently absent from every analysis and may be systematically different.",
                             "Inspect the source file around the skipped rows (unbalanced quotes, stray delimiters).",
                             evidence={"skipped_rows": lr["bad_lines"], "examples": lr.get("bad_line_examples", [])[:3]}))
    if not lr.get("has_header", True):
        issues.append(_issue("no_header", "Medium", "No header row detected",
                             "The first row looks like data, so columns were named col_1, col_2, …", "Variables cannot be interpreted without names.",
                             "Add a header row or rename the columns."))
    if lr.get("renamed_columns"):
        issues.append(_issue("column_names", "Informational", "Column names were normalised",
                             f"{len(lr['renamed_columns'])} column name(s) were blank or had padding.", "Names are used as identifiers in every view.",
                             "Fix the header in the source if the generated names are unclear.", evidence={"renamed": dict(list(lr["renamed_columns"].items())[:5])}))
    if p == 1:
        issues.append(_issue("single_column", "Medium", "The dataset has a single column",
                             "Only one variable is present.", "Relationships, correlations and multivariate anomaly detection need at least two usable columns.",
                             "Check that the delimiter was detected correctly.", evidence={"delimiter": lr.get("delimiter")}))
    if n < 30:
        issues.append(_issue("tiny_dataset", "High" if n < 10 else "Medium", "Very few rows",
                             f"The dataset has only {n} rows.", "Statistics from so few observations are unstable and tests have little power.",
                             "Collect more data before drawing conclusions.", evidence={"rows": n}))
    elif p > n:
        issues.append(_issue("wide_dataset", "Medium", "More columns than rows",
                             f"{p} columns but only {n:,} rows.", "High-dimensional data with few rows overfits easily and makes pairwise statistics noisy.",
                             "Consider selecting or aggregating variables before modelling.", evidence={"rows": n, "columns": p}))

    # ---------------- missing values ----------------
    miss_counts = raw.isna().sum()
    total_cells = n * p
    missing_cells = int(miss_counts.sum())
    for c in df.columns:
        m = int(miss_counts[c])
        pct = 100 * m / n if n else 0.0
        per_col[c].update({"missing": m, "missing_pct": pct})
        if m == 0:
            continue
        sev = severity_for_missing(pct)
        if schema[c].role == "empty":
            sev = "Critical"
        issues.append(_issue(
            "missing", sev, f"{pct:.1f}% of '{c}' is missing",
            f"{m:,} of {n:,} values in '{c}' are empty ({pct:.1f}%).",
            "Missing values reduce usable sample size and can bias results if the missingness is related to the value itself or to other variables.",
            "Find out whether the gaps are random, structural (not applicable) or an extraction problem; compare other variables between rows with and without a value.",
            [c], {"missing": m, "missing_pct": round(pct, 2), "rows": n}, "missingness"))

    # missingness matrix by row-position bins (scales to any n)
    with_missing = [c for c in df.columns if miss_counts[c] > 0]
    matrix = None
    if with_missing and n > 0:
        cols_m = sorted(with_missing, key=lambda c: -miss_counts[c])[:40]
        nb = min(60, n)
        bins = np.array_split(np.arange(n), nb)
        arr = raw[cols_m].isna().to_numpy()
        z = [[float(arr[b, j].mean()) for b in bins] for j in range(len(cols_m))]
        matrix = {"columns": cols_m, "bins": [{"start": int(b[0]), "end": int(b[-1])} for b in bins], "z": z, "n_bins": nb}
    # nullity correlation
    nullity_pairs: list[dict[str, Any]] = []
    if len(with_missing) >= 2:
        cand = sorted(with_missing, key=lambda c: -miss_counts[c])[:30]
        ind = raw[cand].isna().astype(float)
        ind = ind.loc[:, ind.std() > 0]
        if ind.shape[1] >= 2:
            cm = ind.corr().to_numpy()
            names = list(ind.columns)
            for i in range(len(names)):
                for j in range(i + 1, len(names)):
                    if abs(cm[i, j]) >= 0.6:
                        nullity_pairs.append({"a": names[i], "b": names[j], "corr": round(float(cm[i, j]), 3)})
            nullity_pairs.sort(key=lambda d: -abs(d["corr"]))
            if nullity_pairs:
                top = nullity_pairs[0]
                issues.append(_issue("missing_together", "Medium", "Columns are missing in the same rows",
                                     f"{len(nullity_pairs)} column pair(s) have strongly correlated missingness, for example '{top['a']}' and '{top['b']}' (r = {top['corr']:.2f}).",
                                     "Values missing together usually share a cause (a form section, a source system, a join), which makes simple imputation misleading.",
                                     "Trace what produces these columns together and whether the rows form a distinct subgroup.",
                                     [top["a"], top["b"]], {"pairs": nullity_pairs[:5]}, "nullity_correlation"))
    row_missing = raw.isna().sum(axis=1)
    complete_rows = int((row_missing == 0).sum())

    # ---------------- duplicates ----------------
    dup_mask = raw.duplicated(keep="first")
    n_dup = int(dup_mask.sum())
    dup_info: dict[str, Any] = {"duplicate_rows": n_dup, "duplicate_pct": 100 * n_dup / n if n else 0.0, "groups": []}
    if n_dup:
        full = raw.duplicated(keep=False)
        grp = raw[full].groupby(list(raw.columns), dropna=False).size().sort_values(ascending=False)
        top_groups = []
        for key, cnt in grp.head(5).items():
            key = key if isinstance(key, tuple) else (key,)
            top_groups.append({"count": int(cnt), "values": {c: display_value(v) for c, v in list(zip(raw.columns, key))[:6]}})
        dup_info["groups"] = top_groups
        dup_info["n_groups"] = int(len(grp))
        dup_info["max_group_size"] = int(grp.iloc[0])
        pct = dup_info["duplicate_pct"]
        sev = "High" if pct >= 10 else "Medium" if pct >= 1 else "Low"
        issues.append(_issue("duplicates", sev, f"{n_dup:,} duplicate rows ({pct:.1f}%)",
                             f"{n_dup:,} rows repeat an earlier row exactly, forming {len(grp):,} duplicate group(s); the largest group has {int(grp.iloc[0]):,} identical rows.",
                             "Duplicates double-count observations, inflate frequencies and can leak between train and test sets.",
                             "Decide whether repeats are legitimate (no key, repeated events) or an export/join artefact; check against any ID column.",
                             [], {"duplicate_rows": n_dup, "duplicate_pct": round(pct, 2), "groups": len(grp)}, "duplicates"))
    id_cols = schema.by_role("id")
    for c in id_cols:
        s = raw[c].dropna()
        d = int(s.duplicated().sum())
        if d and schema[c].unique_ratio >= 0.5:
            issues.append(_issue("duplicate_ids", "High", f"Identifier '{c}' contains duplicates",
                                 f"{d:,} value(s) of '{c}' occur more than once although it looks like a unique identifier.",
                                 "A key that is not unique indicates repeated records or a failed join and breaks record-level analysis.",
                                 "Check whether the repeated IDs have different contents (updates, versions) or identical rows.",
                                 [c], {"duplicate_ids": d, "unique_ratio": round(schema[c].unique_ratio, 4)}))

    # ---------------- per-column checks ----------------
    for c in df.columns:
        cs = schema[c]
        s_raw, s = raw[c], df[c]
        nn = s.dropna()
        pc = per_col[c]
        pc.update({"role": cs.role, "n_unique": cs.n_unique})
        if cs.role == "constant" and cs.n_unique == 1:
            issues.append(_issue("constant", "Medium", f"'{c}' is constant",
                                 f"Every non-missing value of '{c}' is {display_value(nn.iloc[0])!r}.",
                                 "A constant column carries no information and can break scalers and some models.",
                                 "Drop it for modelling, or check whether the export lost the real variation.", [c],
                                 {"value": display_value(nn.iloc[0])}, "near_constant"))
        elif len(nn) >= 20 and cs.role not in {"id", "datetime", "empty", "constant"}:
            vc = nn.value_counts()
            top_share = float(vc.iloc[0] / len(nn))
            pc["top_share"] = top_share
            if top_share >= 0.99:
                issues.append(_issue("near_constant", "Low", f"'{c}' is almost constant",
                                     f"{top_share:.1%} of non-missing values in '{c}' equal {display_value(vc.index[0])!r}.",
                                     "Near-constant columns have very little variance to explain or predict.",
                                     "Check whether the rare values are real or errors; consider dropping the column.", [c],
                                     {"top_value": display_value(vc.index[0]), "top_share": round(top_share, 4)}, "near_constant"))

        if is_text(s_raw):
            st = s_raw.dropna().astype(str)
            if len(st):
                ws_only = int((st.str.strip() == "").sum())
                padded = int(((st != st.str.strip()) & (st.str.strip() != "")).sum())
                if ws_only:
                    issues.append(_issue("whitespace_only", "Medium" if ws_only / n > 0.01 else "Low", f"'{c}' has blank (whitespace-only) values",
                                         f"{ws_only:,} value(s) in '{c}' contain only spaces and are not counted as missing.",
                                         "These are hidden missing values: they appear as an extra category and skew missingness counts.",
                                         "Treat them as missing after confirming with the data owner.", [c], {"blank_values": ws_only}, "missingness"))
                if padded:
                    issues.append(_issue("whitespace_padding", "Low", f"'{c}' has leading/trailing spaces",
                                         f"{padded:,} value(s) in '{c}' have spaces at the start or end.",
                                         "'A' and 'A ' are different categories to a computer, silently splitting groups.",
                                         "Strip whitespace before grouping or joining.", [c], {"padded_values": padded,
                                         "examples": [display_value(v) for v in st[st != st.str.strip()].head(3)]}))
                low = st.str.strip().str.lower()
                ph = low[low.isin(PLACEHOLDER_TOKENS)]
                if len(ph) and cs.role != "id":
                    top = ph.value_counts()
                    issues.append(_issue("placeholder_tokens", "Medium" if len(ph) / n > 0.01 else "Low", f"'{c}' contains placeholder tokens",
                                         f"{len(ph):,} value(s) in '{c}' are placeholders such as {', '.join(repr(v) for v in top.index[:3])} that usually mean 'missing'.",
                                         "Placeholders are counted as real categories or break numeric parsing, hiding the true level of missingness.",
                                         "Confirm their meaning and recode them as missing.", [c], {"tokens": {str(k): int(v) for k, v in top.head(5).items()}, "count": int(len(ph))}, "sentinel"))
                # inconsistent categorical labels
                if cs.role in {"categorical", "high_cardinality"} and cs.n_unique <= 2000:
                    groups: dict[str, list[str]] = {}
                    for v in st.unique():
                        groups.setdefault(_norm_label(v), []).append(v)
                    bad = {k: v for k, v in groups.items() if len(v) > 1}
                    if bad:
                        ex = [sorted(v)[:4] for v in list(bad.values())[:3]]
                        issues.append(_issue("inconsistent_labels", "Medium", f"'{c}' has inconsistent category labels",
                                             f"{len(bad)} label group(s) differ only by case, spacing or punctuation, for example {' / '.join(repr(v) for v in ex[0])}.",
                                             "The same real-world category is split into several, distorting counts, group comparisons and encodings.",
                                             "Standardise the spellings (case, whitespace, punctuation) and re-check the category counts.",
                                             [c], {"groups": len(bad), "examples": ex}))

        co = ctx.coercions.get(c, {})
        if co.get("mixed"):
            issues.append(_issue("mixed_types", "High" if co["numeric_share"] > 0.3 else "Medium", f"'{c}' mixes numbers and text",
                                 f"{co['numeric_share']:.0%} of '{c}' parses as numbers while the rest is text such as {', '.join(repr(v) for v in co.get('text_examples', [])[:4])}.",
                                 "A column with mixed types cannot be treated as numeric or categorical without losing information, and is often a data-entry or merge error.",
                                 "Identify the non-numeric entries, decide whether they are codes for missing/special cases, and split or clean the column.",
                                 [c], {"numeric_share": round(co["numeric_share"], 3), "text_examples": co.get("text_examples", [])[:5]}, "dtype_inference"))
        if co.get("to") == "numeric" and co.get("failures"):
            issues.append(_issue("numeric_parse_failures", "Medium", f"'{c}' has values that could not be parsed as numbers",
                                 f"'{c}' is numeric in {co['parse_rate']:.1%} of entries; {co['failures']:,} value(s) such as {', '.join(repr(v) for v in co['failure_examples'][:4])} became missing in the analysis view.",
                                 "Unparseable entries are excluded from all numeric statistics.", "Inspect these entries in the source.",
                                 [c], {"failures": co["failures"], "examples": co["failure_examples"][:5]}, "dtype_inference"))
        if co.get("to") == "numeric" and co.get("formatted"):
            issues.append(_issue("formatted_numeric", "Low", f"'{c}' stores numbers as formatted text",
                                 f"'{c}' contains currency symbols, percent signs or thousands separators and was parsed as numeric for analysis.",
                                 "Formatted numbers break arithmetic in other tools and may hide mixed currencies or units.",
                                 "Confirm that every value uses the same currency/unit.", [c], {}, "dtype_inference"))
        if co.get("to") == "datetime":
            if co.get("failures"):
                issues.append(_issue("date_parse_failures", "Medium", f"'{c}' has unparseable dates",
                                     f"{co['failures']:,} value(s) in '{c}' look like text but could not be read as dates, for example {', '.join(repr(v) for v in co['failure_examples'][:3])}.",
                                     "Rows with unreadable dates drop out of every time-based analysis.", "Check for mixed formats or typos.",
                                     [c], {"failures": co["failures"], "examples": co["failure_examples"][:5]}, "dtype_inference"))
            if co.get("ambiguous"):
                issues.append(_issue("ambiguous_dates", "Medium", f"'{c}' has ambiguous day/month order",
                                     f"No value in '{c}' has a day above 12, so DD/MM and MM/DD cannot be told apart.",
                                     "A wrong assumption silently swaps days and months and corrupts every time-series result.",
                                     "Confirm the date format with the data owner.", [c], {"checked": co.get("n_checked")}, "dtype_inference"))
            if co.get("mixed_order"):
                issues.append(_issue("mixed_date_order", "High", f"'{c}' mixes date formats",
                                     f"Some values in '{c}' have the day first and others the month first.", "Parsing is guaranteed to be wrong for part of the column.",
                                     "Standardise the date format at the source.", [c], {}, "dtype_inference"))
        elif co.get("failed_to_parse"):
            issues.append(_issue("date_parse_failures", "Medium", f"'{c}' looks like dates but could not be parsed",
                                 f"Only {co['parse_rate']:.0%} of '{c}' parsed as dates (for example {', '.join(repr(v) for v in co['failure_examples'][:3])}).",
                                 "The column is left as text and excluded from time-series analysis.", "Check the date format.", [c], {}, "dtype_inference"))
        elif is_text(s_raw) and _tok(c) & DATE_NAME_TOKENS and cs.role != "datetime" and len(nn) and "date" in c.lower():
            issues.append(_issue("date_not_parsed", "Low", f"'{c}' is named like a date but is not a datetime",
                                 f"'{c}' was left as {cs.role} text.", "Time analysis will not be offered for this column.", "Check the format of the values.", [c]))

        if cs.role == "datetime" and len(nn):
            lo, hi = nn.min(), nn.max()
            pc.update({"min": str(lo), "max": str(hi)})
            if lo.year < 1900 or hi > pd.Timestamp.now() + pd.Timedelta(days=366):
                issues.append(_issue("date_range", "Medium", f"'{c}' has implausible dates",
                                     f"Dates in '{c}' range from {lo.date()} to {hi.date()}.",
                                     "Dates before 1900 or far in the future are often default values (1900-01-01, 9999-12-31) or typos.",
                                     "Inspect the earliest and latest records.", [c], {"min": str(lo), "max": str(hi)}))

        if cs.is_numeric or cs.role in {"binary"}:
            sn = pd.to_numeric(s, errors="coerce")
            vals = sn.to_numpy(dtype=float)
            n_inf = int(np.isinf(vals).sum())
            if n_inf:
                issues.append(_issue("infinite", "High", f"'{c}' contains infinite values",
                                     f"{n_inf:,} value(s) in '{c}' are ±infinity (typically from a division by zero).",
                                     "Infinite values make means, variances and correlations undefined or infinite.",
                                     "Find the computation that produced them.", [c], {"infinite": n_inf}))
            fin = sn[np.isfinite(sn)]
            if len(fin) >= 20 and cs.role != "binary":
                toks = _tok(c)
                neg = int((fin < 0).sum())
                if toks & NONNEG_TOKENS and neg:
                    issues.append(_issue("invalid_range", "High" if neg / len(fin) > 0.01 else "Medium", f"'{c}' has negative values",
                                         f"{neg:,} value(s) in '{c}' are negative ({neg / len(fin):.1%}) although the name suggests a non-negative quantity (min {fin.min():g}).",
                                         "Negative values for quantities that cannot be negative indicate entry errors, refunds/reversals or sentinels.",
                                         "Inspect these rows and confirm whether negatives are meaningful.", [c], {"negative": neg, "min": float(fin.min())}))
                if "age" in toks and (fin > 120).any():
                    k = int((fin > 120).sum())
                    issues.append(_issue("invalid_range", "High", f"'{c}' has ages above 120",
                                         f"{k:,} value(s) exceed 120 (max {fin.max():g}).", "Ages above 120 are physically implausible.", "Check for unit or entry errors.", [c], {"count": k, "max": float(fin.max())}))
                if toks & {"percent", "pct", "percentage"} and ((fin > 100).any() or (fin < 0).any()):
                    k = int(((fin > 100) | (fin < 0)).sum())
                    issues.append(_issue("invalid_range", "Medium", f"'{c}' has values outside 0–100",
                                         f"{k:,} value(s) lie outside 0–100.", "Percentages outside 0–100 are usually errors or proportions mixed with percents.", "Check scale.", [c], {"count": k}))
                vc = fin.value_counts()
                for sv in SENTINELS:
                    if sv in vc.index and vc[sv] / len(fin) >= 0.01 and (sv != 0 or False):
                        share = vc[sv] / len(fin)
                        far = abs(sv) >= 9 and (fin.quantile(0.99) < abs(sv) * 0.5 or sv < 0)
                        if far or share >= 0.05:
                            issues.append(_issue("sentinel_values", "Medium", f"'{c}' may contain a sentinel value ({sv:g})",
                                                 f"{int(vc[sv]):,} values ({share:.1%}) of '{c}' equal {sv:g}, a common code for 'not recorded', and sit far from the rest of the distribution." if far
                                                 else f"{share:.1%} of '{c}' equal {sv:g}, a common placeholder.",
                                                 "Sentinels treated as real measurements distort means, variances and correlations.",
                                                 "Check the data dictionary; recode as missing if it is a placeholder.", [c],
                                                 {"value": sv, "count": int(vc[sv]), "share": round(float(share), 4)}, "sentinel"))
                            break

        if cs.role in {"high_cardinality", "id"} and cs.role == "high_cardinality":
            issues.append(_issue("high_cardinality", "Low", f"'{c}' has very high cardinality",
                                 f"'{c}' has {cs.n_unique:,} distinct values ({cs.unique_ratio:.0%} of non-null rows).",
                                 "High-cardinality categories give sparse groups and explode under one-hot encoding.",
                                 "Group rare levels, use target/frequency encoding, or confirm it is an identifier.", [c],
                                 {"unique": cs.n_unique, "unique_ratio": round(cs.unique_ratio, 4)}, "cardinality"))

    sev_counts: dict[str, int] = {k: 0 for k in SEV_ORDER}
    for i in issues:
        sev_counts[i["severity"]] += 1
    issues.sort(key=lambda i: (-SEV_ORDER[i["severity"]], i["title"]))

    miss_table = sorted(
        ({"column": c, "missing": int(miss_counts[c]), "missing_pct": 100 * float(miss_counts[c]) / n if n else 0.0} for c in df.columns),
        key=lambda d: -d["missing"])
    problem_cols: dict[str, dict[str, Any]] = {}
    for i in issues:
        for c in i["columns"]:
            e = problem_cols.setdefault(c, {"column": c, "issues": 0, "worst": "Informational", "types": []})
            e["issues"] += 1
            e["types"].append(i["type"])
            if SEV_ORDER[i["severity"]] > SEV_ORDER[e["worst"]]:
                e["worst"] = i["severity"]
    return {
        "summary": {
            "rows": n, "columns": p, "total_cells": total_cells, "missing_cells": missing_cells,
            "missing_pct": 100 * missing_cells / total_cells if total_cells else 0.0,
            "columns_with_missing": len(with_missing), "complete_rows": complete_rows,
            "complete_rows_pct": 100 * complete_rows / n if n else 0.0,
            "duplicate_rows": n_dup, "duplicate_pct": dup_info["duplicate_pct"], "issue_counts": sev_counts, "n_issues": len(issues),
        },
        "issues": issues,
        "missing_by_column": miss_table,
        "missing_matrix": matrix,
        "nullity_pairs": nullity_pairs[:15],
        "duplicates": dup_info,
        "problem_columns": sorted(problem_cols.values(), key=lambda e: (-SEV_ORDER[e["worst"]], -e["issues"])),
        "per_column": list(per_col.values()),
    }
