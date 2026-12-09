"""Behaviour tests for compute_kpis on a small hand-built bank."""

from __future__ import annotations

from typing import Any

import pytest

from contract.block import make_context
from contract.store import Store

from .block import ComputeKpis, ComputeKpisInput, month_keys, source_pattern

AS_OF = "2026-11-30"
META = {
    "statement": 2,
    "seed": 1,
    "as_of_date": AS_OF,
    "params": {
        "large_credit_multiple": 3,
        "large_credit_inr": 500000,
        "bank_name": "Vellora Bank",
    },
}
MONTHS = month_keys(__import__("datetime").date(2026, 11, 30), 18)


def build(extra_txns: list[tuple[str, str, float, str, str, str]] = ()) -> Store:  # type: ignore[assignment]
    """CU0001 salaried (current AC1, savings AC2, joint current AC3 with CU0002);
    CU0002 self-employed; CU0003 holds a mortgage at the bank."""
    store = Store()
    store.meta = META
    store.load_rows(
        "raw.customers",
        [
            {"customer_id": "CU0001", "city": "Pune", "employment_type": "salaried",
             "employer_id": "EM001", "months_with_bank": 60},
            {"customer_id": "CU0002", "city": "Kochi", "employment_type": "self_employed",
             "employer_id": "", "months_with_bank": 60},
            {"customer_id": "CU0003", "city": "Delhi", "employment_type": "salaried",
             "employer_id": "EM001", "months_with_bank": 60},
        ],
    )  # fmt: skip
    store.load_rows(
        "raw.accounts",
        [
            {"account_id": "AC1", "customer_id": "CU0001", "type": "current",
             "opened_on": "2020-01-01", "joint_with": None},
            {"account_id": "AC2", "customer_id": "CU0001", "type": "savings",
             "opened_on": "2020-01-01", "joint_with": None},
            {"account_id": "AC3", "customer_id": "CU0001", "type": "current",
             "opened_on": "2020-01-01", "joint_with": "CU0002"},
            {"account_id": "AC4", "customer_id": "CU0003", "type": "mortgage",
             "opened_on": "2020-01-01", "joint_with": None},
        ],
    )  # fmt: skip
    store.load_rows(
        "raw.employers",
        [{"employer_id": "EM001", "name": "Kestrelworks Technologies Pvt Ltd",
          "sector": "it_services"}],
    )  # fmt: skip
    rows: list[tuple[str, str, float, str, str, str]] = []
    balance = 0.0
    for i, month in enumerate(MONTHS):
        if month != "2026-03":  # one salary month missing
            rows.append(
                (
                    "AC1",
                    f"{month}-01",
                    100000.0,
                    "credit",
                    "ACH/SALARY/KESTRELWORKS TECHNOLOGIES",
                    "salary",
                )
            )
        rows.append(
            ("AC1", f"{month}-05", 60000.0, "debit", "UPI/HOUSE RENT/RAJESH K", "rent")
        )
        # Business income on the joint account counts in full for both holders.
        amount = 200000.0 if month == MONTHS[-1] else 100000.0
        rows.append(
            (
                "AC3",
                f"{month}-03",
                amount,
                "credit",
                "NEFT/INV-1/VELMORA TRADERS",
                "business_income",
            )
        )
        balance += 50000.0 if i % 2 == 0 or i > 6 else -1000.0
        rows.append(
            (
                "AC2",
                f"{month}-10",
                50000.0,
                "credit",
                "IMPS/SELF/FROM AC1",
                "own_transfer",
            )
        )
    rows.append(
        (
            "AC1",
            "2026-10-12",
            18000.0,
            "debit",
            "RTGS/LUMENVALE DEVELOPERS/BOOKING AMT",
            "property_related",
        )
    )
    rows.append(
        (
            "AC1",
            "2026-11-12",
            18000.0,
            "debit",
            "BIL/STAMP DUTY/SUB REGISTRAR",
            "property_related",
        )
    )
    rows.extend(extra_txns)
    raw, cats = [], []
    balances: dict[str, float] = {}
    for n, (acc, day, amount, direction, desc, cat) in enumerate(
        sorted(rows, key=lambda r: (r[0], r[1])), 1
    ):
        balances[acc] = balances.get(acc, 1000.0) + (
            amount if direction == "credit" else -amount
        )
        txn = f"TX{n:08d}"
        raw.append(
            {
                "txn_id": txn,
                "account_id": acc,
                "date": day,
                "amount": amount,
                "direction": direction,
                "balance_after": balances[acc],
                "description": desc,
            }
        )
        cats.append({"txn_id": txn, "category": cat})
    store.load_rows("raw.transactions", raw)
    store.write("clean.transactions", cats)
    store.load_rows(
        "raw.bureau_summary",
        [{"customer_id": c, "score_band": "A", "defaults_24m": 0}
         for c in ("CU0001", "CU0002", "CU0003")],
    )  # fmt: skip
    store.load_rows(
        "raw.bureau_loans",
        [
            {"customer_id": "CU0001", "lender": "Coralstone Housing Finance",
             "product": "home_loan", "monthly_payment": 9000.0, "end_date": "2027-04-30"},
            {"customer_id": "CU0001", "lender": "Quillon Credit", "product": "personal_loan",
             "monthly_payment": 5000.0, "end_date": "2026-10-31"},
            {"customer_id": "CU0003", "lender": "Vellora Bank", "product": "home_loan",
             "monthly_payment": 28000.0, "end_date": "2031-11-30"},
        ],
    )  # fmt: skip
    return store


