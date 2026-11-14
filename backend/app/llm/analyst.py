"""AI Analyst: answers questions from the computed EDA results only.

Two modes share one fact store:
  * LLM mode      - the model receives the retrieved facts and must cite them; its answer is validated
                    against the facts (every number must be traceable) and falls back if it is not.
  * Rule-based    - deterministic answers composed directly from the facts (always available offline).
"""
from __future__ import annotations

import re
from typing import Any

from app.llm import grounding
from app.llm.facts import PAGE_LABEL, Fact, FactStore
from app.llm.providers import LLMProvider

SYSTEM_PROMPT = """You are the AI Analyst inside an exploratory-data-analysis product, working like a careful junior data scientist.
You are given FACTS computed by Python/statistics code. You never compute statistics yourself.

Rules:
1. Use ONLY the facts provided. Every number you write must appear in the facts (you may round it). Do not derive new numbers.
2. Cite the facts you rely on with their ids in square brackets, e.g. [F12] or [F3, F9], right after the claim.
3. If the facts do not contain the answer, say so plainly and name the page of the app (e.g. Relationships) where the user can look.
4. Never claim causation. Say "associated with" and note that association does not establish causality.
5. Be concise and specific: prefer 3-8 sentences or a short list. Say what was found, why it matters, and what to investigate next.
6. Do not give generic advice such as 'the data provides valuable insights'.
Respond in Markdown."""

_SEV = {"Critical": 5, "High": 4, "Medium": 3, "Low": 2, "Informational": 1}


def _cites(facts: list[Fact]) -> str:
    return "[" + ", ".join(f.id for f in facts) + "]" if facts else ""


def _first_sentences(text: str, k: int = 2) -> str:
    text = re.sub(r"^\[[A-Za-z]+\]\s*", "", text)
    s = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(s[:k])


