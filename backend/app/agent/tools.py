"""Tool registry: each analysis tool declares when it applies and how to run it."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from app.analysis import (anomalies, categorical, correlation, numeric, outliers, quality, relationships,
                          timeseries)
from app.analysis.context import AnalysisContext
from app.analysis.categorical import CATEGORICAL_ROLES


@dataclass(frozen=True)
class Tool:
    name: str
    label: str
    stage: str  # pipeline step key (see core.dataset.PIPELINE_STEPS)
    description: str
    applies: Callable[[AnalysisContext], tuple[bool, str]]
    run: Callable[[AnalysisContext], Any]


def _always(ctx: AnalysisContext) -> tuple[bool, str]:
    return True, "Applies to every dataset."


def _numeric_applies(ctx: AnalysisContext) -> tuple[bool, str]:
    n = len(ctx.schema.numeric())
    return (n > 0, f"{n} numeric column(s) found." if n else "No numeric (non-identifier) columns.")


def _categorical_applies(ctx: AnalysisContext) -> tuple[bool, str]:
    n = len([c for c in ctx.schema.columns if ctx.schema[c].role in CATEGORICAL_ROLES])
    return (n > 0, f"{n} categorical / boolean column(s) found." if n else "No categorical columns.")


def _corr_applies(ctx: AnalysisContext) -> tuple[bool, str]:
    n = len(ctx.schema.correlatable())
    return (n >= 2, f"{n} correlatable numeric column(s) (identifiers and constants excluded)." if n >= 2
            else "Needs at least two numeric (non-identifier) columns.")


def _rel_applies(ctx: AnalysisContext) -> tuple[bool, str]:
    s = ctx.schema
    n = len(s.numeric()) + len([c for c in s.by_role("categorical", "boolean", "binary") if 2 <= s[c].n_unique <= 20])
    return (n >= 2, f"{n} variable(s) suitable for pairwise comparison." if n >= 2 else "Needs at least two analysable variables.")


def _out_applies(ctx: AnalysisContext) -> tuple[bool, str]:
    n = len(outliers.eligible_columns(ctx))
    return (n > 0, f"{n} continuous numeric column(s) with enough distinct values." if n else "No continuous numeric columns with enough distinct values.")


def _anom_applies(ctx: AnalysisContext) -> tuple[bool, str]:
    ok, reason, feats = anomalies.applicability(ctx)
    return (ok, f"{len(feats)} numeric features and {ctx.n_rows:,} rows." if ok else reason)


def _ts_applies(ctx: AnalysisContext) -> tuple[bool, str]:
    n = len(ctx.schema.datetimes())
    return (n > 0, f"{n} datetime column(s) detected." if n else "No datetime column detected.")


TOOLS: list[Tool] = [
    Tool("quality", "Data quality", "quality", "Missing values, duplicates, constants, type and label problems, invalid ranges.", _always, quality.run),
    Tool("numeric", "Numerical analysis", "stats", "Descriptive statistics, shape, normality for numeric variables.", _numeric_applies, numeric.run),
    Tool("categorical", "Categorical analysis", "stats", "Frequencies, concentration, balance and rare levels.", _categorical_applies, categorical.run),
    Tool("correlation", "Correlation analysis", "relationships", "Pearson / Spearman matrices with multicollinearity checks.", _corr_applies, correlation.run),
    Tool("relationships", "Relationship recommendations", "relationships", "Ranks variable pairs worth investigating.", _rel_applies, relationships.recommend),
    Tool("outliers", "Outlier detection", "outliers", "IQR, z-score and modified z-score outliers with plausibility labels.", _out_applies, outliers.run),
    Tool("anomalies", "Anomaly detection", "outliers", "Isolation Forest, LOF and Mahalanobis on numeric features.", _anom_applies, anomalies.run),
    Tool("timeseries", "Time series analysis", "outliers", "Trend, seasonality, gaps and spikes over time.", _ts_applies, timeseries.overview),
]
TOOL_INDEX = {t.name: t for t in TOOLS}