def kpis(store: Store) -> dict[str, dict[str, Any]]:
    ComputeKpis().run(ComputeKpisInput(), make_context(store=store))
    return {r["customer_id"]: r for r in store.query("SELECT * FROM kpi.customer")}


def test_income_includes_joint_accounts_in_full_for_both_holders() -> None:
    k = kpis(build())
    # CU0001: salary 100k + joint business income (5 x 100k + 200k) / 6.
    assert k["CU0001"]["net_monthly_income"] == pytest.approx(100000 + 700000 / 6)
    assert k["CU0002"]["net_monthly_income"] == pytest.approx(700000 / 6)


def test_salary_history_counts_calendar_months() -> None:
    k = kpis(build())
    assert k["CU0001"]["salary_months_12m"] == 11
    assert k["CU0001"]["missing_salary_months"] == "2026-03"


def test_swing_is_the_largest_monthly_gap_from_income() -> None:
    k = kpis(build())
    nmi = 700000 / 6
    assert k["CU0002"]["max_income_deviation"] == pytest.approx(
        (200000 - nmi) / nmi, rel=1e-6
    )


def test_obligations_count_only_loans_running_after_as_of() -> None:
    k = kpis(build())
    assert k["CU0001"]["obligations"] == 9000.0
    assert k["CU0001"]["obligation_refs"] == (
        "CU0001|Coralstone Housing Finance|home_loan|2027-04-30"
    )
    assert k["CU0001"]["loan_ending_flag"] is True  # other lender, within 12 months
    assert k["CU0003"]["loan_ending_flag"] is False  # this bank's own loan


def test_rent_property_savings_and_mortgage_flags() -> None:
    k = kpis(build())["CU0001"]
    assert k["rent_months_ge_25pct"] == 12
    assert k["property_count_6m"] == 2
    assert k["savings_rises_12m"] == 12
    assert k["savings_growth_12m"] == pytest.approx(12 * 50000.0)
    assert kpis(build())["CU0003"]["has_bank_mortgage"] is True


def test_large_credits_split_by_named_source_and_gifts_any_size() -> None:
    extra = [
        (
            "AC1",
            "2026-09-20",
            900000.0,
            "credit",
            "RTGS/CR/UTR 0091827364",
            "other_income",
        ),
        (
            "AC1",
            "2026-08-20",
            900000.0,
            "credit",
            "NEFT/SALE OF SHARES/QUARTZ SEC",
            "other_income",
        ),
        (
            "AC1",
            "2026-07-20",
            5000.0,
            "credit",
            "IMPS/GIFT FROM MAMA/REF 1",
            "other_income",
        ),
        (
            "AC1",
            "2026-01-20",
            900000.0,
            "credit",
            "RTGS/CR/UTR 1",
            "other_income",
        ),  # too old
        ("AC1", "2026-10-21", 900000.0, "credit", "TRF/SELF/FROM AC2", "own_transfer"),
    ]
    store = build(extra)
    k = kpis(store)["CU0001"]
    ids = {
        r["description"]: r["txn_id"]
        for r in store.query("SELECT * FROM raw.transactions")
    }
    assert k["unsourced_large_credits"] == ids["RTGS/CR/UTR 0091827364"]
    assert k["sourced_large_credits"] == ids["NEFT/SALE OF SHARES/QUARTZ SEC"]
    assert k["gift_credits"] == ids["IMPS/GIFT FROM MAMA/REF 1"]
    assert k["large_credit_threshold"] == 500000.0


def test_account_holders_has_both_joint_holders() -> None:
    store = build()
    kpis(store)
    rows = store.query(
        "SELECT * FROM clean.account_holders WHERE account_id = 'AC3' ORDER BY 2"
    )
    assert [(r["customer_id"], r["role"]) for r in rows] == [
        ("CU0001", "primary"),
        ("CU0002", "joint"),
    ]


def test_source_patterns_follow_the_schema_list() -> None:
    names = ["KESTRELWORKS TECHNOLOGIES"]
    assert source_pattern("NEFT/ANNUAL BONUS/KESTRELWORKS TECHNOLOGIES", names) == "S1"
    assert (
        source_pattern("RTGS/SALE CONSIDERATION/BUYER MEENA R/FLAT 7B", names) == "S2"
    )
    assert source_pattern("NEFT/SALE OF GOLD/JEWELLER", names) == "S3"
    assert source_pattern("IMPS/GIFT FROM MAMA", names) == "G"
    assert source_pattern("CASH DEP/BRANCH 0412/SELF", names) == "U"


def test_missing_categories_or_meta_fail_loudly() -> None:
    store = build()
    store.meta = {"as_of_date": AS_OF, "params": {}}
    with pytest.raises(ValueError, match="meta.json"):
        ComputeKpis().run(ComputeKpisInput(), make_context(store=store))
    bare = Store()
    bare.meta = META
    with pytest.raises(ValueError, match="clean.transactions"):
        ComputeKpis().run(ComputeKpisInput(), make_context(store=bare))


def test_city_is_not_read() -> None:
    store = build()
    first = kpis(store)
    other = build()
    other.load_rows(
        "raw.customers",
        [{**r, "city": "Jaipur"} for r in other.query("SELECT * FROM raw.customers")],
    )
    assert kpis(other) == first
