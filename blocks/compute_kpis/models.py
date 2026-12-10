"""Validated local input rows and customer KPI output shapes."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Customer(StrictModel):
    customer_id: str
    employment_type: Literal["salaried", "self_employed"]


class Account(StrictModel):
    account_id: str
    customer_id: str
    joint_with: str | None
    type: Literal["current", "savings", "mortgage", "personal_loan"]
    opened_on: dt.date

    def holders(self) -> set[str]:
        return {self.customer_id} | ({self.joint_with} if self.joint_with else set())


class Transaction(StrictModel):
    txn_id: str
    account_id: str
    date: dt.date
    amount: Decimal = Field(gt=0, allow_inf_nan=False)
    direction: Literal["credit", "debit"]
    balance_after: Decimal = Field(ge=0, allow_inf_nan=False)
    description: str
    category: Literal[
        "salary",
        "business_income",
        "other_income",
        "rent",
        "home_loan_payment",
        "loan_payment",
        "card_payment",
        "own_transfer",
        "groceries",
        "utilities",
        "dining_shopping",
        "travel",
        "gambling",
        "property_related",
        "cash",
        "other",
    ]


class BureauSummary(StrictModel):
    customer_id: str
    score_band: Literal["A", "B", "C", "D", "E"]
    defaults_24m: int = Field(ge=0)


class BureauLoan(StrictModel):
    customer_id: str
    lender: str
    product: Literal["home_loan", "personal_loan", "auto_loan", "card"]
    monthly_payment: Decimal = Field(gt=0, allow_inf_nan=False)
    end_date: dt.date

    def reference(self) -> str:
        return f"{self.customer_id}|{self.lender}|{self.product}|{self.end_date}"


class Evidence(StrictModel):
    source: str
    id: str
    quote: str


class MonthlyAmount(StrictModel):
    month: str
    amount: Decimal


class SavingsBalance(StrictModel):
    month: str
    balance: Decimal


class CreditCandidate(StrictModel):
    txn_id: str
    account_id: str
    date: dt.date
    amount: Decimal
    category: str
    description: str


class LoanCandidate(StrictModel):
    id: str
    lender: str
    product: str
    monthly_payment: Decimal
    end_date: dt.date


class CustomerKpis(StrictModel):
    customer_id: str
    employment_type: Literal["salaried", "self_employed"]
    net_monthly_income: Decimal
    existing_obligations: Decimal
    salary_months_12: int
    income_swing_flag: bool
    max_monthly_income_deviation_pct: Decimal
    savings_balance_series_13m: list[SavingsBalance]
    savings_rise_months: int
    savings_delta_12m: Decimal
    rent_months_ok_12: int
    rent_ratio_min: Decimal | None
    property_count_6m: int
    loan_ending_flag: bool
    has_bank_mortgage: bool
    large_credit_candidates: list[CreditCandidate]
    gift_candidates: list[CreditCandidate]
    score_band: Literal["A", "B", "C", "D", "E"] | None
    defaults_24m: int | None
    monthly_income_series_6m: list[MonthlyAmount]
    monthly_rent_series_12m: list[MonthlyAmount]
    loan_ending_candidates: list[LoanCandidate]
    evidence: list[Evidence]
    evidence_complete: bool
    evidence_issues: list[str]
