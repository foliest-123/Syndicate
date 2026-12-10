"""Focused KPI checks authored for the user to run; not executed here."""

import datetime as dt
import json
from decimal import Decimal

import pytest

from contract.block import BlockContext, make_context

from .block import ComputeKpis, ComputeKpisInput
from .calculations import (
    calculate_income_metrics,
    calculate_loan_metrics,
    calculate_savings_metrics,
    collect_credit_candidates,
)
from .models import Account, BureauLoan, Transaction

AS_OF = dt.date(2026, 11, 30)


def transaction(
    txn_id: str,
    day: dt.date,
    amount: str,
    category: str = "business_income",
    balance: str = "1000",
    description: str = "Client invoice",
) -> Transaction:
    return Transaction.model_validate(
        {
            "txn_id": txn_id,
            "account_id": "AC00001",
            "date": day,
            "amount": amount,
            "direction": "credit",
            "balance_after": balance,
            "description": description,
            "category": category,
        }
    )


def sample_context() -> BlockContext:
    ctx = make_context()
    ctx.store.meta = {
        "statement": 2,
        "as_of_date": AS_OF.isoformat(),
        "params": {
            "dti_max_pct": 45,
            "stress_rate_pct": 10.5,
            "tenor_years": 20,
            "salary_months": 12,
            "income_swing_pct": 30,
            "large_credit_multiple": 3,
            "large_credit_inr": 500000,
            "bank_name": "Example Bank",
        },
    }
    ctx.store.load_rows(
        "raw.customers",
        [
            {"customer_id": "CU0001", "employment_type": "salaried", "city": "Mumbai"},
            {"customer_id": "CU0002", "employment_type": "salaried", "city": "Delhi"},
        ],
    )
    ctx.store.load_rows(
        "raw.accounts",
        [
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "joint_with": "CU0002",
                "type": "savings",
                "opened_on": dt.date(2025, 1, 1),
            }
        ],
    )
    ctx.store.load_rows(
        "raw.bureau_summary",
        [
            {"customer_id": "CU0001", "score_band": "A", "defaults_24m": 0},
            {"customer_id": "CU0002", "score_band": "B", "defaults_24m": 0},
        ],
    )
    ctx.store.load_rows(
        "raw.bureau_loans",
        [
            {
                "customer_id": "CU0001",
                "lender": "Other Bank",
                "product": "home_loan",
                "monthly_payment": 10000,
                "end_date": dt.date(2027, 11, 30),
            },
            {
                "customer_id": "CU0002",
                "lender": "Other Bank",
                "product": "auto_loan",
                "monthly_payment": 5000,
                "end_date": AS_OF,
            },
        ],
    )
    dates = [dt.date(2025, 12, 20)] + [
        dt.date(2026, month, 20) for month in range(1, 12)
    ]
    rows = []
    balance = 0
    for index, day in enumerate(dates):
        balance += 80000
        rows.append(
            {
                "txn_id": f"TX{index * 2:08d}",
                "account_id": "AC00001",
                "date": day,
                "amount": 80000,
                "direction": "credit",
                "balance_after": balance,
                "description": "SAL/OLD EMPLOYER" if index < 6 else "SAL/NEW EMPLOYER",
                "category": "salary",
            }
        )
        balance -= 25000
        rows.append(
            {
                "txn_id": f"TX{index * 2 + 1:08d}",
                "account_id": "AC00001",
                "date": day,
                "amount": 25000,
                "direction": "debit",
                "balance_after": balance,
                "description": "HOUSE RENT",
                "category": "rent",
            }
        )
    ctx.store.write("clean.transactions", rows)
    return ctx


def test_customer_coverage_joint_income_and_obligations() -> None:
    ctx = sample_context()
    result = ComputeKpis().run(ComputeKpisInput(), ctx)
    assert result.output.customer_count == 2
    rows = ctx.store.query("SELECT * FROM kpi.customer ORDER BY customer_id")
    assert [row["net_monthly_income"] for row in rows] == [80000, 80000]
    assert [row["existing_obligations"] for row in rows] == [10000, 0]
    assert [row["salary_months_12"] for row in rows] == [12, 12]
    assert all(row["rent_months_ok_12"] == 12 for row in rows)
    assert all(row["savings_rise_months"] == 12 for row in rows)
    assert all(len(json.loads(row["savings_balance_series_13m"])) == 13 for row in rows)
    assert rows[0]["loan_ending_flag"] is True
    assert rows[1]["loan_ending_flag"] is False
    assert (
        ctx.store.query("SELECT COUNT(*) AS n FROM clean.account_holders")[0]["n"] == 2
    )
    assert ctx.store.query("SELECT COUNT(*) AS n FROM clean.transactions")[0]["n"] == 24


