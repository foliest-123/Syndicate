"""Tests for detect_intent covering normal, boundary, look-alike and failure paths."""

from __future__ import annotations

import pytest

from contract.block import make_context
from contract.store import Store

from .block import DetectIntent, DetectIntentInput

META_DEFAULT = {
    "statement": 2,
    "seed": 42,
    "as_of_date": "2026-11-30",
    "params": {"bank_name": "Vellora Bank"},
}

EMPTY_TXN_PLACEHOLDER = [
    {
        "txn_id": "TX00000000",
        "account_id": "AC00000",
        "date": "2026-11-01",
        "amount": 100.0,
        "direction": "debit",
        "balance_after": 1000.0,
        "description": "POS/GROCERY/MART",
        "category": "living",
    }
]


def _seed_store(
    *,
    meta: dict[str, object] | None = None,
    kpis: list[dict[str, object]] | None = None,
    accounts: list[dict[str, object]] | None = None,
    loans: list[dict[str, object]] | None = None,
    txns: list[dict[str, object]] | None = None,
) -> Store:
    store = Store()
    store.meta = dict(META_DEFAULT if meta is None else meta)
    store.load_rows(
        "raw.accounts",
        accounts
        or [
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "type": "savings",
                "opened_on": "2022-01-01",
                "joint_with": "",
            }
        ],
    )
    store.load_rows(
        "raw.bureau_loans",
        loans
        if loans is not None
        else [
            {
                "customer_id": "CU0001",
                "lender": "Quillon Credit",
                "product": "card",
                "monthly_payment": 1000.0,
                "end_date": "2029-12-31",
            }
        ],
    )
    if kpis is not None:
        store.write("kpi.customer", kpis)
    store.write(
        "clean.transactions", txns if txns is not None else EMPTY_TXN_PLACEHOLDER
    )
    return store


def test_intent_positive_with_kpi_table_and_evidence() -> None:
    store = _seed_store(
        kpis=[
            {
                # Exact boundary values: 9 rises, 6.0x NMI growth, 12/12 months >= 0.25x NMI rent.
                "customer_id": "CU0001",
                "net_monthly_income": 100000.0,
                "savings_rises_12m": 9,
                "savings_growth_12m": 600000.0,
                "rent_min_12m": 25000.0,
                "rent_months_ge_25pct": 12,
                "property_count_6m": 0,
                "loan_ending_flag": False,
                "has_bank_mortgage": False,
            },
            {
                # External home loan ending at exact 12th month + 2 property debits.
                "customer_id": "CU0002",
                "net_monthly_income": 80000.0,
                "savings_rises_12m": 4,
                "savings_growth_12m": 100000.0,
                "rent_min_12m": 0.0,
                "rent_months_ge_25pct": 0,
                "property_count_6m": 2,
                "loan_ending_flag": True,
                "has_bank_mortgage": False,
            },
        ],
        accounts=[
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "type": "savings",
                "opened_on": "2022-01-01",
                "joint_with": "",
            },
            {
                "account_id": "AC00002",
                "customer_id": "CU0002",
                "type": "savings",
                "opened_on": "2022-01-01",
                "joint_with": "",
            },
        ],
        loans=[
            {
                "customer_id": "CU0002",
                "lender": "Coralstone Housing Finance",
                "product": "home_loan",
                "monthly_payment": 22000.0,
                "end_date": "2027-11-30",
            }
        ],
        txns=[
            {
                "txn_id": "TX00000001",
                "account_id": "AC00001",
                "date": "2026-11-05",
                "amount": 25000.0,
                "direction": "debit",
                "balance_after": 700000.0,
                "description": "UPI/HOUSE RENT NOV/RAJESH K",
                "category": "rent",
            },
            {
                "txn_id": "TX00000002",
                "account_id": "AC00002",
                "date": "2026-09-12",
                "amount": 50000.0,
                "direction": "debit",
                "balance_after": 200000.0,
                "description": "RTGS/LUMENVALE DEVELOPERS/BOOKING",
                "category": "property_related",
            },
            {
                "txn_id": "TX00000003",
                "account_id": "AC00002",
                "date": "2026-10-18",
                "amount": 35000.0,
                "direction": "debit",
                "balance_after": 165000.0,
                "description": "BIL/STAMP DUTY/REGISTRAR",
                "category": "property_related",
            },
        ],
    )
    ctx = make_context(store=store, block_name="detect_intent")
    result = DetectIntent().run(DetectIntentInput(), ctx)
    by_cid = {r.customer_id: r for r in result.output.records}

    cu1 = by_cid["CU0001"]
    assert cu1.has_intent is True
    assert cu1.signals_fired == ["savings", "rent"]
    assert {e.source for e in cu1.evidence} == {"accounts.csv", "transactions.csv"}

    cu2 = by_cid["CU0002"]
    assert cu2.has_intent is True
    assert cu2.signals_fired == ["loan_ending", "property"]
    assert any(
        e.source == "bureau_loans.csv"
        and e.id == "CU0002|Coralstone Housing Finance|home_loan|2027-11-30"
        for e in cu2.evidence
    )
    assert any(
        e.source == "transactions.csv" and e.id == "TX00000003" for e in cu2.evidence
    )


