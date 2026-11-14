"""Convert numpy / pandas objects into plain JSON-safe Python values."""
from __future__ import annotations

import datetime as _dt
import math
from typing import Any

import numpy as np
import pandas as pd


def safe_float(x: Any, nd: int | None = None) -> float | None:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, nd) if nd is not None else f


def to_py(obj: Any) -> Any:
    """Recursively convert to JSON-safe types (NaN/inf -> None, numpy -> python)."""
    if obj is None:
        return None
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(obj, str):
        return obj
    if isinstance(obj, (pd.Timestamp, _dt.datetime, _dt.date)):
        if isinstance(obj, pd.Timestamp) and pd.isna(obj):
            return None
        return obj.isoformat()
    if isinstance(obj, pd.Timedelta):
        return str(obj)
    if obj is pd.NaT:
        return None
    if isinstance(obj, dict):
        return {str(k): to_py(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_py(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [to_py(v) for v in obj.tolist()]
    if isinstance(obj, pd.Series):
        return [to_py(v) for v in obj.tolist()]
    if isinstance(obj, pd.Index):
        return [to_py(v) for v in obj.tolist()]
    try:
        if pd.isna(obj):
            return None
    except (TypeError, ValueError):
        pass
    return str(obj)


def display_value(v: Any, max_len: int = 60) -> Any:
    """Value for table cells / examples: JSON-safe and truncated."""
    v = to_py(v)
    if isinstance(v, str) and len(v) > max_len:
        return v[: max_len - 1] + "…"
    return v


def fmt_p(p: float | None) -> str:
    """Format a p-value for prose."""
    if p is None:
        return "n/a"
    if p < 0.001:
        return "< 0.001"
    return f"= {p:.3f}" if p < 0.1 else f"= {p:.2f}"
