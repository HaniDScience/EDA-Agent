"""Request models for the REST API."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.core.filters import FilterSpec


class Scoped(BaseModel):
    """Every analysis request can be scoped by the global filters and a sample-size override."""
    filters: list[FilterSpec] = Field(default_factory=list)
    sample_size: int | None = Field(default=None, ge=1000, le=5_000_000)


class AnalysisReq(Scoped):
    pass


class DistributionReq(Scoped):
    column: str
    bins: int | Literal["auto"] = "auto"
    scale: Literal["linear", "log"] = "linear"


class CategoricalReq(Scoped):
    column: str
    top_n: int = 20
    sort: Literal["frequency", "frequency_asc", "alpha"] = "frequency"


class RelationshipReq(Scoped):
    x: str
    y: str


class CorrelationReq(Scoped):
    method: Literal["pearson", "spearman"] = "pearson"
    columns: list[str] | None = None
    min_abs: float = Field(default=0.0, ge=0.0, le=1.0)


class OutlierRowsReq(Scoped):
    column: str
    method: Literal["iqr", "zscore", "modified_z", "extreme"] = "iqr"
    side: Literal["both", "low", "high"] = "both"
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class AnomalyReq(Scoped):
    contamination: float = Field(default=0.02, ge=0.001, le=0.2)
    n_neighbors: int = Field(default=20, ge=5, le=100)


class TimeSeriesReq(Scoped):
    date_column: str | None = None
    freq: Literal["hourly", "daily", "weekly", "monthly", "quarterly", "yearly"] | None = None
    metric: str | None = None
    agg: Literal["count", "sum", "mean", "median", "min", "max"] = "count"
    window: int | None = Field(default=None, ge=2, le=500)


class RecordsReq(Scoped):
    indices: list[int] | None = None
    where: list[FilterSpec] = Field(default_factory=list)
    columns: list[str] | None = None
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class AssistantReq(Scoped):
    question: str = Field(min_length=2, max_length=1000)
    history: list[dict[str, str]] = Field(default_factory=list, max_length=12)


class ReportReq(Scoped):
    format: Literal["html", "pdf", "md"] = "html"


class ExplainReq(Scoped):
    """Which page to explain, plus the optional current selection on that page (column, or x/y for a pair)."""
    page: str
    focus: dict[str, str] = Field(default_factory=dict)
