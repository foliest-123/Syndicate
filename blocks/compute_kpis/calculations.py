"""Small deterministic calculations; no database, model or other-block imports."""

from __future__ import annotations

import calendar
import datetime as dt
import re
from bisect import bisect_right
from dataclasses import dataclass
from decimal import Decimal

from . import constants as const
from .models import (
    Account,
    BureauLoan,
    CreditCandidate,
    Evidence,
    LoanCandidate,
    MonthlyAmount,
    SavingsBalance,
    Transaction,
)


def month_start(as_of: dt.date, months_back: int) -> dt.date:
    ordinal = as_of.year * 12 + as_of.month - 1 - months_back
    year, month = divmod(ordinal, 12)

    return dt.date(year, month + 1, 1)


def calendar_months(as_of: dt.date, count: int) -> list[dt.date]:
    return [month_start(as_of, back) for back in reversed(range(count))]


def month_end(month: dt.date) -> dt.date:
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


@dataclass(frozen=True)
class IncomeMetrics:
    total: Decimal
    average: Decimal
    salary_months: int
    swing: bool
    max_deviation_pct: Decimal
    series: list[MonthlyAmount]


def calculate_income_metrics(
    transactions: list[Transaction],
    as_of: dt.date,
    employment_type: str,
    swing_pct: Decimal,
) -> IncomeMetrics:
    monthly = {
        month: Decimal(0) for month in calendar_months(as_of, const.INCOME_MONTHS)
    }
    salary_months = set()

    for row in transactions:
        if row.direction != "credit":
            continue

        if row.category == "salary" and row.date >= month_start(
            as_of, const.HISTORY_MONTHS - 1
        ):
            salary_months.add(row.date.replace(day=1))

        month = row.date.replace(day=1)

        if month in monthly and row.category in ("salary", "business_income"):
            monthly[month] += row.amount

    total = sum(monthly.values(), Decimal(0))
    average = total / const.INCOME_MONTHS

    # Compare cross-products so a repeating mean cannot change exact thresholds.
    deviations = [
        abs(value * const.INCOME_MONTHS - total) for value in monthly.values()
    ]

    swing = employment_type == "self_employed" and any(
        deviation * 100 > total * swing_pct for deviation in deviations
    )

    maximum = max(deviations) * 100 / total if total else Decimal(0)

    return IncomeMetrics(
        total,
        average,
        len(salary_months),
        swing,
        maximum,
        [
            MonthlyAmount(month=month.strftime("%Y-%m"), amount=amount)
            for month, amount in monthly.items()
        ],
    )


@dataclass(frozen=True)
class RentMetrics:
    months_ok: int
    minimum_ratio: Decimal | None
    series: list[MonthlyAmount]


def calculate_rent_metrics(
    transactions: list[Transaction],
    as_of: dt.date,
    income: IncomeMetrics,
) -> RentMetrics:
    monthly = {
        month: Decimal(0) for month in calendar_months(as_of, const.HISTORY_MONTHS)
    }

    for row in transactions:
        month = row.date.replace(day=1)

        if row.direction == "debit" and row.category == "rent" and month in monthly:
            monthly[month] += row.amount

    months_ok = sum(
        amount * const.INCOME_MONTHS * 100 >= income.total * const.RENT_MIN_PCT
        for amount in monthly.values()
    )

    # Ratio is a fraction: 0.25 means 25%. Zero income has no defined ratio.
    minimum = (
        min(monthly.values()) * const.INCOME_MONTHS / income.total
        if income.total
        else None
    )

    return RentMetrics(
        months_ok,
        minimum,
        [
            MonthlyAmount(month=month.strftime("%Y-%m"), amount=amount)
            for month, amount in monthly.items()
        ],
    )


@dataclass(frozen=True)
class SavingsMetrics:
    series: list[SavingsBalance]
    rise_months: int
    delta: Decimal
    evidence: list[Evidence]


def calculate_savings_metrics(
    accounts: list[Account],
    by_account: dict[str, list[Transaction]],
    as_of: dt.date,
) -> SavingsMetrics:
    months = calendar_months(as_of, const.SAVINGS_SNAPSHOTS)
    balances = [Decimal(0) for _ in months]
    selected: dict[str, Transaction] = {}

    for account in accounts:
        if account.type != "savings":
            continue

        history = by_account.get(account.account_id, [])
        dates = [row.date for row in history]

        for index, month in enumerate(months):
            cutoff = month_end(month)
            position = bisect_right(dates, cutoff) - 1

            if position >= 0:
                row = history[position]
                balances[index] += row.balance_after
                selected[row.txn_id] = row

            # SCHEMA.md: no prior transaction contributes zero, not an invented balance.

    return SavingsMetrics(
        [
            SavingsBalance(
                month=month.strftime("%Y-%m"),
                balance=balance,
            )
            for month, balance in zip(months, balances, strict=True)
        ],
        sum(
            current > previous
            for previous, current in zip(balances, balances[1:], strict=False)
        ),
        balances[-1] - balances[0],
        [
            Evidence(
                source="transactions.csv",
                id=row.txn_id,
                quote=row.description,
            )
            for row in selected.values()
        ],
    )


