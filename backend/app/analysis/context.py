"""Shared analysis context handed to every analysis tool."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from app.profiling.schema import Schema, numeric_series


@dataclass
class AnalysisContext:
    name: str
    df: pd.DataFrame            # analysis view (typed), filtered
    raw: pd.DataFrame           # raw loaded frame, same rows as df
    schema: Schema
    coercions: dict[str, dict[str, Any]]
    load_report: dict[str, Any]
    n_total_rows: int           # rows before filtering
    filters_desc: list[str] = field(default_factory=list)
    sample_size: int = 100_000
    seed: int = 42
    _sample: pd.DataFrame | None = None
    sampled_tools: set[str] = field(default_factory=set)

    @property
    def filtered(self) -> bool:
        return bool(self.filters_desc)

    @property
    def n_rows(self) -> int:
        return len(self.df)

    @property
    def is_sampled(self) -> bool:
        return self.n_rows > self.sample_size

    def sample(self, tool: str | None = None) -> pd.DataFrame:
        """Return a reproducible random sample (or the full frame when small)."""
        if not self.is_sampled:
            return self.df
        if tool:
            self.sampled_tools.add(tool)
        if self._sample is None:
            self._sample = self.df.sample(n=self.sample_size, random_state=self.seed)
        return self._sample

    def num(self, col: str, df: pd.DataFrame | None = None) -> pd.Series:
        return numeric_series(self.df if df is None else df, self.schema[col])

    def sampling_info(self) -> dict[str, Any]:
        return {"sampled": self.is_sampled, "sample_size": self.sample_size, "n_rows": self.n_rows,
                "tools_sampled": sorted(self.sampled_tools)}
