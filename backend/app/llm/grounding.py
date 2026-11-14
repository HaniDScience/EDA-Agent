"""Grounding validator: reject LLM text that contains numbers not present in the computed facts."""
from __future__ import annotations

import re

_CITE = re.compile(r"\[F\d+(?:\s*,\s*F\d+)*\]")
_NUM = re.compile(r"(?<![\w.])[-−]?\d[\d,]*(?:\.\d+)?")
_ENUM = re.compile(r"(?m)^\s*\d+[.)]\s")


def _parse(tok: str) -> float | None:
    t = tok.replace("−", "-").replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None


def numbers_in(text: str, drop_citations: bool = True) -> list[float]:
    if drop_citations:
        text = _CITE.sub(" ", text)
    text = _ENUM.sub(" ", text)
    out = []
    for m in _NUM.finditer(text):
        v = _parse(m.group(0))
        if v is not None:
            out.append(v)
    return out


def fact_number_set(facts: list[str]) -> list[float]:
    vals: set[float] = set()
    for t in facts:
        for v in numbers_in(t, drop_citations=False):
            vals.add(v)
            vals.add(abs(v))
            vals.add(v / 100)
            vals.add(v * 100)
            for nd in range(4):
                vals.add(round(v, nd))
    return sorted(vals)


def _supported(x: float, pool: list[float]) -> bool:
    for y in pool:
        if abs(x - y) <= max(0.0051, 0.005 * abs(y)):
            return True
    return False


def check(answer: str, facts: list[str], extra_allowed: list[float] | None = None) -> tuple[bool, list[float]]:
    """Return (ok, unsupported_numbers). Integers 0–3 and years are tolerated."""
    pool = fact_number_set(facts) + list(extra_allowed or [])
    bad = []
    for x in numbers_in(answer):
        if float(x).is_integer() and 0 <= x <= 3:
            continue
        if not _supported(x, pool):
            bad.append(x)
    return (not bad, bad)
