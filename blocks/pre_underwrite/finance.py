"""Exact fixed-policy parameters and conservative EMI inversion."""

from __future__ import annotations

import calendar
import datetime as dt
from decimal import ROUND_FLOOR, Decimal, localcontext
from typing import Any

FIXED = {
    "dti_max_pct": Decimal("45"),
    "stress_rate_pct": Decimal("10.5"),
    "tenor_years": Decimal("20"),
    "salary_months": Decimal("12"),
    "income_swing_pct": Decimal("30"),
    "large_credit_multiple": Decimal("3"),
    "large_credit_inr": Decimal("500000"),
}


def validate_metadata(meta: dict[str, Any]) -> dt.date:
    params = meta.get("params", {})

    for key, expected in FIXED.items():
        value = Decimal(str(params.get(key, "NaN")))
        if not value.is_finite() or value != expected:
            raise ValueError(f"Missing or conflicting fixed metadata parameter {key}")

    if not isinstance(params.get("bank_name"), str) or not params["bank_name"].strip():
        raise ValueError("Metadata requires params.bank_name")

    day = dt.date.fromisoformat(str(meta["as_of_date"]))

    if day.day != calendar.monthrange(day.year, day.month)[1]:
        raise ValueError("as_of_date must be a calendar month end")
    return day


def month_start(day: dt.date, months_back: int) -> dt.date:
    ordinal = day.year * 12 + day.month - 1 - months_back
    year, month = divmod(ordinal, 12)
    return dt.date(year, month + 1, 1)


def max_loan(income: Decimal, obligations: Decimal) -> int:
    if not income.is_finite() or not obligations.is_finite():
        raise ValueError("Income and obligations must be finite")
    if income < 0 or obligations < 0:
        raise ValueError("Income and obligations must be non-negative")
    with localcontext() as context:
        context.prec = 60
        budget = income * FIXED["dti_max_pct"] / 100 - obligations
        if budget <= 0:
            return 0
        rate = FIXED["stress_rate_pct"] / 1200
        growth = (1 + rate) ** 240
        factor = rate * growth / (growth - 1)
        principal = int((budget / factor).to_integral_value(rounding=ROUND_FLOOR))
        while Decimal(principal) * factor > budget:
            principal -= 1
        while Decimal(principal + 1) * factor <= budget:
            principal += 1
        return principal