@pytest.mark.parametrize(
    ("amounts", "expected"),
    [
        (["130", "100", "100", "100", "100", "70"], False),
        (["131", "100", "100", "100", "100", "69"], True),
        (["0", "0", "0", "0", "0", "0"], False),
    ],
)
def test_income_swing_exact_threshold_and_zero_income(
    amounts: list[str], expected: bool
) -> None:
    rows = [
        transaction(f"TX{i}", dt.date(2026, 6 + i, 1), amount)
        for i, amount in enumerate(amounts)
        if Decimal(amount) > 0
    ]
    result = calculate_income_metrics(rows, AS_OF, "self_employed", Decimal(30))
    assert result.swing is expected
    assert len(result.series) == 6


def test_zero_income_has_no_rent_ratio_and_no_divide_by_zero() -> None:
    ctx = sample_context()
    ctx.store.write_query(
        "clean.transactions", "SELECT * FROM clean.transactions WHERE FALSE"
    )
    ComputeKpis().run(ComputeKpisInput(), ctx)
    for row in ctx.store.query("SELECT * FROM kpi.customer"):
        assert row["net_monthly_income"] == 0
        assert row["salary_months_12"] == 0
        assert row["rent_ratio_min"] is None
        # Literal inclusive rent threshold is zero; do not invent an income rule here.
        assert row["rent_months_ok_12"] == 12


def test_savings_same_day_order_carry_forward_and_zero_opening() -> None:
    account = Account(
        account_id="AC00001",
        customer_id="CU0001",
        joint_with="",
        type="savings",
        opened_on=dt.date(2025, 1, 1),
    )
    rows = [
        transaction("TX1", dt.date(2026, 1, 31), "100", balance="100"),
        transaction("TX2", dt.date(2026, 1, 31), "200", balance="300"),
    ]
    result = calculate_savings_metrics([account], {"AC00001": rows}, AS_OF)
    assert result.series[0].balance == 0
    assert result.series[-1].balance == 300
    assert result.rise_months == 1
    assert {item.id for item in result.evidence} == {"TX2"}


@pytest.mark.parametrize(
    ("income_amount", "credit_amount", "expected"),
    [
        ("100000", "300000", False),
        ("100000", "300000.01", True),
        ("200000", "500000", False),
        ("200000", "500000.01", True),
    ],
)
def test_large_credit_strict_boundaries(
    income_amount: str, credit_amount: str, expected: bool
) -> None:
    income_rows = [
        transaction(f"I{i}", dt.date(2026, 6 + i, 1), income_amount) for i in range(6)
    ]
    income = calculate_income_metrics(income_rows, AS_OF, "self_employed", Decimal(30))
    candidate = transaction("BIG", dt.date(2026, 11, 2), credit_amount, "other_income")
    large, _ = collect_credit_candidates(
        [candidate], AS_OF, income, Decimal(3), Decimal(500000)
    )
    assert bool(large) is expected


def test_small_gift_and_own_transfer_exclusion() -> None:
    earned = [transaction(f"I{i}", dt.date(2026, 6 + i, 1), "80000") for i in range(6)]
    income = calculate_income_metrics(earned, AS_OF, "self_employed", Decimal(30))
    rows = [
        transaction(
            "GIFT",
            dt.date(2026, 11, 2),
            "100",
            "other_income",
            description="GIFT FROM MAMA",
        ),
        transaction(
            "SELF",
            dt.date(2026, 11, 2),
            "900000",
            "own_transfer",
            description="TRF/SELF",
        ),
    ]
    large, gifts = collect_credit_candidates(
        rows, AS_OF, income, Decimal(3), Decimal(500000)
    )
    assert not large
    assert [row.txn_id for row in gifts] == ["GIFT"]


def test_external_loan_window_and_joint_mortgage() -> None:
    account = Account(
        account_id="AC00001",
        customer_id="CU0001",
        joint_with="CU0002",
        type="mortgage",
        opened_on=dt.date(2025, 1, 1),
    )
    loans = [
        BureauLoan(
            customer_id="CU0001",
            lender="Other Bank",
            product="home_loan",
            monthly_payment=100,
            end_date=end,
        )
        for end in [AS_OF, dt.date(2027, 11, 30), dt.date(2027, 12, 1)]
    ]
    result = calculate_loan_metrics([account], loans, AS_OF, "Example Bank")
    assert result.obligations == 200
    assert len(result.ending) == 1
    assert result.has_bank_mortgage is True


def test_city_shuffle_does_not_change_kpis() -> None:
    first = sample_context()
    second = sample_context()
    second.store.load_rows(
        "raw.customers",
        [
            {"customer_id": "CU0001", "employment_type": "salaried", "city": "Delhi"},
            {"customer_id": "CU0002", "employment_type": "salaried", "city": "Mumbai"},
        ],
    )
    ComputeKpis().run(ComputeKpisInput(), first)
    ComputeKpis().run(ComputeKpisInput(), second)
    assert first.store.query(
        "SELECT * FROM kpi.customer ORDER BY customer_id"
    ) == second.store.query("SELECT * FROM kpi.customer ORDER BY customer_id")


def test_invalid_metadata_fails_before_computation() -> None:
    ctx = sample_context()
    ctx.store.meta["params"]["income_swing_pct"] = 35
    with pytest.raises(ValueError, match="income_swing_pct"):
        ComputeKpis().run(ComputeKpisInput(), ctx)
