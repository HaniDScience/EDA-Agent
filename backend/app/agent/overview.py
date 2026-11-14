"""Dataset overview + per-variable summary table + grounded textual summary."""
from __future__ import annotations

from typing import Any

import numpy as np

from app.analysis.context import AnalysisContext
from app.core.sanitize import safe_float


def cardinality_label(cs) -> str:
    if cs.n_unique <= 1:
        return "constant"
    if cs.unique_ratio >= 0.98 and cs.n >= 20:
        return "unique"
    if cs.n_unique <= 10:
        return "low"
    if cs.n_unique <= 50:
        return "medium"
    return "high"


def variables_table(ctx: AnalysisContext, num: dict[str, Any], cat: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for c, cs in ctx.schema.columns.items():
        r: dict[str, Any] = {"name": c, "role": cs.role, "kind": cs.kind, "semantic": cs.semantic, "dtype": cs.dtype,
                             "n_unique": cs.n_unique, "unique_ratio": cs.unique_ratio, "missing": cs.n_missing, "missing_pct": cs.missing_pct,
                             "examples": cs.examples, "cardinality": cardinality_label(cs), "notes": cs.notes,
                             "target_hint": cs.target_reason or None}
        st = num.get("columns", {}).get(c)
        if st and st.get("count"):
            r.update({k: st.get(k) for k in ["min", "max", "mean", "median", "std", "q1", "q3", "skew", "kurtosis", "cv"]})
            r["shape"] = st.get("shape")
        elif cs.role in {"binary", "boolean"} and c in cat.get("columns", {}):
            r["top_value"], r["top_share"] = cat["columns"][c].get("top_value"), cat["columns"][c].get("top_share")
        elif c in cat.get("columns", {}):
            r["top_value"], r["top_share"] = cat["columns"][c].get("top_value"), cat["columns"][c].get("top_share")
        elif cs.role == "datetime":
            nn = ctx.df[c].dropna()
            if len(nn):
                r["min"], r["max"] = str(nn.min()), str(nn.max())
        rows.append(r)
    return rows


def build_overview(ctx: AnalysisContext, quality_res: dict[str, Any]) -> dict[str, Any]:
    sch = ctx.schema
    counts = sch.counts()
    q = quality_res["summary"]
    mem = int(ctx.df.memory_usage(deep=True).sum())
    kinds = {
        "numeric": len(sch.numeric()),
        "categorical": len([c for c in sch.columns if sch[c].role in {"categorical", "high_cardinality", "boolean", "binary"}]),
        "datetime": counts.get("datetime", 0), "id": counts.get("id", 0), "text": counts.get("text", 0),
        "constant": counts.get("constant", 0) + counts.get("empty", 0),
    }
    high_card = [{"column": c, "n_unique": sch[c].n_unique, "unique_ratio": sch[c].unique_ratio} for c in sch.columns
                 if sch[c].role in {"high_cardinality", "id"} or (sch[c].kind == "text")]
    top_miss = [m for m in quality_res["missing_by_column"] if m["missing"] > 0][:3]
    ov = {
        "name": ctx.name, "rows": ctx.n_rows, "total_rows": ctx.n_total_rows, "columns": ctx.df.shape[1], "memory_bytes": mem,
        "kinds": kinds, "roles": counts, "missing_cells": q["missing_cells"], "missing_pct": q["missing_pct"],
        "columns_with_missing": q["columns_with_missing"], "top_missing": top_miss,
        "duplicate_rows": q["duplicate_rows"], "duplicate_pct": q["duplicate_pct"], "complete_rows_pct": q["complete_rows_pct"],
        "id_columns": sch.by_role("id"), "high_cardinality": high_card,
        "target_candidates": [{"column": c, "role": sch[c].role, "reason": sch[c].target_reason} for c in sch.target_candidates],
        "filtered": ctx.filtered, "filters": ctx.filters_desc, "load": ctx.load_report,
        "issue_counts": q["issue_counts"],
    }
    ov["summary"] = summary_text(ctx, ov)
    return ov


def summary_text(ctx: AnalysisContext, ov: dict[str, Any]) -> str:
    k = ov["kinds"]
    parts = [f"This dataset contains {ov['rows']:,} rows and {ov['columns']} variables"
             f" ({k['numeric']} numeric, {k['categorical']} categorical" + (f", {k['datetime']} datetime" if k["datetime"] else "")
             + (f", {k['id']} identifier-like" if k["id"] else "") + (f", {k['text']} free-text" if k["text"] else "") + ")."]
    if ov["filtered"]:
        parts[0] += f" (Filtered view: {ov['rows']:,} of {ov['total_rows']:,} rows.)"
    if ov["missing_cells"]:
        tm = ", ".join(f"{m['column']} ({m['missing_pct']:.1f}%)" for m in ov["top_missing"][:3])
        parts.append(f"{ov['missing_pct']:.1f}% of cells are missing across {ov['columns_with_missing']} column(s), mainly {tm}.")
    else:
        parts.append("No values are missing.")
    if ov["duplicate_rows"]:
        parts.append(f"{ov['duplicate_rows']:,} rows ({ov['duplicate_pct']:.1f}%) are exact duplicates of an earlier row.")
    hc = [h for h in ov["high_cardinality"] if h["column"] in ov["id_columns"] or ctx.schema[h["column"]].role == "high_cardinality"]
    if hc:
        h = hc[0]
        role = "appears to be an identifier" if h["column"] in ov["id_columns"] else "has unusually high cardinality"
        parts.append(f"Column '{h['column']}' {role} ({h['n_unique']:,} distinct values).")
    if ov["target_candidates"]:
        t = ov["target_candidates"][0]
        parts.append(f"'{t['column']}' looks like a possible target variable ({ctx.schema[t['column']].role.replace('_', ' ')}).")
    ic = ov["issue_counts"]
    serious = ic.get("Critical", 0) + ic.get("High", 0)
    if serious:
        parts.append(f"{serious} high-severity data-quality issue(s) need attention before modelling.")
    return " ".join(parts)
