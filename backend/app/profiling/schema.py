"""Schema understanding: decide what each column *is*, so later analysis can adapt.

Roles
-----
id, constant, empty, boolean, binary, numeric_discrete, numeric_continuous,
categorical, high_cardinality, text, datetime
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from app.core.sanitize import display_value
from app.ingestion.coercion import BOOL_TOKENS, is_text

STRONG_ID_TOKENS = {"id", "uuid", "guid", "key", "index", "idx", "identifier", "pk", "sku"}
WEAK_ID_TOKENS = {"number", "no", "num", "nr", "code", "ref", "reference", "hash"}
TARGET_TOKENS = {
    "target", "label", "class", "outcome", "y", "churn", "churned", "survived", "default", "fraud", "response",
    "result", "status", "price", "salary", "income", "revenue", "sales", "score", "rating", "grade", "diagnosis",
    "converted", "conversion", "purchase", "attrition", "exited", "quality", "species", "risk", "approved", "readmitted",
}
NONNEG_TOKENS = {"age", "price", "cost", "qty", "quantity", "count", "amount", "salary", "income", "revenue", "sales",
                 "height", "weight", "distance", "duration", "area", "size", "population", "views", "clicks"}
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
URL = re.compile(r"^https?://", re.I)

NUMERIC_ROLES = {"numeric_continuous", "numeric_discrete"}


def tokenize(name: str) -> list[str]:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name))
    return [t for t in re.split(r"[^A-Za-z0-9]+", s.lower()) if t]


@dataclass
class ColumnSchema:
    name: str
    dtype: str
    role: str
    kind: str  # numeric | categorical | datetime | text | id | constant
    n: int = 0
    n_missing: int = 0
    missing_pct: float = 0.0
    n_unique: int = 0
    unique_ratio: float = 0.0
    examples: list[Any] = field(default_factory=list)
    semantic: str | None = None
    notes: list[str] = field(default_factory=list)
    boolean_map: dict[str, int] | None = None
    target_score: float = 0.0
    target_reason: str = ""
    is_integer: bool = False

    @property
    def is_numeric(self) -> bool:
        return self.role in NUMERIC_ROLES

    def to_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        return d


@dataclass
class Schema:
    columns: dict[str, ColumnSchema]
    target_candidates: list[str]
    n_rows: int

    def __getitem__(self, k: str) -> ColumnSchema:
        return self.columns[k]

    def by_role(self, *roles: str) -> list[str]:
        return [c for c, cs in self.columns.items() if cs.role in roles]

    def numeric(self) -> list[str]:
        return self.by_role("numeric_continuous", "numeric_discrete")

    def correlatable(self) -> list[str]:
        """Columns that may enter correlation analysis: numeric + binary/boolean, never IDs or constants."""
        return self.by_role("numeric_continuous", "numeric_discrete", "binary", "boolean")

    def categorical(self) -> list[str]:
        return self.by_role("categorical", "boolean", "binary")

    def datetimes(self) -> list[str]:
        return self.by_role("datetime")

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for cs in self.columns.values():
            out[cs.role] = out.get(cs.role, 0) + 1
        return out

    def to_dict(self) -> dict[str, Any]:
        return {"columns": [c.to_dict() for c in self.columns.values()], "target_candidates": self.target_candidates,
                "counts": self.counts()}


def _name_semantic(name: str, s: pd.Series, role: str) -> str | None:
    toks = set(tokenize(name))
    if toks & {"email", "mail"}:
        return "email"
    if toks & {"lat", "latitude"}:
        return "latitude"
    if toks & {"lon", "lng", "longitude"}:
        return "longitude"
    if toks & {"zip", "zipcode", "postcode", "postal"}:
        return "postal code"
    if toks & {"country", "nation"}:
        return "country"
    if toks & {"gender", "sex"}:
        return "gender"
    if "age" in toks and role in NUMERIC_ROLES:
        return "age"
    if toks & {"price", "cost", "revenue", "salary", "income", "amount", "sales", "fee", "balance"} and role in NUMERIC_ROLES:
        return "monetary amount"
    if toks & {"percent", "pct", "percentage", "ratio", "rate"} and role in NUMERIC_ROLES:
        return "rate / percentage"
    if toks & {"year"} and role in NUMERIC_ROLES:
        return "year"
    if is_text(s):
        sample = s.dropna().astype(str).head(200)
        if len(sample) and sample.str.match(EMAIL).mean() > 0.8:
            return "email"
        if len(sample) and sample.str.match(URL).mean() > 0.8:
            return "url"
    return None


def _id_name_hint(name: str) -> str | None:
    toks = tokenize(name)
    if not toks:
        return None
    if name.lower() in {"unnamed_0", "unnamed_1", "index", "idx"}:
        return "strong"
    if toks[-1] in STRONG_ID_TOKENS or toks[0] in {"id", "uuid", "guid"}:
        return "strong"
    if toks[-1] in WEAK_ID_TOKENS:
        return "weak"
    return None


def _is_sequence(s: pd.Series) -> bool:
    v = s.dropna().to_numpy()
    if len(v) < 5:
        return False
    d = np.diff(v.astype(float))
    return bool(np.all(d > 0) and np.all(d == d[0]))


def _classify(name: str, s: pd.Series, coercion: dict[str, Any], n: int) -> ColumnSchema:
    nn = s.dropna()
    n_nn = len(nn)
    nunique = int(nn.nunique()) if n_nn else 0
    ratio = nunique / n_nn if n_nn else 0.0
    cs = ColumnSchema(name=name, dtype=str(s.dtype), role="categorical", kind="categorical", n=n,
                      n_missing=int(n - n_nn), missing_pct=100.0 * (n - n_nn) / n if n else 0.0,
                      n_unique=nunique, unique_ratio=ratio)
    cs.examples = [display_value(v) for v in nn.drop_duplicates().head(5).tolist()]
    hint = _id_name_hint(name)

    if n_nn == 0:
        cs.role, cs.kind = "empty", "constant"
        cs.notes.append("Every value is missing.")
        return cs
    if nunique <= 1:
        cs.role, cs.kind = "constant", "constant"
        cs.notes.append("Only one distinct value; carries no information for analysis.")
        return cs

    if pd.api.types.is_datetime64_any_dtype(s):
        cs.role, cs.kind = "datetime", "datetime"
        return cs

    if pd.api.types.is_bool_dtype(s):
        cs.role, cs.kind = "boolean", "categorical"
        cs.boolean_map = {"False": 0, "True": 1}
        return cs

    if pd.api.types.is_numeric_dtype(s):
        vals = nn.to_numpy(dtype=float)
        finite = vals[np.isfinite(vals)]
        cs.is_integer = bool(len(finite) and np.all(finite == np.floor(finite)))
        if hint == "strong" and ratio >= 0.5 and cs.is_integer:
            cs.role, cs.kind = "id", "id"
            cs.notes.append("Name suggests an identifier and values are highly unique.")
            return cs
        if hint == "strong" and ratio < 0.5 and nunique > 50 and cs.is_integer:
            cs.role, cs.kind = "id", "id"
            cs.notes.append("Name suggests a repeated key (e.g. a foreign key); excluded from numeric analysis.")
            return cs
        if hint == "weak" and ratio >= 0.95 and cs.is_integer and n_nn >= 20:
            cs.role, cs.kind = "id", "id"
            cs.notes.append("Name and near-total uniqueness suggest an identifier.")
            return cs
        if cs.is_integer and ratio >= 0.999 and n_nn >= 20 and _is_sequence(nn):
            cs.role, cs.kind = "id", "id"
            cs.notes.append("Consecutive integer sequence: likely a row index or surrogate key.")
            return cs
        if nunique == 2:
            cs.role, cs.kind = "binary", "categorical"
            lo, hi = sorted(nn.unique().tolist())
            cs.boolean_map = {str(lo): 0, str(hi): 1}
            return cs
        if cs.is_integer and (nunique <= 20 or (nunique <= 50 and ratio < 0.05)):
            cs.role, cs.kind = "numeric_discrete", "numeric"
        else:
            cs.role, cs.kind = "numeric_continuous", "numeric"
        cs.semantic = _name_semantic(name, s, cs.role)
        return cs

    # ---- text columns ----
    low = nn.astype(str).str.strip().str.lower()
    if nunique == 2 and set(low.unique()) <= BOOL_TOKENS:
        cs.role, cs.kind = "boolean", "categorical"
        pos = {"true", "t", "yes", "y"}
        cs.boolean_map = {str(v): int(str(v).strip().lower() in pos) for v in nn.unique()}
        return cs
    sample = nn.astype(str).head(2000)
    avg_len = float(sample.str.len().mean())
    avg_spaces = float(sample.str.count(" ").mean())
    if hint == "strong" and (ratio >= 0.5 or nunique > 50):
        cs.role, cs.kind = "id", "id"
        cs.notes.append("Name suggests an identifier." if ratio >= 0.5 else "Name suggests a repeated key; excluded from analysis.")
        return cs
    if ratio >= 0.98 and n_nn >= 20:
        if avg_len > 50 or avg_spaces > 3:
            cs.role, cs.kind = "text", "text"
            cs.notes.append("Free text: every value is distinct and long.")
        else:
            cs.role, cs.kind = "id", "id"
            cs.notes.append("Nearly every value is unique: likely an identifier or name.")
        return cs
    if ratio > 0.5 and nunique > 50 and (avg_len > 50 or avg_spaces > 3):
        cs.role, cs.kind = "text", "text"
        cs.notes.append("Long, mostly distinct strings: treated as free text.")
        return cs
    if nunique > 50 and ratio > 0.05:
        cs.role, cs.kind = "high_cardinality", "categorical"
        cs.notes.append(f"{nunique:,} distinct categories ({ratio:.0%} of non-null values): high cardinality.")
    else:
        cs.role, cs.kind = "categorical", "categorical"
    cs.semantic = _name_semantic(name, s, cs.role)
    return cs


def _score_targets(schema: dict[str, ColumnSchema], order: list[str]) -> list[str]:
    last = order[-1] if order else None
    for name, cs in schema.items():
        if cs.role not in {"binary", "boolean", "categorical", "numeric_continuous", "numeric_discrete"}:
            continue
        toks = set(tokenize(name))
        score, reasons = 0.0, []
        if toks & TARGET_TOKENS:
            score += 3
            reasons.append(f"name contains '{sorted(toks & TARGET_TOKENS)[0]}'")
        if name == last and len(order) > 2:
            score += 1
            reasons.append("it is the last column")
        if cs.role in {"binary", "boolean"}:
            score += 1
            reasons.append("it is binary")
        elif cs.role == "categorical" and 2 < cs.n_unique <= 10:
            score += 0.5
            reasons.append(f"it has {cs.n_unique} classes")
        if score >= 3 or (score >= 2 and name == last):
            cs.target_score = score
            cs.target_reason = "Possible target: " + ", ".join(reasons) + "."
    ranked = sorted((c for c in schema.values() if c.target_score > 0), key=lambda c: -c.target_score)
    return [c.name for c in ranked[:3]]


def understand_schema(df: pd.DataFrame, coercions: dict[str, dict[str, Any]] | None = None) -> Schema:
    coercions = coercions or {}
    n = len(df)
    cols: dict[str, ColumnSchema] = {}
    for name in df.columns:
        cols[name] = _classify(name, df[name], coercions.get(name, {}), n)
        c = coercions.get(name, {})
        if c.get("to") == "numeric" and c.get("formatted"):
            cols[name].notes.append("Stored as formatted text (currency/percent/thousands separators); parsed as numeric for analysis.")
        if c.get("to") == "numeric" and not c.get("formatted"):
            cols[name].notes.append("Stored as text in the file but numeric in content; parsed as numeric for analysis.")
        if c.get("to") == "datetime":
            cols[name].notes.append("Parsed from text as datetime.")
    return Schema(columns=cols, target_candidates=_score_targets(cols, list(df.columns)), n_rows=n)


def numeric_series(df: pd.DataFrame, cs: ColumnSchema) -> pd.Series:
    """Return a float Series for numeric / binary / boolean columns (mapped to 0/1)."""
    s = df[cs.name]
    if cs.role in {"binary", "boolean"} and cs.boolean_map:
        if pd.api.types.is_bool_dtype(s):
            return s.astype(float)
        if pd.api.types.is_numeric_dtype(s):
            f = s.astype(float)
            return (f == f.max()).astype(float).where(f.notna())
        return s.map(lambda v: cs.boolean_map.get(str(v), np.nan) if pd.notna(v) else np.nan).astype(float)
    return pd.to_numeric(s, errors="coerce").astype(float)
