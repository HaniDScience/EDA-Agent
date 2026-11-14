"""Analysis planner: decides which tools to run from the dataset's structure, and records why."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.agent.tools import TOOLS
from app.analysis.context import AnalysisContext


@dataclass
class PlanStep:
    tool: str
    label: str
    stage: str
    description: str
    run: bool
    reason: str
    status: str = "planned"  # planned | done | skipped | failed
    seconds: float | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class Plan:
    steps: list[PlanStep] = field(default_factory=list)
    schema_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"steps": [s.to_dict() for s in self.steps], "schema_notes": self.schema_notes}


def make_plan(ctx: AnalysisContext) -> Plan:
    plan = Plan()
    for t in TOOLS:
        ok, reason = t.applies(ctx)
        plan.steps.append(PlanStep(t.name, t.label, t.stage, t.description, ok, reason if ok else f"Skipped. {reason}",
                                   status="planned" if ok else "skipped"))
    c = ctx.schema.counts()
    notes = []
    if c.get("id"):
        notes.append(f"{c['id']} identifier-like column(s) excluded from numeric, correlation and outlier analysis.")
    if c.get("text"):
        notes.append(f"{c['text']} free-text column(s) are profiled but not analysed statistically.")
    if c.get("high_cardinality"):
        notes.append(f"{c['high_cardinality']} high-cardinality column(s) get top-N views only.")
    if c.get("constant") or c.get("empty"):
        notes.append(f"{c.get('constant', 0) + c.get('empty', 0)} constant/empty column(s) excluded from analysis.")
    if ctx.schema.target_candidates:
        notes.append("Possible target variable(s): " + ", ".join(ctx.schema.target_candidates) + " — relationships with them are ranked first.")
    if ctx.is_sampled:
        notes.append(f"{ctx.n_rows:,} rows exceed the sample size ({ctx.sample_size:,}); expensive steps will run on a random sample.")
    plan.schema_notes = notes
    return plan
