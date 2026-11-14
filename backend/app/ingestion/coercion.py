"""Type coercion for the *analysis view* of a dataset.

The loaded frame (`raw`) is never cleaned. The analysis view only changes column
*types* (numeric-looking text -> numeric, date-looking text -> datetime) and every
coercion is recorded so the Data Quality page can report what did not parse.
"""
from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

NUMERIC_PARSE_THRESHOLD = 0.95
DATE_REGEX = re.compile(
    r"(?:\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4})|(?:\d{1,2}:\d{2})|"
    r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2})|"
    r"(?:\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))",
    re.IGNORECASE,
)
FORMATTED_NUM = re.compile(r"^\(?[-+]?[$€£¥]?\s*\d{1,3}(?:,\d{3})+(?:\.\d+)?\)?%?$|^[-+]?[$€£¥]\s*\d+(?:\.\d+)?%?$|^[-+]?\d+(?:\.\d+)?%$")
LEADING_ZERO = re.compile(r"^0\d+$")
BOOL_TOKENS = {"true", "false", "t", "f", "yes", "no", "y", "n"}


def is_text(s: pd.Series) -> bool:
    return pd.api.types.is_string_dtype(s) or pd.api.types.is_object_dtype(s)


def _clean_formatted(st: pd.Series) -> pd.Series:
    out = st.str.replace(r"[$€£¥\s%]", "", regex=True)
    neg = out.str.startswith("(") & out.str.endswith(")")
    out = out.str.replace(r"[()]", "", regex=True).str.replace(",", "", regex=False)
    num = pd.to_numeric(out, errors="coerce")
    return num.where(~neg, -num)


def _try_numeric(s: pd.Series) -> tuple[pd.Series | None, dict[str, Any]]:
    nn = s.dropna()
    if nn.empty:
        return None, {}
    st = nn.astype(str).str.strip()
    st = st[st != ""]
    if st.empty:
        return None, {}
    # leading zeros (zip codes, identifiers) must stay text
    if st.str.match(LEADING_ZERO).mean() > 0.01:
        return None, {}
    parsed = pd.to_numeric(st, errors="coerce")
    rate = float(parsed.notna().mean())
    formatted = False
    if rate < NUMERIC_PARSE_THRESHOLD:
        fmt_mask = st.str.match(FORMATTED_NUM)
        if fmt_mask.mean() > 0.3:
            parsed2 = _clean_formatted(st)
            rate2 = float(parsed2.notna().mean())
            if rate2 > rate:
                parsed, rate, formatted = parsed2, rate2, True
    info = {"parse_rate": rate, "formatted": formatted}
    if rate >= NUMERIC_PARSE_THRESHOLD:
        sstr = s.astype(str).str.strip()
        full = (_clean_formatted(sstr) if formatted else pd.to_numeric(sstr, errors="coerce")).where(s.notna())
        failed_mask = full.isna() & s.notna() & (sstr != "")
        info["failures"] = int(failed_mask.sum())
        info["failure_examples"] = [str(v) for v in s[failed_mask].astype(str).value_counts().head(8).index]
        return full.astype(float), info
    if rate >= 0.05:  # a genuine mix of numbers and text
        info["mixed"] = True
        info["numeric_share"] = rate
        bad = st[parsed.isna()]
        info["text_examples"] = [str(v) for v in bad.value_counts().head(8).index]
        info["numeric_examples"] = [str(v) for v in st[parsed.notna()].head(5)]
    return None, info


def _date_ambiguity(sample: pd.Series) -> dict[str, Any]:
    """Detect dd/mm vs mm/dd ambiguity in slash/dash/dot separated numeric dates."""
    pat = re.compile(r"^\s*(\d{1,2})[-/.](\d{1,2})[-/.]\d{2,4}")
    first_gt12 = second_gt12 = both_le12 = 0
    for v in sample.astype(str):
        m = pat.match(v)
        if not m:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12:
            first_gt12 += 1
        elif b > 12:
            second_gt12 += 1
        elif a != b:
            both_le12 += 1
    ambiguous = first_gt12 == 0 and second_gt12 == 0 and both_le12 > 0
    mixed_order = first_gt12 > 0 and second_gt12 > 0
    return {"ambiguous": ambiguous, "mixed_order": mixed_order, "n_checked": first_gt12 + second_gt12 + both_le12}


def _try_datetime(s: pd.Series) -> tuple[pd.Series | None, dict[str, Any]]:
    nn = s.dropna()
    if nn.empty:
        return None, {}
    sample = nn.astype(str).str.strip().head(1000)
    sample = sample[sample != ""]
    if sample.empty or sample.str.contains(DATE_REGEX).mean() < 0.8:
        return None, {}
    import warnings

    def parse(**kw):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return pd.to_datetime(s.astype(str).str.strip().where(s.notna()), errors="coerce", utc=True, **kw)

    parsed = parse()
    rate = float(parsed.notna().sum() / max(1, s.notna().sum()))
    if rate < 0.95:
        alt = parse(format="mixed")
        rate_alt = float(alt.notna().sum() / max(1, s.notna().sum()))
        if rate_alt > rate:
            parsed, rate = alt, rate_alt
    if rate < 0.8:
        return None, {"parse_rate": rate, "date_like": True, "failed_to_parse": True,
                      "failure_examples": [str(v) for v in s[parsed.isna() & s.notna()].astype(str).head(8)]}
    parsed = parsed.dt.tz_convert("UTC").dt.tz_localize(None)
    failed = parsed.isna() & s.notna()
    info = {
        "parse_rate": rate,
        "failures": int(failed.sum()),
        "failure_examples": [str(v) for v in s[failed].astype(str).value_counts().head(8).index],
    }
    info.update(_date_ambiguity(sample))
    return parsed, info


def build_analysis_view(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    """Return (analysis_df, coercion_report). `raw` is left untouched."""
    df = raw.copy(deep=False)
    report: dict[str, dict[str, Any]] = {}
    for col in raw.columns:
        s = raw[col]
        if not is_text(s):
            continue
        low = s.dropna().astype(str).str.strip().str.lower()
        if len(low) and low.nunique() <= 2 and set(low.unique()) <= BOOL_TOKENS and low.nunique() == 2:
            report[col] = {"to": "boolean_text"}
            continue
        num, info = _try_numeric(s)
        if num is not None:
            df[col] = num
            report[col] = {"to": "numeric", **info}
            continue
        dt, dinfo = _try_datetime(s)
        if dt is not None:
            df[col] = dt
            report[col] = {"to": "datetime", **dinfo}
            continue
        if info.get("mixed"):
            report[col] = {"to": None, **info}
        elif dinfo.get("failed_to_parse"):
            report[col] = {"to": None, **dinfo}
    return df, report
