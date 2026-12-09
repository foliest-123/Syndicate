"""Ordered description rules; no generator labels or merchant-ID shortcuts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import cast

from .categories import Category
from .constants import (
    BUSINESS_INCOME_PATTERN,
    CASH_PATTERN,
    DEBIT_CATEGORY_PATTERNS,
    GAMBLING_PATTERN,
    GENERIC_LOAN_PATTERN,
    INSTRUCTION_MARKER_PATTERN,
    OTHER_INCOME_PATTERN,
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


def classify(
    description: str,
    direction: str,
    employer_patterns: list[re.Pattern[str]],
    own_transfer_verified: bool,
) -> RuleMatch:
    """Classify a transaction using ordered description rules."""

    normalized_description = normalise(description)

    # Ignore appended instruction markers during rule matching.
    normalized_description = re.split(
        INSTRUCTION_MARKER_PATTERN, normalized_description, maxsplit=1
    )[0]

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

    for category, debit_pattern in DEBIT_CATEGORY_PATTERNS:
        if re.search(debit_pattern, normalized_description):
            return RuleMatch(
                cast(Category, category), 0.95, "specific debit description"
            )

    if re.search(GENERIC_LOAN_PATTERN, normalized_description):
        return RuleMatch(
            "loan_payment", 0.55, "instalment without loan-product evidence"
        )

    return RuleMatch("other", 0.25, "unresolved debit")
