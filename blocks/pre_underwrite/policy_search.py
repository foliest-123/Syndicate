"""Search over a credit policy's numbered clauses, fully local.

Three modes, so the effect of each part can be measured on the same queries:

- "lexical": BM25 over clause words.
- "hybrid": BM25 fused with character-trigram TF-IDF similarity (catches
  "obligation" vs "obligations", "self employed" vs "self-employed") by
  reciprocal rank fusion.
- "hybrid_rerank": hybrid, then the top candidates are reranked by phrase overlap
  with the query and by specificity: a clause that states one rule beats an
  overview clause that lists several (such as "apply intent, then no-offer,
  then referral rules").

Policies differ between teams in numbering and wording, so clauses are always
found by search, never by a fixed number.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Literal

SearchMode = Literal["lexical", "hybrid", "hybrid_rerank"]

CLAUSE_LINE = re.compile(r"^(§\d+\.\d+)\s+(.*)$")
WORD = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)*%?")
STOP = {
    "a", "an", "and", "any", "are", "as", "at", "be", "by", "for", "from", "has",
    "in", "is", "it", "its", "of", "on", "or", "the", "their", "than", "that",
    "this", "to", "when", "whose", "with", "who", "which", "will", "not", "no",
}  # fmt: skip
# Words that each name one policy rule. A clause hitting many groups is an
# overview; reranking prefers the specific clause.
RULE_CUES: dict[str, tuple[str, ...]] = {
    "intent": ("intent", "signal"),
    "mortgage": ("mortgage",),
    "income": ("net monthly income", "average"),
    "obligations": ("obligation",),
    "dti": ("debt-to-income", "stress", "tenor"),
    "salary": ("salary credit", "salaried"),
    "swing": ("self-employed", "self employed"),
    "large": ("large credit", "5,00,000", "times net monthly income"),
    "gift": ("gift",),
    "bureau": ("default", "score band d", "d or e"),
    "rate": ("rate band",),
}
RRF_K = 60
# Banking vocabulary: a query term on the left also searches the words on the
# right. Generic lending terms, not tied to one policy's wording.
GLOSSARY: dict[str, str] = {
    "emi": "instalment monthly payment obligation loan",
    "emis": "instalment monthly payment obligation loan",
    "dti": "debt-to-income debt income 45%",
    "debt": "obligation payment debt-to-income",
    "lend": "loan maximum",
    "borrow": "loan maximum",
    "present": "gift",
    "gifted": "gift",
    "deposit": "credit",
    "unexplained": "source named",
    "business owner": "self-employed",
    "earnings": "income",
    "irregular": "above below swing",
    "missed payments": "default",
    "credit report": "bureau default score band",
    "score": "score band",
    "pricing": "rate band",
    "tier": "band",
    "changed jobs": "employer salary",
    "employee": "salaried salary",
    "home loan with us": "mortgage bank",
    "wanting a home loan": "intent prospect signal",
    "ended": "end date running",
    "first": "order",
    "no room": "maximum loan zero",
    "averaged": "average mean",
    "selling": "sale sold asset buyer",
    "flat": "asset sold",
}


def parse_policy(text: str) -> dict[str, str]:
    """Clause ref -> text. A clause is a paragraph starting with §n.m."""
    clauses: dict[str, str] = {}
    current: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        match = CLAUSE_LINE.match(stripped)
        if match:
            current = match.group(1)
            clauses[current] = match.group(2).strip()
        elif not stripped or stripped.startswith("#"):
            current = None
        elif current is not None:
            clauses[current] += " " + stripped
    return clauses


def _words(text: str) -> list[str]:
    out = []
    for word in WORD.findall(text.lower()):
        if word in STOP:
            continue
        if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.append(word)
    return out


def _trigrams(text: str) -> Counter[str]:
    squashed = " " + re.sub(r"[^a-z0-9%]+", " ", text.lower()).strip() + " "
    return Counter(squashed[i : i + 3] for i in range(len(squashed) - 2))


@dataclass(frozen=True)
class Hit:
    ref: str
    text: str
    score: float


class PolicyIndex:
    """Build once per policy, search many times."""

    def __init__(self, clauses: dict[str, str]) -> None:
        self.clauses = dict(clauses)
        self.refs = list(self.clauses)
        self._docs = [_words(self.clauses[r]) for r in self.refs]
        self._avg = sum(len(d) for d in self._docs) / max(1, len(self._docs))
        df: Counter[str] = Counter()
        for doc in self._docs:
            df.update(set(doc))
        n = len(self._docs)
        self._idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}
        grams = [_trigrams(self.clauses[r]) for r in self.refs]
        gdf: Counter[str] = Counter()
        for g in grams:
            gdf.update(set(g))
        self._gidf = {g: math.log((1 + n) / (1 + c)) + 1 for g, c in gdf.items()}
        self._gvec = [self._weigh(g) for g in grams]

    @classmethod
    def from_text(cls, text: str) -> PolicyIndex:
        return cls(parse_policy(text))

    def _weigh(self, grams: Counter[str]) -> dict[str, float]:
        vec = {g: c * self._gidf.get(g, 1.0) for g, c in grams.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {g: v / norm for g, v in vec.items()}

    def _bm25(self, query: str) -> list[float]:
        terms = _words(query)
        scores = []
        for doc in self._docs:
            tf = Counter(doc)
            score = 0.0
            for t in terms:
                if t not in tf:
                    continue
                f = tf[t]
                denom = f + 1.2 * (1 - 0.75 + 0.75 * len(doc) / self._avg)
                score += self._idf.get(t, 0.0) * f * 2.2 / denom
            scores.append(score)
        return scores

    def _dense(self, query: str) -> list[float]:
        q = self._weigh(_trigrams(query))
        return [sum(w * d.get(g, 0.0) for g, w in q.items()) for d in self._gvec]

    def search(
        self, query: str, *, k: int = 3, mode: SearchMode = "hybrid_rerank"
    ) -> list[Hit]:
        if not self.refs:
            return []
        if mode == "lexical":
            lexical = self._bm25(query)
            order = sorted(range(len(self.refs)), key=lambda i: (-lexical[i], i))
            return [
                Hit(self.refs[i], self.clauses[self.refs[i]], lexical[i])
                for i in order[:k]
                if lexical[i] > 0
            ]
        query = expand(query)
        lexical = self._bm25(query)
        dense = self._dense(query)
        fused = [0.0] * len(self.refs)
        for scores in (lexical, dense):
            ranked = sorted(range(len(self.refs)), key=lambda i: (-scores[i], i))
            for rank, i in enumerate(ranked):
                if scores[i] > 0:
                    fused[i] += 1.0 / (RRF_K + rank + 1)
        order = sorted(range(len(self.refs)), key=lambda i: (-fused[i], i))
        if mode == "hybrid":
            return [
                Hit(self.refs[i], self.clauses[self.refs[i]], fused[i])
                for i in order[:k]
                if fused[i] > 0
            ]
        top = [i for i in order[: max(k, 6)] if fused[i] > 0]
        rescored = {
            i: fused[i] * 60 + self._rerank(query, self.clauses[self.refs[i]])
            for i in top
        }
        best = sorted(top, key=lambda i: (-rescored[i], i))
        return [
            Hit(self.refs[i], self.clauses[self.refs[i]], rescored[i]) for i in best[:k]
        ]

    @staticmethod
    def _rerank(query: str, text: str) -> float:
        q, t = query.lower(), text.lower()
        q_words = _words(q)
        pairs = {" ".join(p) for p in zip(q_words, q_words[1:], strict=False)}
        t_words = _words(t)
        t_pairs = {" ".join(p) for p in zip(t_words, t_words[1:], strict=False)}
        phrase = len(pairs & t_pairs) / max(1, len(pairs))
        numbers = {w for w in q_words if any(ch.isdigit() for ch in w)}
        number_hit = (
            len(numbers & set(t_words)) / max(1, len(numbers)) if numbers else 0
        )
        q_groups = {g for g, cues in RULE_CUES.items() if any(c in q for c in cues)}
        t_groups = {g for g, cues in RULE_CUES.items() if any(c in t for c in cues)}
        shared = len(q_groups & t_groups)
        extra = len(t_groups - q_groups)
        return 1.0 * phrase + 0.5 * number_hit + 0.6 * shared - 0.35 * extra


def expand(query: str) -> str:
    """The query plus the glossary words for any banking term it contains."""
    lowered = f" {query.lower()} "
    extra = [words for term, words in GLOSSARY.items() if f" {term} " in lowered]
    return " ".join([query, *extra])


# One query per rule the underwriter cites. Natural wording, not a clause number.
RULE_QUERIES: dict[str, str] = {
    "intent": "home-loan intent: at least two of the four signals savings, rent, loan ending, property",
    "mortgage": "customer already holds a mortgage account at the Bank so is not a new prospect",
    "net_income": "net monthly income is the average of salary and business income credits over 6 months",
    "obligations": "existing monthly obligations are the payments of loans whose end date is after the decision date",
    "dti": "debt-to-income may not exceed 45%; maximum loan from the EMI at the 10.5% stress rate over 20 years",
    "salary_history": "a salaried applicant needs salary credits in each of the last 12 months",
    "income_swing": "self-employed applicant referred when a month's income is more than 30% above or below net monthly income",
    "large_credit": "refer a single large credit over 3 times net monthly income or over INR 5,00,000 unless its description names the source",
    "gift": "a credit described as a gift is always referred",
    "bureau": "no offer with a default in the last 24 months or score band D or E",
    "zero_max_loan": "no offer when the maximum loan is zero or less",
    "rate_band": "score bands A, B and C give rate bands 1, 2 and 3",
    "order": "order of application: intent first, then no-offer rules, then referral rules, then offer",
}
