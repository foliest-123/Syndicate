"""Ordered description rules; no generator labels or merchant-ID shortcuts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import cast

from .categories import Category
from .constants import (
    AMBIGUOUS_DEBIT_PATTERNS,
    AMBIGUOUS_RULE_CONFIDENCE,
    BUSINESS_INCOME_PATTERN,
    CASH_PATTERN,
    DEBIT_CATEGORY_PATTERNS,
    GAMBLING_PATTERN,
    GENERIC_LOAN_PATTERN,
    INSTRUCTION_MARKER_PATTERN,
    OTHER_INCOME_PATTERN,
    PRIORITY_DEBIT_CATEGORIES,
    SOCIETY_MAINTENANCE_PATTERN,
    STRONG_RULE_CONFIDENCE,
    UNVERIFIED_SALARY_PATTERN,
)


@dataclass(frozen=True)
class RuleMatch:
    category: Category
    confidence: float
    reason: str


def normalise(description: str) -> str:
    """Convert the description to uppercase and remove extra spaces."""

    return " ".join(description.upper().split())


def trusted_description(description: str) -> str:
    """Discard instruction-like suffixes for rules and model observations."""
    return re.split(INSTRUCTION_MARKER_PATTERN, normalise(description), maxsplit=1)[
        0
    ].strip()


def classify_debit(description: str) -> RuleMatch:
    """Keep explicit payments; route broad or conflicting activity cues to review."""
    matches = [
        cast(Category, category)
        for category, pattern in DEBIT_CATEGORY_PATTERNS
        if re.search(pattern, description)
    ]
    if re.search(SOCIETY_MAINTENANCE_PATTERN, description):
        return RuleMatch(
            "utilities", STRONG_RULE_CONFIDENCE, "society maintenance, not rent"
        )
    for category in matches:
        if category in PRIORITY_DEBIT_CATEGORIES:
            return RuleMatch(
                category, STRONG_RULE_CONFIDENCE, "explicit financial payment"
            )
    if len(matches) == 1:
        return RuleMatch(
            matches[0], STRONG_RULE_CONFIDENCE, "specific debit description"
        )
    if matches:
        return RuleMatch(
            matches[0], AMBIGUOUS_RULE_CONFIDENCE, "conflicting activity descriptions"
        )
    if re.search(GENERIC_LOAN_PATTERN, description):
        return RuleMatch(
            "loan_payment",
            AMBIGUOUS_RULE_CONFIDENCE,
            "instalment without loan-product evidence",
        )
    for ambiguous_category, pattern in AMBIGUOUS_DEBIT_PATTERNS:
        if re.search(pattern, description):
            return RuleMatch(
                cast(Category, ambiguous_category),
                AMBIGUOUS_RULE_CONFIDENCE,
                "broad merchant wording needs review",
            )
    return RuleMatch("other", 0.25, "unresolved debit")


def classify(
    description: str,
    direction: str,
    employer_patterns: list[re.Pattern[str]],
    own_transfer_verified: bool,
) -> RuleMatch:
    """Classify a transaction using ordered description rules."""

    normalized_description = trusted_description(description)

    if own_transfer_verified:
        return RuleMatch(
            "own_transfer", 1.0, "named shared-holder account and matching opposite leg"
        )

    if direction == "credit":
        for employer_pattern in employer_patterns:
            if employer_pattern.search(normalized_description):
                return RuleMatch(
                    "salary",
                    0.99,
                    "named employer, including historical employers and bonuses",
                )

    if re.search(CASH_PATTERN, normalized_description):
        return RuleMatch("cash", 0.99, "cash channel")

    if re.search(GAMBLING_PATTERN, normalized_description):
        return RuleMatch("gambling", 0.96, "gambling merchant/activity")

    if direction == "credit":
        if re.search(OTHER_INCOME_PATTERN, normalized_description):
            return RuleMatch("other_income", 0.98, "non-earned external income")

        if re.search(BUSINESS_INCOME_PATTERN, normalized_description):
            return RuleMatch("business_income", 0.95, "business receipt")

        if re.search(UNVERIFIED_SALARY_PATTERN, normalized_description):
            return RuleMatch(
                "other_income",
                0.25,
                "unresolved salary wording without a named employer",
            )

        return RuleMatch("other_income", 0.25, "unresolved external credit")

    return classify_debit(normalized_description)