def test_lookalikes_one_signal_and_joint_mortgage_excluded() -> None:
    store = _seed_store(
        kpis=[
            {
                # Only 1 signal (loan_ending) -> no intent.
                "customer_id": "CU0001",
                "net_monthly_income": 90000.0,
                "savings_rises_12m": 8,
                "savings_growth_12m": 600000.0,
                "rent_min_12m": 22000.0,
                "rent_months_ge_25pct": 11,
                "property_count_6m": 1,
                "loan_ending_flag": True,
                "has_bank_mortgage": False,
            },
            {
                # 2 signals, but joint holder on CU0003's bank mortgage -> no intent.
                "customer_id": "CU0002",
                "net_monthly_income": 90000.0,
                "savings_rises_12m": 10,
                "savings_growth_12m": 700000.0,
                "rent_min_12m": 30000.0,
                "rent_months_ge_25pct": 12,
                "property_count_6m": 0,
                "loan_ending_flag": False,
                "has_bank_mortgage": False,  # even if stale, raw.accounts catches it
            },
            {
                # Primary holder of bank mortgage, 0 signals -> still gets record + evidence.
                "customer_id": "CU0003",
                "net_monthly_income": 90000.0,
                "savings_rises_12m": 2,
                "savings_growth_12m": 10000.0,
                "rent_min_12m": 0.0,
                "rent_months_ge_25pct": 0,
                "property_count_6m": 0,
                "loan_ending_flag": False,
                "has_bank_mortgage": True,
            },
        ],
        accounts=[
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "type": "savings",
                "opened_on": "2022-01-01",
                "joint_with": "",
            },
            {
                "account_id": "AC00002",
                "customer_id": "CU0002",
                "type": "savings",
                "opened_on": "2022-01-01",
                "joint_with": "",
            },
            {
                "account_id": "AC00003",
                "customer_id": "CU0003",
                "type": "mortgage",
                "opened_on": "2023-06-15",
                "joint_with": "CU0002",
            },
        ],
        loans=[
            {
                "customer_id": "CU0001",
                "lender": "Coralstone Housing Finance",
                "product": "home_loan",
                "monthly_payment": 20000.0,
                "end_date": "2027-04-30",
            }
        ],
    )
    result = DetectIntent().run(
        DetectIntentInput(), make_context(store=store, block_name="detect_intent")
    )
    by_cid = {r.customer_id: r for r in result.output.records}

    assert by_cid["CU0001"].has_intent is False
    assert by_cid["CU0001"].signals_fired == ["loan_ending"]
    assert by_cid["CU0001"].evidence

    assert by_cid["CU0002"].has_intent is False
    assert by_cid["CU0002"].signals_fired == ["savings", "rent"]
    assert any(
        e.source == "accounts.csv" and e.id == "AC00003"
        for e in by_cid["CU0002"].evidence
    )

    assert by_cid["CU0003"].has_intent is False
    assert by_cid["CU0003"].signals_fired == []
    assert by_cid["CU0003"].evidence


def test_loan_ending_and_zero_income_boundaries() -> None:
    store = _seed_store(
        kpis=[
            {
                # Zero NMI must not trigger savings/rent even if counts/months are high.
                "customer_id": "CU0001",
                "net_monthly_income": 0.0,
                "savings_rises_12m": 10,
                "savings_growth_12m": 0.0,
                "rent_min_12m": 0.0,
                "rent_months_ge_25pct": 12,
                "property_count_6m": 2,
                "loan_ending_flag": False,
                "has_bank_mortgage": False,
            }
        ],
        loans=[
            # Ends on as_of_date -> NOT strictly after.
            {
                "customer_id": "CU0001",
                "lender": "Coralstone Housing Finance",
                "product": "home_loan",
                "monthly_payment": 15000.0,
                "end_date": "2026-11-30",
            },
            # Ends 13 months after as_of_date -> outside 12m window.
            {
                "customer_id": "CU0001",
                "lender": "Hollowcrest Home Finance",
                "product": "home_loan",
                "monthly_payment": 15000.0,
                "end_date": "2027-12-31",
            },
            # Own bank home_loan ending within 12m -> excluded (not external).
            {
                "customer_id": "CU0001",
                "lender": "Vellora Bank",
                "product": "home_loan",
                "monthly_payment": 15000.0,
                "end_date": "2027-05-31",
            },
        ],
    )
    result = DetectIntent().run(
        DetectIntentInput(), make_context(store=store, block_name="detect_intent")
    )
    rec = result.output.records[0]
    assert rec.signals_fired == ["property"]
    assert rec.has_intent is False


def test_invalid_metadata_or_missing_tables_fail() -> None:
    bad_meta_store = _seed_store(
        meta={"statement": 2, "seed": 42, "as_of_date": "2026-11-15", "params": {}},
        kpis=[
            {
                "customer_id": "CU0001",
                "net_monthly_income": 50000.0,
                "savings_rises_12m": 0,
                "savings_growth_12m": 0.0,
                "rent_min_12m": 0.0,
                "rent_months_ge_25pct": 0,
                "property_count_6m": 0,
                "loan_ending_flag": False,
                "has_bank_mortgage": False,
            }
        ],
    )
    with pytest.raises(ValueError, match="month-end"):
        DetectIntent().run(
            DetectIntentInput(),
            make_context(store=bad_meta_store, block_name="detect_intent"),
        )

    no_kpi_store = _seed_store(kpis=None)
    with pytest.raises(ValueError, match="missing required table: kpi.customer"):
        DetectIntent().run(
            DetectIntentInput(),
            make_context(store=no_kpi_store, block_name="detect_intent"),
        )