class AIAnalyst:
    def __init__(self, provider: LLMProvider, bundle: dict[str, Any]):
        self.provider = provider
        self.bundle = bundle
        self.store = FactStore(bundle)
        self.columns = [v["name"] for v in bundle["variables"]]

    # ------------------------------------------------------------------ public
    def answer(self, question: str, history: list[dict[str, str]] | None = None) -> dict[str, Any]:
        facts = self.store.retrieve(question, self.columns)
        mode, grounded, notice = "rule_based", True, None
        text = None
        if self.provider.available:
            text, notice = self._llm_answer(question, facts, history or [])
            if text:
                mode = "llm"
        if not text:
            text = self._rule_based(question, facts)
        used = [self.store.by_id[i] for i in dict.fromkeys(re.findall(r"F\d+", " ".join(re.findall(r"\[(F[\d,\sF]+)\]", text)))) if i in self.store.by_id]
        return {"answer": text, "mode": mode, "citations": [{"id": f.id, "page": f.page, "page_label": PAGE_LABEL.get(f.page, f.page), "columns": f.columns,
                                                           "text": f.text[:260]} for f in used],
                "notice": notice, "provider": self.provider.name if mode == "llm" else "rule-based"}

    # ------------------------------------------------------------------ LLM
    def _llm_answer(self, question: str, facts: list[Fact], history: list[dict[str, str]]) -> tuple[str | None, str | None]:
        ctx = "FACTS:\n" + "\n".join(f"[{f.id}] ({PAGE_LABEL.get(f.page, f.page)}) {f.text}" for f in facts)
        msgs = [*history[-6:], {"role": "user", "content": f"{ctx}\n\nQUESTION: {question}"}]
        texts = [f.text for f in facts]
        for attempt in range(2):
            try:
                out = self.provider.complete(SYSTEM_PROMPT + ("\n\nYour previous answer contained numbers that are not in the facts. Use only numbers that appear verbatim in the facts." if attempt else ""), msgs, max_tokens=900)
            except Exception as exc:
                return None, f"The LLM request failed ({type(exc).__name__}); showing a rule-based answer instead."
            ok, bad = grounding.check(out, texts)
            if ok:
                return out, None
        return None, "The model's answer included numbers that could not be verified against the analysis, so a rule-based answer is shown."

    # ------------------------------------------------------------------ rule-based
    def _by_topic(self, *topics: str) -> list[Fact]:
        return [f for f in self.store.facts if f.topic in topics]

    def _top_insights(self, k: int = 5, exclude_cat: set[str] | None = None) -> list[Fact]:
        ins = [f for f in self._by_topic("insight") if not exclude_cat or f.page not in exclude_cat]
        return sorted(ins, key=lambda f: -f.weight)[:k]

    def _rule_based(self, question: str, retrieved: list[Fact]) -> str:
        q = question.lower()
        cols = self.store.mentioned_columns(question, self.columns)
        S = self.store
        if re.search(r"summar|overview|describe (this|the) dataset|tell me about", q):
            parts = [S.facts[0].text + f" {_cites([S.facts[0]])}"]
            top = self._top_insights(4)
            if top:
                parts.append("**Most important findings**\n" + "\n".join(f"- {_first_sentences(f.text, 2)} {_cites([f])}" for f in top))
            return "\n\n".join(parts)
        if cols and re.search(r"suspicious|wrong|problem|issue|clean|error|weird|odd|trust", q):
            return self._column_issues(cols[0])
        if cols and re.search(r"distribut|explain|skew|shape|spread|describe|look like|typical", q):
            return self._column_distribution(cols[0])
        if re.search(r"quality|missing|duplicate|problem|issue|dirty|clean", q):
            qf = sorted(self._by_topic("quality")[1:], key=lambda f: -f.weight)[:6]
            head = self._by_topic("quality")[:1]
            if not qf:
                return f"No data-quality problems were detected. {_cites(head)}"
            return (head[0].text + f" {_cites(head)}\n\n**Biggest problems**\n" + "\n".join(f"- {_first_sentences(f.text, 2)} {_cites([f])}" for f in qf)
                    + "\n\nOpen the **Data Quality** page for evidence and what to investigate for each issue.")
        if re.search(r"predict|target|feature|useful for|explain (the )?(variance|outcome)", q) or (cols and re.search(r"predict|related|associat", q)):
            rels = sorted(self._by_topic("relationship"), key=lambda f: -f.weight)
            if cols:
                rels = [f for f in rels if set(cols) & set(f.columns)] or rels
            tgt = self._by_topic("target")
            lines = [f"- {f.text.replace('Recommended relationship: ', '')} {_cites([f])}" for f in rels[:6]]
            intro = (f"{tgt[0].text} {_cites(tgt[:1])}\n\n" if tgt and not cols else "")
            if not lines:
                return intro + "No pair of variables showed a strong enough association to recommend. Try the **Relationships** page to inspect pairs manually."
            return intro + "**Most promising associations** (association, not causation; check each for leakage):\n" + "\n".join(lines)
        if re.search(r"relat|correlat|associat|strongest|linked", q):
            cf = sorted(self._by_topic("correlation"), key=lambda f: -f.weight)[:5]
            rf = sorted(self._by_topic("relationship"), key=lambda f: -f.weight)[:3]
            if not cf and not rf:
                return "No strong relationships were found among the analysable variables. See the **Correlations** page."
            return ("**Strongest associations**\n" + "\n".join(f"- {f.text} {_cites([f])}" for f in cf) + ("\n\n**Other notable pairs**\n" + "\n".join(f"- {f.text.replace('Recommended relationship: ', '')} {_cites([f])}" for f in rf) if rf else "")
                    + "\n\nThese are associations in this dataset and do not establish causation.")
        if re.search(r"outlier|extreme", q):
            of = sorted(self._by_topic("outliers"), key=lambda f: -f.weight)[:4]
            return ("**Outliers**\n" + "\n".join(f"- {f.text} {_cites([f])}" for f in of) + "\n\nOutliers are not automatically errors; inspect the rows on the **Outliers** page.") if of else "No columns were eligible for outlier detection."
        if re.search(r"anomal", q):
            af = self._by_topic("anomalies")
            return (af[0].text + f" {_cites(af[:1])}\n\nOpen **Anomalies** to see why individual records were flagged.") if af else "Anomaly detection did not run for this dataset."
        if re.search(r"trend|season|time|over time|date", q):
            tf = self._by_topic("timeseries")
            return (tf[0].text + f" {_cites(tf[:1])}") if tf else "No datetime column was detected, so no time-series analysis was run."
        if re.search(r"first|priorit|investigate|next|start|should i", q):
            top = self._top_insights(5)
            return "**Suggested order of investigation**\n" + "\n".join(
                f"{i}. {_first_sentences(f.text, 1)} → {f.text.split('Next: ')[-1] if 'Next: ' in f.text else ''} {_cites([f])}" for i, f in enumerate(top, 1))
        if re.search(r"important|finding|insight|key|biggest|main", q):
            top = self._top_insights(6)
            return "**Most important findings**\n" + "\n".join(f"- {_first_sentences(f.text, 2)} {_cites([f])}" for f in top)
        if cols:
            return self._column_distribution(cols[0])
        # generic fallback: show the most relevant facts
        rel = [f for f in retrieved if f.topic != "plan"][:6]
        return "Here is what the analysis contains that is most relevant to your question:\n" + "\n".join(f"- {_first_sentences(f.text, 2)} {_cites([f])}" for f in rel)

    def _column_distribution(self, col: str) -> str:
        fs = [f for f in self.store.facts if col in f.columns and f.topic in {"distribution", "outliers", "variable"}]
        ins = [f for f in self.store.facts if col in f.columns and f.topic == "insight" and f.page in {"numerical", "distributions", "categorical", "outliers"}]
        if not fs:
            return f"There are no computed statistics for '{col}'. It may be an identifier, text or constant column."
        dist = [f for f in fs if f.topic == "distribution"] or fs[:1]
        lines = [f"{dist[0].text} {_cites(dist[:1])}"]
        for f in [f for f in fs if f.topic == "outliers"][:1] + ins[:2]:
            lines.append(f"- {_first_sentences(f.text, 2)} {_cites([f])}")
        return "\n\n".join([lines[0], "\n".join(lines[1:])]) if len(lines) > 1 else lines[0]

    def _column_issues(self, col: str) -> str:
        fs = [f for f in self.store.facts if col in f.columns and f.topic in {"quality", "outliers", "insight"}]
        fs = sorted({f.id: f for f in fs}.values(), key=lambda f: -f.weight)[:5]
        if not fs:
            return f"No data-quality or outlier issues were detected for '{col}'."
        return f"**What looks suspicious about '{col}'**\n" + "\n".join(f"- {_first_sentences(f.text, 2)} {_cites([f])}" for f in fs)


def polish(provider: LLMProvider, instruction: str, facts: list[str], fallback: str, max_tokens: int = 500) -> tuple[str, str]:
    """Ask the LLM to write prose from facts; verify every number; otherwise return the deterministic fallback.
    Returns (text, source) where source is 'llm' or 'deterministic'."""
    if not provider.available:
        return fallback, "deterministic"
    prompt = ("FACTS (the only numbers you may use):\n" + "\n".join(f"- {t}" for t in facts) + f"\n\nTASK: {instruction}\n"
              "Write in plain, specific language for a data scientist. Do not invent or derive numbers. Do not use headings or bullet points unless asked.")
    try:
        out = provider.complete("You write precise, evidence-based analysis prose. Use only the supplied facts. Never claim causation.", [{"role": "user", "content": prompt}], max_tokens=max_tokens)
    except Exception:
        return fallback, "deterministic"
    ok, _ = grounding.check(out, facts + [fallback])
    return (out, "llm") if ok and out.strip() else (fallback, "deterministic")
