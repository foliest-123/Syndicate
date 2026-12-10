"""Parse supplied policy clauses and retrieve them with an in-memory BM25 index."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from . import constants as const


@dataclass(frozen=True)
class Clause:
    ref: str
    text: str


class Policy:
    def __init__(
        self,
        text: str,
        *,
        k1: float = const.BM25_K1,
        b: float = const.BM25_B,
    ) -> None:
        self._validate_bm25_parameters(k1, b)

        self.k1 = k1
        self.b = b
        self._stop_words = frozenset(const.STOP_WORDS)
        self.clauses = self._parse_numbered_clauses(text)

        self._build_search_index()

    @staticmethod
    def _validate_bm25_parameters(k1: float, b: float) -> None:
        """Reject invalid term-saturation and document-length settings."""
        if not math.isfinite(k1) or k1 <= 0:
            raise ValueError("BM25 k1 must be finite and greater than zero")

        if not math.isfinite(b) or not 0 <= b <= 1:
            raise ValueError("BM25 b must be finite and between zero and one")

    @staticmethod
    def _parse_numbered_clauses(text: str) -> dict[str, Clause]:
        """Keep original clause IDs/text and reject missing or duplicate IDs."""
        matches = list(re.finditer(const.CLAUSE_START_PATTERN, text))
        clauses: dict[str, Clause] = {}

        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)

            body = re.split(const.SECTION_HEADING_PATTERN, text[match.end() : end])[
                0
            ].strip()

            ref = match.group(1)

            if ref in clauses:
                raise ValueError(f"Duplicate policy clause {ref}")

            clauses[ref] = Clause(ref, body)

        if not clauses:
            raise ValueError("Supplied policy has no numbered §n.m clauses")

        return clauses

    def _tokenize_text(self, text: str) -> list[str]:
        """Normalise case/grouped amounts; retain decimals and meaningful terms."""
        normalised = re.sub(
            const.GROUPED_NUMBER_PATTERN,
            lambda match: match.group(0).replace(",", ""),
            text.lower(),
        )

        return [
            token
            for token in re.findall(const.TOKEN_PATTERN, normalised)
            if token not in self._stop_words
        ]

    def _build_search_index(self) -> None:
        """Index each clause once with term counts, document lengths and postings."""
        self._term_counts: dict[str, Counter[str]] = {}
        self._document_lengths: dict[str, int] = {}
        self._document_frequencies: Counter[str] = Counter()
        self._postings: dict[str, set[str]] = defaultdict(set)

        for ref, clause in self.clauses.items():
            tokens = self._tokenize_text(clause.text)
            counts = Counter(tokens)

            self._term_counts[ref] = counts
            self._document_lengths[ref] = len(tokens)
            self._document_frequencies.update(counts.keys())

            for term in counts:
                self._postings[term].add(ref)

        self._average_document_length = sum(self._document_lengths.values()) / len(
            self.clauses
        )

    def _inverse_document_frequency(self, term: str) -> float:
        """Rare policy terms receive more weight than terms in many clauses."""
        document_count = len(self.clauses)
        frequency = self._document_frequencies[term]
        smoothing = const.BM25_IDF_SMOOTHING

        return math.log1p(
            (document_count - frequency + smoothing) / (frequency + smoothing)
        )

    def _score_clause(self, ref: str, query_terms: set[str]) -> float:
        """BM25 with term-frequency saturation and clause-length normalisation."""
        if not self._average_document_length:
            return 0.0

        counts = self._term_counts[ref]
        length_ratio = self._document_lengths[ref] / self._average_document_length

        length_penalty = self.k1 * (1 - self.b + self.b * length_ratio)
        score = 0.0

        for term in sorted(query_terms):
            frequency = counts[term]

            if frequency:
                score += self._inverse_document_frequency(term) * (
                    frequency * (self.k1 + 1) / (frequency + length_penalty)
                )

        return score

    def _rank_matching_clauses(
        self,
        query_terms: set[str],
    ) -> list[tuple[float, Clause]]:
        """Only score matching documents; use clause reference to break ties."""
        candidates: set[str] = set()

        for term in query_terms:
            candidates.update(self._postings.get(term, set()))

        scored = [
            (self._score_clause(ref, query_terms), self.clauses[ref])
            for ref in candidates
        ]

        scored.sort(key=lambda item: (-item[0], item[1].ref))

        return [(score, clause) for score, clause in scored if score > 0]

    def search(
        self, query: str, limit: int = const.DEFAULT_SEARCH_LIMIT
    ) -> list[Clause]:
        """Return up to limit BM25 matches, preserving the existing tool interface."""
        if limit <= 0:
            return []

        # Exact references are lookups, not similarity queries.
        reference = query.strip()

        if reference in self.clauses:
            return [self.clauses[reference]]

        query_terms = set(self._tokenize_text(query))

        if not query_terms:
            return []

        return [
            clause for _, clause in self._rank_matching_clauses(query_terms)[:limit]
        ]

    def for_rule(self, rule: str) -> list[Clause]:
        """Find every rule-supporting clause by existing deterministic wording cues.

        This is separate from agent BM25 search: complete rule citation coverage
        must not be truncated to a top-k retrieval result.
        """
        clauses = [
            clause
            for clause in self.clauses.values()
            if re.search(const.RULE_CLAUSE_PATTERNS[rule], clause.text, re.IGNORECASE)
        ]

        if not clauses:
            raise ValueError(f"No supporting clause found for policy rule {rule!r}")

        return clauses