@dataclass(frozen=True)
class LoanMetrics:
    obligations: Decimal
    ending: list[LoanCandidate]
    has_bank_mortgage: bool


def calculate_loan_metrics(
    accounts: list[Account],
    loans: list[BureauLoan],
    as_of: dt.date,
    bank_name: str,
) -> LoanMetrics:
    endpoint = dt.date(
        as_of.year + 1,
        as_of.month,
        calendar.monthrange(as_of.year + 1, as_of.month)[1],
    )

    obligations = sum(
        (loan.monthly_payment for loan in loans if loan.end_date > as_of),
        Decimal(0),
    )

    ending = [
        LoanCandidate(
            id=loan.reference(),
            lender=loan.lender,
            product=loan.product,
            monthly_payment=loan.monthly_payment,
            end_date=loan.end_date,
        )
        for loan in loans
        if loan.product == "home_loan"
        and loan.lender != bank_name
        and as_of < loan.end_date <= endpoint
    ]

    return LoanMetrics(
        obligations,
        ending,
        any(account.type == "mortgage" for account in accounts),
    )


def collect_credit_candidates(
    transactions: list[Transaction],
    as_of: dt.date,
    income: IncomeMetrics,
    multiple: Decimal,
    absolute_limit: Decimal,
) -> tuple[list[CreditCandidate], list[CreditCandidate]]:
    large: list[CreditCandidate] = []
    gifts: list[CreditCandidate] = []
    start = month_start(as_of, const.INCOME_MONTHS - 1)

    for row in transactions:
        if row.direction != "credit" or row.date < start:
            continue

        candidate = CreditCandidate(
            txn_id=row.txn_id,
            account_id=row.account_id,
            date=row.date,
            amount=row.amount,
            category=row.category,
            description=row.description,
        )

        if row.category != "own_transfer" and (
            row.amount * const.INCOME_MONTHS > multiple * income.total
            or row.amount > absolute_limit
        ):
            large.append(candidate)

        if re.search(const.GIFT_PATTERN, row.description, re.IGNORECASE):
            gifts.append(candidate)

    return large, gifts


def count_property_payments(
    transactions: list[Transaction],
    as_of: dt.date,
) -> int:
    start = month_start(as_of, const.INCOME_MONTHS - 1)

    return sum(
        row.direction == "debit"
        and row.category == "property_related"
        and row.date >= start
        for row in transactions
    )


def collect_source_evidence(
    customer_id: str,
    accounts: list[Account],
    transactions: list[Transaction],
    loans: list[BureauLoan],
    savings: SavingsMetrics,
    as_of: dt.date,
) -> list[Evidence]:
    evidence = [
        Evidence(
            source="accounts.csv",
            id=a.account_id,
            quote=(
                f"type={a.type}; customer_id={a.customer_id}; "
                f"joint_with={a.joint_with or ''}"
            ),
        )
        for a in accounts
    ]

    start = month_start(as_of, const.HISTORY_MONTHS - 1)

    relevant = {
        row.txn_id: row
        for row in transactions
        if row.date >= start
        and (
            row.category in ("salary", "business_income", "rent", "property_related")
            or row.direction == "credit"
        )
    }

    evidence += [
        Evidence(
            source="transactions.csv",
            id=row.txn_id,
            quote=row.description,
        )
        for row in relevant.values()
    ]

    evidence += savings.evidence

    evidence += [
        Evidence(
            source="bureau_loans.csv",
            id=loan.reference(),
            quote=f"monthly_payment={loan.monthly_payment}; end_date={loan.end_date}",
        )
        for loan in loans
    ]

    unique = {(item.source, item.id): item for item in evidence}

    # The customer evidence exists even when there are no contributing transactions.
    unique[("customers.csv", customer_id)] = Evidence(
        source="customers.csv",
        id=customer_id,
        quote=f"customer_id={customer_id}",
    )

    return [unique[key] for key in sorted(unique)]
