"""Global data filters (categorical / numeric range / date range) applied before any analysis."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel

from app.core.errors import InvalidRequest

MISSING_TOKEN = "(missing)"


class FilterSpec(BaseModel):
    column: str
    op: Literal["in", "not_in", "range", "date_range", "is_null", "not_null"]
    values: list[Any] | None = None
    min: float | None = None
    max: float | None = None
    start: str | None = None
    end: str | None = None


def filters_key(specs: list[FilterSpec]) -> str:
    payload = json.dumps([s.model_dump(exclude_none=True) for s in specs], sort_keys=True, default=str)
    return hashlib.sha1(payload.encode()).hexdigest()[:12]


def describe(spec: FilterSpec) -> str:
    if spec.op in ("in", "not_in"):
        vals = ", ".join(str(v) for v in (spec.values or [])[:4])
        more = "…" if len(spec.values or []) > 4 else ""
        return f"{spec.column} {'in' if spec.op == 'in' else 'not in'} [{vals}{more}]"
    if spec.op == "range":
        return f"{spec.column} between {spec.min if spec.min is not None else '−∞'} and {spec.max if spec.max is not None else '∞'}"
    if spec.op == "date_range":
        return f"{spec.column} from {spec.start or '…'} to {spec.end or '…'}"
    return f"{spec.column} {'is missing' if spec.op == 'is_null' else 'is present'}"


def build_mask(df: pd.DataFrame, spec: FilterSpec) -> pd.Series:
    if spec.column not in df.columns:
        raise InvalidRequest(f"Unknown column '{spec.column}' in filter", hint="Reload the dataset and rebuild the filter.")
    s = df[spec.column]
    if spec.op == "is_null":
        return s.isna()
    if spec.op == "not_null":
        return s.notna()
    if spec.op in ("in", "not_in"):
        vals = [str(v) for v in (spec.values or [])]
        want_missing = MISSING_TOKEN in vals
        as_str = s.astype(str)
        if pd.api.types.is_numeric_dtype(s):
            # compare numerically-formatted strings so 1 matches "1" and 1.0 matches "1"
            as_str = s.map(lambda v: "" if pd.isna(v) else (str(int(v)) if float(v).is_integer() else str(v)))
            vals = [v[:-2] if v.endswith(".0") else v for v in vals]
        m = as_str.isin(vals)
        if want_missing:
            m = m | s.isna()
        return m if spec.op == "in" else ~m
    if spec.op == "range":
        if not pd.api.types.is_numeric_dtype(s):
            raise InvalidRequest(f"'{spec.column}' is not numeric, so a numeric range filter cannot be applied.")
        m = pd.Series(True, index=df.index)
        if spec.min is not None:
            m &= s >= spec.min
        if spec.max is not None:
            m &= s <= spec.max
        return m & s.notna()
    if spec.op == "date_range":
        if not pd.api.types.is_datetime64_any_dtype(s):
            raise InvalidRequest(f"'{spec.column}' is not a date column, so a date range filter cannot be applied.")
        m = s.notna()
        try:
            if spec.start:
                m &= s >= pd.Timestamp(spec.start)
            if spec.end:
                m &= s <= pd.Timestamp(spec.end) + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1) if len(spec.end) <= 10 else s <= pd.Timestamp(spec.end)
        except (ValueError, TypeError):
            raise InvalidRequest("Could not read the date range", hint="Use ISO dates such as 2024-01-31.")
        return m
    raise InvalidRequest(f"Unsupported filter operation '{spec.op}'")


def apply_filters(df: pd.DataFrame, specs: list[FilterSpec]) -> pd.DataFrame:
    if not specs:
        return df
    mask = pd.Series(True, index=df.index)
    for sp in specs:
        mask &= build_mask(df, sp)
    return df[mask.to_numpy()]
