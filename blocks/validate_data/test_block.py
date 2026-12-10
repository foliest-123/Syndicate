"""Validation checks authored for the user; not executed during implementation."""

import datetime as dt

import pytest

from contract.block import BlockContext, make_context

from .block import DataValidationError, ValidateData, ValidateDataInput

POLICY = """# Home loan credit policy
§1.1 Intent requires at least two signals and no mortgage with the Bank.
§2.1 Net monthly income is the average salary and business income over 6 months.
§2.2 Existing obligations are monthly payments on active bureau loans.
§3.1 Debt-to-income may not exceed 45%, with a 10.5% stress rate over 20 years.
§3.2 Salaried applicants require salary credits in each of the last 12 months.
§3.3 A self-employed applicant is referred for income swing more than 30%.
§3.4 Refer unsourced large credits over 3 times income or INR 5,00,000.
§3.5 A gift is always referred, at any size.
§4.1 Defaults or score band D or E mean no offer.
§5.1 Rate bands A, B and C map to 1, 2 and 3 respectively.
§6.1 Apply no-offer rules first, then referral rules, otherwise offer.
"""


def sample_context() -> BlockContext:
    ctx = make_context()
    ctx.store.meta = {
        "statement": 2,
        "seed": 42,
        "as_of_date": "2026-11-30",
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
            {
                "customer_id": "CU0001",
                "city": "Mumbai",
                "employment_type": "salaried",
                "employer_id": "EM001",
                "months_with_bank": 22,
            }
        ],
    )
    ctx.store.load_rows(
        "raw.employers",
        [
            {
                "employer_id": "EM001",
                "name": "Example Technologies Pvt Ltd",
                "sector": "it_services",
            }
        ],
    )
    ctx.store.load_rows(
        "raw.accounts",
        [
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "type": "savings",
                "opened_on": dt.date(2025, 1, 1),
                "joint_with": "",
            }
        ],
    )
    ctx.store.load_rows(
        "raw.transactions",
        [
            {
                "txn_id": "TX00000001",
                "account_id": "AC00001",
                "date": dt.date(2026, 11, 1),
                "amount": 80000,
                "direction": "credit",
                "balance_after": 100000,
                "description": "SAL/EXAMPLE TECHNOLOGIES",
            },
            {
                "txn_id": "TX00000002",
                "account_id": "AC00001",
                "date": dt.date(2026, 11, 2),
                "amount": 20000,
                "direction": "debit",
                "balance_after": 80000,
                "description": "RENT",
            },
        ],
    )
    ctx.store.load_rows("raw.label_queue", [{"txn_id": "TX00000001"}])
    ctx.store.load_rows(
        "raw.bureau_summary",
        [
            {
                "customer_id": "CU0001",
                "score_band": "A",
                "defaults_24m": 0,
            }
        ],
    )
    ctx.store.load_rows(
        "raw.bureau_loans",
        [
            {
                "customer_id": "CU0001",
                "lender": "Other Bank",
                "product": "auto_loan",
                "monthly_payment": 1000,
                "end_date": dt.date(2026, 11, 30),
            }
        ],
    )
    return ctx


def test_valid_small_dataset_passes_without_writing_tables() -> None:
    ctx = sample_context()
    before = ctx.store.tables()
    result = ValidateData().run(ValidateDataInput(policy_text=POLICY), ctx)
    assert result.output.valid is True
    assert result.output.issues == []
    assert ctx.store.tables() == before


def test_inspection_mode_returns_issues_instead_of_raising() -> None:
    ctx = sample_context()
    ctx.settings["fail_on_error"] = False
    ctx.store.meta["params"]["dti_max_pct"] = 50
    result = ValidateData().run(ValidateDataInput(policy_text=POLICY), ctx)
    assert result.output.valid is False
    assert any("dti_max_pct" in issue for issue in result.output.issues)


def test_invalid_input_stops_the_gate_by_default() -> None:
    ctx = sample_context()
    ctx.store.meta["as_of_date"] = "2026-11-29"
    with pytest.raises(DataValidationError, match="month end"):
        ValidateData().run(ValidateDataInput(policy_text=POLICY), ctx)


def test_missing_columns_reported_without_querying_them() -> None:
    ctx = sample_context()
    ctx.store.load_rows("raw.employers", [{"employer_id": "EM001"}])
    with pytest.raises(DataValidationError, match="missing columns"):
        ValidateData().run(ValidateDataInput(policy_text=POLICY), ctx)


def test_unknown_queue_reference_is_rejected() -> None:
    ctx = sample_context()
    ctx.store.load_rows("raw.label_queue", [{"txn_id": "TX99999999"}])
    with pytest.raises(DataValidationError, match="unknown transaction"):
        ValidateData().run(ValidateDataInput(policy_text=POLICY), ctx)


def test_negative_amount_and_balance_mismatch_are_reported() -> None:
    ctx = sample_context()
    rows = ctx.store.query("SELECT * FROM raw.transactions ORDER BY txn_id")
    rows[1]["amount"] = -100
    rows[1]["balance_after"] = 1
    ctx.store.load_rows("raw.transactions", rows)
    with pytest.raises(DataValidationError) as error:
        ValidateData().run(ValidateDataInput(policy_text=POLICY), ctx)
    assert any("monetary" in issue for issue in error.value.issues)
    assert any("continuity" in issue for issue in error.value.issues)


def test_duplicate_keys_are_rejected() -> None:
    ctx = sample_context()
    rows = ctx.store.query("SELECT * FROM raw.label_queue")
    ctx.store.load_rows("raw.label_queue", rows + rows)
    with pytest.raises(DataValidationError, match="duplicate key"):
        ValidateData().run(ValidateDataInput(policy_text=POLICY), ctx)


def test_missing_policy_fails_without_reading_a_repo_template() -> None:
    with pytest.raises(DataValidationError, match="policy unavailable"):
        ValidateData().run(ValidateDataInput(), sample_context())


def test_policy_values_and_duplicate_clauses_are_checked_here() -> None:
    block = ValidateData()
    issues: list[str] = []
    block.validate_policy_document(
        POLICY.replace("more than 30%", "at least 30%"), issues
    )
    assert any("strictly more than 30%" in issue for issue in issues)
    issues = []
    block.validate_policy_document(POLICY + "\n§3.5 Duplicate gift clause.\n", issues)
    assert any("duplicate clause" in issue for issue in issues)


def test_minimum_size_checks_are_optional() -> None:
    ctx = sample_context()
    ctx.settings["enforce_minimum_sizes"] = True
    with pytest.raises(DataValidationError, match="at least 1000"):
        ValidateData().run(ValidateDataInput(policy_text=POLICY), ctx)
