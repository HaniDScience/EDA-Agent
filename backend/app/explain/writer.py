"""Small helpers shared by the page explanations: number formatting and an accumulator for one explanation."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable


def i(v: Any) -> str:
    return f"{int(round(v)):,}"


def f(v: Any, nd: int | None = None) -> str:
    """Compact number: 3 significant digits for small values, thousands separators for large ones."""
    if v is None:
        return "n/a"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return f"{v:,}"
    a = abs(v)
    if nd is not None:
        return f"{v:,.{nd}f}"
    if a >= 1000:
        return f"{v:,.0f}"
    if a >= 100:
        return f"{v:,.1f}"
    if a >= 1:
        return f"{v:,.2f}"
    return f"{v:.3g}"


def pct(v: Any, nd: int = 1) -> str:
    """`v` is already a percentage (e.g. 12.04)."""
    return "n/a" if v is None else f"{v:.{nd}f}%"


def frac_pct(v: Any, nd: int = 1) -> str:
    """`v` is a fraction (e.g. 0.4917) shown as a percentage."""
    return "n/a" if v is None else f"{100 * v:.{nd}f}%"


def q(name: Any) -> str:
    return f"'{name}'"


def names(cols: Iterable[Any], k: int = 3) -> str:
    cs = [q(c) for c in cols]
    if not cs:
        return ""
    if len(cs) > k:
        return ", ".join(cs[:k]) + f" and {len(cs) - k} more"
    return cs[0] if len(cs) == 1 else ", ".join(cs[:-1]) + " and " + cs[-1]


def join(parts: Iterable[str]) -> str:
    ps = [p for p in parts if p]
    return ps[0] if len(ps) == 1 else ", ".join(ps[:-1]) + " and " + ps[-1] if ps else ""


def p_text(p: Any) -> str:
    if p is None:
        return "p = n/a"
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


@dataclass
class Explanation:
    page: str
    meaning: list[str] = field(default_factory=list)
    takeaway: str | None = None
    caution: str | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)  # the key computed numbers the text relies on
    derived: list[float] = field(default_factory=list)  # counts the code derived from lists in the results (e.g. "3 variables")
    mode: str = "rules"  # rules | llm

    def to_dict(self) -> dict[str, Any]:
        return {"available": True, "page": self.page, "meaning": self.meaning, "takeaway": self.takeaway, "caution": self.caution,
                "evidence": self.evidence, "derived": self.derived, "mode": self.mode}


class Writer:
    def __init__(self, page: str):
        self.x = Explanation(page)

    def p(self, text: str | None) -> None:
        if text:
            self.x.meaning.append(text)

    def take(self, text: str) -> None:
        self.x.takeaway = text

    def care(self, text: str) -> None:
        self.x.caution = text

    def ev(self, label: str, value: Any, column: str | None = None) -> None:
        item: dict[str, Any] = {"label": label, "value": value}
        if column:
            item["column"] = column
        self.x.evidence.append(item)

    def derive(self, *vals: float) -> None:
        self.x.derived.extend(float(v) for v in vals)
