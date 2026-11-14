"""Explanation service: rules first, optional LLM wording on top, with every number checked against the computed results."""
from __future__ import annotations

import re
from typing import Any

from app.explain.rules import RULES, Bundle, Meta
from app.explain.writer import Explanation
from app.llm import grounding
from app.llm.providers import LLMProvider

PAGES = list(RULES)

# Wording that states or implies cause and effect. The rule-based text never uses it, so neither may an LLM rewrite.
_CAUSAL = re.compile(r"\b(causes|caused|causing|leads? to|led to|results? in|resulted in|due to|because of|drives|driven by|responsible for|produces|triggers)\b", re.I)
# Threshold constants that are conventions, not findings (p-value cut-offs, "80% of rows").
CONVENTIONS = [0.001, 0.01, 0.05, 80.0, 20.0, 5.0]

_SYSTEM = ("You rewrite short statistical explanations in warm, plain English for someone new to data analysis. "
           "Use ONLY the facts provided. Keep every number exactly as written; never add, round differently, combine or derive numbers. "
           "Describe associations, never causes: do not use 'causes', 'leads to', 'results in', 'due to' or similar. Do not add findings.")


def causal_language(text: str) -> bool:
    return bool(_CAUSAL.search(text))


def _parse(out: str) -> dict[str, str]:
    parts = re.split(r"(?im)^\s*(MEANING|TAKEAWAY|CAUTION)\s*:\s*", out)
    got: dict[str, str] = {}
    for k in range(1, len(parts) - 1, 2):
        got[parts[k].lower()] = parts[k + 1].strip()
    return got


def _polish(ex: Explanation, provider: LLMProvider) -> Explanation:
    """Ask the LLM to reword each section. A section is replaced only if its numbers all appear in the computed text and it makes no causal claim."""
    facts = [*ex.meaning, ex.takeaway or "", ex.caution or "", *[f"{e['label']}: {e['value']}" + (f" ({e['column']})" if e.get("column") else "") for e in ex.evidence]]
    facts = [t for t in facts if t]
    prompt = ("FACTS (the only numbers you may use):\n" + "\n".join(f"- {t}" for t in facts)
              + "\n\nRewrite as three labelled parts, in this exact format:\nMEANING:\n<1-3 short paragraphs of plain English>\nTAKEAWAY:\n<one or two sentences>\nCAUTION:\n<one or two sentences>\n"
              "Keep every number from the facts you mention exactly as written. Do not add new numbers.")
    try:
        got = _parse(provider.complete(_SYSTEM, [{"role": "user", "content": prompt}], max_tokens=700, temperature=0.2))
    except Exception:
        return ex
    used = False
    out = Explanation(ex.page, list(ex.meaning), ex.takeaway, ex.caution, ex.evidence, ex.derived, "rules")
    allowed = ex.derived + CONVENTIONS
    for key in ("meaning", "takeaway", "caution"):
        text = got.get(key)
        if not text:
            continue
        ok, _ = grounding.check(text, facts, extra_allowed=allowed)
        if not ok or causal_language(text):
            continue
        if key == "meaning":
            out.meaning = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        else:
            setattr(out, key, text)
        used = True
    out.mode = "llm" if used else "rules"
    return out


def explain(bundle: Bundle, page: str, meta: Meta, provider: LLMProvider) -> dict[str, Any]:
    fn = RULES.get(page)
    ex = fn(bundle, meta) if fn else None
    if ex is None:
        return {"available": False, "page": page}
    if provider.available:
        ex = _polish(ex, provider)
    return ex.to_dict()
