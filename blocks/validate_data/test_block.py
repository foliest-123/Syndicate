from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from contract.block import make_context
from contract.store import Store, StoreError

from .block import (
    ValidateData,
    ValidateDataInput,
    _build_policy_index,
    _history_window,
    _parse_policy_parameters,
    _search_policy_index,
    _validate_account_coverage,
    _validate_loans,
    _validate_meta,
    _validate_queue,
    _validate_relationships,
    _validate_rows,
    _validate_summary,
    _validate_transfers,
)


@pytest.fixture
def valid_data() -> dict[str, list[dict[str, Any]]]:
    transactions = [
        {
            "txn_id": f"TX{i:08d}",
            "account_id": "AC00001",
            "date": "2026-01-01",
            "amount": 1.0,
            "direction": "credit",
            "balance_after": float(i),
            "description": "NEFT/CREDIT/REF",
        }
        for i in range(1, 2001)
    ]
    return {
        "customers": [
            {
                "customer_id": "CU0001",
                "city": "Pune",
                "employment_type": "salaried",
                "employer_id": "EM001",
                "months_with_bank": 22,
            }
        ],
        "employers": [
            {
                "employer_id": "EM001",
                "name": "Kestrelworks Technologies Pvt Ltd",
                "sector": "it_services",
            }
        ],
        "accounts": [
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "type": "current",
                "opened_on": "2025-01-01",
                "joint_with": "",
            }
        ],
        "transactions": transactions,
        "label_queue": [{"txn_id": row["txn_id"]} for row in transactions],
        "bureau_summary": [
            {"customer_id": "CU0001", "score_band": "A", "defaults_24m": 0}
        ],
        "bureau_loans": [
            {
                "customer_id": "CU0001",
                "lender": "Quillon Credit",
                "product": "card",
                "monthly_payment": "100.00",
                "end_date": "2029-11-30",
            }
        ],
    }


def valid_meta() -> dict[str, Any]:
    return {
        "statement": 2,
        "seed": 9,
        "as_of_date": "2026-11-30",
        "params": {
            "dti_max_pct": 45,
            "stress_rate_pct": 10.5,
            "tenor_years": 20,
            "salary_months": 12,
            "income_swing_pct": 30,
            "large_credit_multiple": 3,
            "large_credit_inr": 500000,
            "bank_name": "Vellora Bank",
        },
    }


POLICY_FIXTURE = """# Home loan credit policy

## 3. Affordability and referrals
§3.1 Debt-to-income may not exceed 45%. Maximum monthly capacity is 45% of net monthly income less existing monthly obligations. The maximum loan is that capacity divided by the monthly EMI factor at a 10.5% annual stress rate over a 20 years tenor.
§3.2 A salaried applicant must show salary credits in at least 12 of the latest 12 months.
§3.3 A self-employed applicant is referred when any monthly income total differs from net monthly income by at least 30%.
§3.4 A customer is referred for an unexplained large credit when a credit exceeds the lower of 3 times net monthly income and INR 5,00,000.
"""


@pytest.mark.parametrize(
    ("meta", "expected"),
    [
        (valid_meta(), ("2025-06-01", "2026-11-30")),
        (
            {**valid_meta(), "as_of_date": "2025-01-31"},
            ("2023-08-01", "2025-01-31"),
        ),
        ({"as_of_date": "invalid"}, None),
    ],
)
def test_history_window_uses_exact_inclusive_18_calendar_months(
    meta: dict[str, Any], expected: tuple[str, str] | None
) -> None:
    window = _history_window(meta)
    if expected is None:
        assert window is None
    else:
        assert window is not None
        assert tuple(value.isoformat() for value in window) == expected


def test_parse_policy_parameters_extracts_values_and_reports_missing_or_malformed() -> (
    None
):
    values, issues = _parse_policy_parameters(POLICY_FIXTURE)
    assert issues == []
    assert values == {
        "dti_max_pct": 45,
        "stress_rate_pct": 10.5,
        "tenor_years": 20,
        "salary_months": 12,
        "income_swing_pct": 30,
        "large_credit_multiple": 3,
        "large_credit_inr": 500000,
    }
    assert _validate_meta(valid_meta(), values) == []
    assert (
        "Debt-to-income"
        in _search_policy_index(_build_policy_index(POLICY_FIXTURE), "debt-to-income")[
            0
        ][1]
    )
    assert (
        _search_policy_index(_build_policy_index(POLICY_FIXTURE), "tenor")[0][0]
        == "§3.1"
    )
    assert (
        _search_policy_index(_build_policy_index(POLICY_FIXTURE), "large credits")[0][0]
        == "§3.4"
    )

    missing_text = POLICY_FIXTURE.replace(
        "10.5% annual stress rate", "rate unspecified"
    )
    _, missing_issues = _parse_policy_parameters(missing_text)
    assert (
        "credit_policy.md: missing policy parameter stress_rate_pct" in missing_issues
    )

    malformed_text = POLICY_FIXTURE.replace("20 years tenor", "twenty years tenor")
    _, malformed_issues = _parse_policy_parameters(malformed_text)
    assert (
        "credit_policy.md: malformed policy parameter tenor_years" in malformed_issues
    )
    assert _parse_policy_parameters("  ")[1] == [
        "credit_policy.md: document is missing or empty"
    ]

    changed_policy = POLICY_FIXTURE.replace("20 years tenor", "25 years tenor")
    refreshed_index = _build_policy_index(changed_policy)
    assert "25 years tenor" in _search_policy_index(refreshed_index, "tenor")[0][1]
    refreshed_values, refreshed_issues = _parse_policy_parameters(changed_policy)
    assert refreshed_issues == []
    assert refreshed_values["tenor_years"] == 25
    assert any(
        "tenor_years=20" in issue
        for issue in _validate_meta(valid_meta(), refreshed_values)
    )


def test_validate_relationships_checks_salary_holder_and_description_consistency() -> (
    None
):
    customers = [
        {
            "customer_id": "CU0001",
            "employment_type": "self_employed",
            "employer_id": "",
        },
        {
            "customer_id": "CU0002",
            "employment_type": "salaried",
            "employer_id": "EM001",
        },
    ]

    accounts = [
        {
            "account_id": "AC00001",
            "customer_id": "CU0001",
            "joint_with": "",
            "type": "current",
            "opened_on": "2025-01-01",
        },
        {
            "account_id": "AC00002",
            "customer_id": "CU0002",
            "joint_with": "",
            "type": "current",
            "opened_on": "2025-01-01",
        },
    ]

    transactions = [
        {
            "txn_id": "TX00000001",
            "account_id": "AC00001",
            "date": "2026-11-20",
            "description": "ACH/SALARY NOV26/KESTRELWORKS TECHNOLOGIES",
            "direction": "credit",
        },
        {
            "txn_id": "TX00000002",
            "account_id": "AC00002",
            "date": "2026-11-20",
            "description": "NEFT/INV-123/VELMORA TRADERS",
            "direction": "credit",
        },
    ]

    issues = _validate_relationships(
        {
            "customers": customers,
            "employers": [
                {
                    "employer_id": "EM001",
                    "name": "Kestrelworks Technologies Pvt Ltd",
                }
            ],
            "accounts": accounts,
            "transactions": transactions,
            "bureau_loans": [],
        },
        valid_meta(),
    )

    assert (
        "raw.transactions: salary-like transaction TX00000001 is on an account with no salaried holder"
        in issues
    )

    assert any("business-income description TX00000002" in issue for issue in issues)


def test_validate_meta_checks_structure_and_parameter_types() -> None:
    assert _validate_meta(valid_meta()) == []
    bad = {
        **valid_meta(),
        "unexpected": True,
        "as_of_date": "2026-11-29",
        "params": {**valid_meta()["params"], "dti_max_pct": 44, "extra": 1},
    }
    issues = _validate_meta(bad)
    assert "meta.json: unexpected key unexpected" in issues
    assert "meta.json: as_of_date must be the final day of a calendar month" in issues
    assert "meta.json: unexpected params key extra" in issues
    assert "meta.json: unexpected params key extra" in issues
    without_salary_months = {
        **valid_meta(),
        "params": {
            key: value
            for key, value in valid_meta()["params"].items()
            if key != "salary_months"
        },
    }
    assert "meta.json: params missing salary_months" in _validate_meta(
        without_salary_months
    )
    malformed_bank = {
        **valid_meta(),
        "params": {**valid_meta()["params"], "bank_name": ["Vellora Bank"]},
    }
    assert (
        "meta.json: bank_name must be a name from the SCHEMA.md bank pool"
        in _validate_meta(malformed_bank)
    )
    malformed_parameter = {
        **valid_meta(),
        "params": {**valid_meta()["params"], "dti_max_pct": "45"},
    }
    assert "meta.json: dti_max_pct must be a finite number" in _validate_meta(
        malformed_parameter
    )


@pytest.mark.parametrize(
    ("table", "row", "issue"),
    [
        (
            "customers",
            {
                "customer_id": "CU0001",
                "city": "Mars",
                "employment_type": "salaried",
                "employer_id": "EM001",
                "months_with_bank": 2,
            },
            "invalid city",
        ),
        (
            "customers",
            {
                "customer_id": "",
                "city": "Pune",
                "employment_type": "salaried",
                "employer_id": "EM001",
                "months_with_bank": 2,
            },
            "missing required customer_id",
        ),
        (
            "bureau_summary",
            {"customer_id": "CU0001", "score_band": "A", "defaults_24m": -1},
            "defaults_24m must be a non-negative integer",
        ),
        (
            "bureau_summary",
            {"customer_id": "CU0001", "score_band": "F", "defaults_24m": 0},
            "invalid score_band",
        ),
        (
            "transactions",
            {
                "txn_id": "TX00000001",
                "account_id": "AC00001",
                "date": "not-a-date",
                "amount": 1.0,
                "direction": "credit",
                "balance_after": 1.0,
                "description": "PAYMENT",
            },
            "invalid date",
        ),
    ],
)
def test_validate_rows_checks_ids_enums_and_numeric_fields(
    table: str, row: dict[str, Any], issue: str
) -> None:
    issues = _validate_rows(table, [row])

    assert any(issue in item for item in issues), f"Expected {issue!r}, got {issues}"


def test_validate_rows_accepts_documented_nullable_values_and_unknown_columns() -> None:
    customer = {
        "customer_id": "CU0001",
        "city": "Pune",
        "employment_type": "salaried",
        "employer_id": "EM001",
        "months_with_bank": 2,
    }
    assert _validate_rows("customers", [customer]) == []
    # employer_id is required as a column but may be empty for self-employed rows.
    self_employed = {**customer, "employment_type": "self_employed", "employer_id": ""}
    assert _validate_rows("customers", [self_employed]) == []
    account = {
        "account_id": "AC00001",
        "customer_id": "CU0001",
        "type": "current",
        "opened_on": "2025-01-01",
        "joint_with": "",
    }
    assert _validate_rows("accounts", [account]) == []
    # Unknown optional fields are retained and ignored by validation.
    assert _validate_rows("customers", [{**customer, "branch_code": "PUN01"}]) == []
    assert "raw.customers: missing required column city" in _validate_rows(
        "customers", [{"customer_id": "CU0001"}]
    )
    assert "raw.customers: duplicate customer_id CU0001" in _validate_rows(
        "customers", [customer, customer]
    )


def test_validate_queue_checks_size_duplicates_and_references(
    valid_data: dict[str, list[dict[str, Any]]],
) -> None:
    assert _validate_queue(valid_data) == []

    bad = {**valid_data, "label_queue": [{"txn_id": "TX00000001"}] * 2000}
    issues = _validate_queue(bad)

    assert any("duplicate txn_id values" in item for item in issues)

    unknown = [{"txn_id": f"TX{i:08d}"} for i in range(90000000, 90002000)]
    issues = _validate_queue({**valid_data, "label_queue": unknown})

    assert any(
        "txn_id TX90000000 is absent from transactions" in item for item in issues
    )

    issues = _validate_queue({**valid_data, "label_queue": []})
    assert any("expected 2000 rows, found 0" in item for item in issues)


def test_validate_transfers_checks_reciprocal_legs_ownership_and_account_types() -> (
    None
):
    data: dict[str, list[dict[str, Any]]] = {
        "accounts": [
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "joint_with": "",
                "type": "current",
            },
            {
                "account_id": "AC00002",
                "customer_id": "CU0002",
                "joint_with": "CU0001",
                "type": "savings",
            },
        ],
        "transactions": [
            {
                "txn_id": "TX00000001",
                "account_id": "AC00001",
                "date": "2026-01-01",
                "amount": 5.0,
                "direction": "debit",
                "description": "IMPS/SELF/TO AC00002",
            },
            {
                "txn_id": "TX00000002",
                "account_id": "AC00002",
                "date": "2026-01-01",
                "amount": 5.0,
                "direction": "credit",
                "description": "TRF/SELF/FROM AC00001",
            },
        ],
    }
    assert _validate_transfers(data) == []
    bad = {
        **data,
        "transactions": [
            data["transactions"][0],
            {**data["transactions"][1], "amount": 4.0},
        ],
    }
    assert (
        "raw.transactions: own transfer TX00000001 lacks a reciprocal opposite leg"
        in _validate_transfers(bad)
    )
    unrelated = {
        **data,
        "accounts": [data["accounts"][0], {**data["accounts"][1], "joint_with": ""}],
    }
    unrelated_issues = _validate_transfers(unrelated)
    assert (
        "raw.transactions: own transfer TX00000001 accounts share no holder"
        in unrelated_issues
    )


def test_validate_summary_checks_one_row_per_customer() -> None:
    assert _validate_summary([{"customer_id": "CU0001"}], {"CU0001"}) == []
    issues = _validate_summary(
        [{"customer_id": "CU0001"}, {"customer_id": "CU0001"}], {"CU0001"}
    )
    assert "raw.bureau_summary: duplicate customer_id" in issues
    assert (
        "raw.bureau_summary: must contain exactly one row for every customer" in issues
    )


def test_validate_account_coverage_counts_joint_holders() -> None:
    data = {
        "customers": [
            {"customer_id": "CU0001"},
            {"customer_id": "CU0002"},
            {"customer_id": "CU0003"},
        ],
        "accounts": [
            {"customer_id": "CU0001", "joint_with": "CU0002", "type": "savings"}
        ],
    }
    assert _validate_account_coverage(data) == [
        "raw.customers: CU0003 has no current or savings account"
    ]


def test_validate_relationships_checks_foreign_keys_and_history() -> None:
    data: dict[str, list[dict[str, Any]]] = {
        "customers": [
            {
                "customer_id": "CU0001",
                "employment_type": "salaried",
                "employer_id": "EM999",
                "months_with_bank": 1,
            }
        ],
        "employers": [],
        "accounts": [
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "joint_with": "CU0001",
                "type": "current",
                "opened_on": "2026-07-01",
            }
        ],
        "transactions": [
            {
                "txn_id": "TX00000001",
                "account_id": "AC99999",
                "date": "2024-01-01",
                "amount": 1.0,
                "balance_after": 1.0,
                "direction": "credit",
                "description": "X",
            },
            {
                "txn_id": "TX00000002",
                "account_id": "AC00001",
                "date": "2026-06-01",
                "amount": 10.0,
                "balance_after": 10.0,
                "direction": "credit",
                "description": "X",
            },
            {
                "txn_id": "TX00000003",
                "account_id": "AC00001",
                "date": "2026-06-02",
                "amount": 2.0,
                "balance_after": 15.0,
                "direction": "credit",
                "description": "X",
            },
            {
                "txn_id": "TX00000004",
                "account_id": "AC00001",
                "date": "2026-06-03",
                "amount": "1.1",
                "balance_after": "16.1",
                "direction": "credit",
                "description": "X",
            },
        ],
        "bureau_summary": [],
        "bureau_loans": [{"customer_id": "CU9999"}],
        "label_queue": [],
    }
    issues = _validate_relationships(data, valid_meta())
    assert "raw.customers: CU0001 references unknown employer EM999" in issues
    assert "raw.accounts: AC00001 customer cannot be joint with themselves" in issues
    assert "raw.transactions: TX00000001 references unknown account AC99999" in issues
    assert (
        "raw.transactions: TX00000001 date outside history window 2025-06-01..2026-11-30"
        in issues
    )
    assert "raw.bureau_loans: references unknown customer CU9999" in issues
    assert (
        "raw.transactions: TX00000003 balance_after disagrees with previous balance"
        in issues
    )
    assert "raw.accounts: AC00001 opened_on is after its first transaction" in issues
    assert "raw.customers: CU0001 months_with_bank should be 4" in issues
    assert "raw.transactions: TX00000004 amount must have two decimal places" in issues


def test_validate_loans_checks_key_payment_and_end_date() -> None:
    loan = {
        "customer_id": "CU0001",
        "lender": "Vellora Bank",
        "product": "home_loan",
        "monthly_payment": 0,
        "end_date": "bad",
    }
    issues = _validate_loans(
        {"bureau_loans": [loan, loan], "accounts": [], "transactions": []}, valid_meta()
    )
    assert any("duplicate composite key" in item for item in issues)
    assert any("monthly_payment must be positive" in item for item in issues)
    assert any("invalid payment or end_date" in item for item in issues)


def test_validate_loans_requires_active_month_repayment() -> None:
    loan = {
        "customer_id": "CU0001",
        "lender": "Quillon Credit",
        "product": "home_loan",
        "monthly_payment": 125.0,
        "end_date": "2027-11-30",
    }
    accounts = [
        {
            "account_id": "AC00001",
            "customer_id": "CU0001",
            "joint_with": "",
            "type": "current",
        }
    ]
    issues = _validate_loans(
        {"bureau_loans": [loan], "accounts": accounts, "transactions": []}, valid_meta()
    )
    assert (
        "raw.bureau_loans: missing monthly repayment for CU0001 home_loan in 2025-06"
        in issues
    )


def test_validate_loans_accepts_complete_repayment_history() -> None:
    loan = {
        "customer_id": "CU0001",
        "lender": "Quillon Credit",
        "product": "home_loan",
        "monthly_payment": 125.0,
        "end_date": "2027-11-30",
    }
    accounts = [
        {
            "account_id": "AC00001",
            "customer_id": "CU0001",
            "joint_with": "",
            "type": "current",
        }
    ]
    transactions = [
        {
            "account_id": "AC00001",
            "date": f"{year:04d}-{month:02d}-15",
            "amount": 125.0,
            "direction": "debit",
            "description": "ACH/EMI/HL123/QUILLON CREDIT",
        }
        for year, month in [
            (2025, 6),
            (2025, 7),
            (2025, 8),
            (2025, 9),
            (2025, 10),
            (2025, 11),
            (2025, 12),
            (2026, 1),
            (2026, 2),
            (2026, 3),
            (2026, 4),
            (2026, 5),
            (2026, 6),
            (2026, 7),
            (2026, 8),
            (2026, 9),
            (2026, 10),
            (2026, 11),
        ]
    ]
    issues = _validate_loans(
        {"bureau_loans": [loan], "accounts": accounts, "transactions": transactions},
        valid_meta(),
    )
    assert issues == []


def test_validate_loans_checks_joint_rows_and_card_expiry() -> None:
    mortgage = {
        "customer_id": "CU0001",
        "lender": "Vellora Bank",
        "product": "home_loan",
        "monthly_payment": 1,
        "end_date": "2028-11-30",
    }
    account = {
        "account_id": "AC00001",
        "customer_id": "CU0001",
        "joint_with": "CU0002",
        "type": "mortgage",
    }
    issues = _validate_loans(
        {"bureau_loans": [mortgage], "accounts": [account], "transactions": []},
        valid_meta(),
    )
    assert "raw.bureau_loans: joint bank loan lacks row for holder CU0002" in issues
    card = {
        **mortgage,
        "lender": "Quillon Credit",
        "product": "card",
        "end_date": "2027-11-30",
    }
    card_issues = _validate_loans(
        {"bureau_loans": [card], "accounts": [], "transactions": []}, valid_meta()
    )
    assert any("card" in item and "expire" in item for item in card_issues)


def test_run_uses_read_only_queries_reports_multiple_issues_and_preserves_raw_tables(
    valid_data: dict[str, list[dict[str, Any]]],
    tmp_path: Path,
) -> None:
    store = Store()
    # The runner exposes DATA_DIR/credit_policy.md as documents("root").
    (tmp_path / "root").mkdir()
    policy_path = tmp_path / "root" / "credit_policy.md"
    policy_path.write_text(POLICY_FIXTURE, encoding="utf-8")
    store.load_dir(tmp_path)
    original_policy = policy_path.read_text(encoding="utf-8")
    for table, rows in valid_data.items():
        store.load_rows(f"raw.{table}", rows)
    store.meta = valid_meta()
    before = {table: store.query(f"SELECT * FROM raw.{table}") for table in valid_data}
    result = ValidateData().run(ValidateDataInput(), make_context(store=store))
    after = {table: store.query(f"SELECT * FROM raw.{table}") for table in valid_data}
    assert before == after
    assert result.record.writes == []
    assert result.output.issues == []
    assert result.output.valid is True
    assert result.output.warnings

    assert (
        "framework-wide policy search is unavailable because Store exposes document retrieval but no search operation"
        in result.output.warnings
    )
    assert any(
        "source filenames and extensions cannot be validated" in warning
        for warning in result.output.warnings
    )
    assert (
        "raw.label_queue: category quotas cannot be validated; categories are not stored in raw tables and no authoritative category labels/templates are available through Store"
        in result.output.warnings
    )
    assert policy_path.read_text(encoding="utf-8") == original_policy
    assert (
        "money source precision cannot be verified when Store has inferred numeric CSV columns; query() returns numeric values without the original token formatting"
        in result.output.warnings
    )


def test_run_ignores_unknown_columns_without_modifying_raw_data(
    valid_data: dict[str, list[dict[str, Any]]],
) -> None:
    valid_data["customers"] = [{**valid_data["customers"][0], "branch_code": "PUN01"}]
    store = Store()
    for table, rows in valid_data.items():
        store.load_rows(f"raw.{table}", rows)
    store.meta = valid_meta()
    before = store.query("SELECT * FROM raw.customers")

    result = ValidateData().run(ValidateDataInput(), make_context(store=store))

    assert result.output.valid is False
    assert result.output.issues == [
        "credit_policy.md: not readable through the store (documents:root/credit_policy)"
    ]
    assert store.query("SELECT * FROM raw.customers") == before
    assert result.record.writes == []


@pytest.mark.parametrize(("key", "value"), [("tenor_years", 25), ("dti_max_pct", 44)])
def test_policy_parameter_comparison_rejects_mismatches(key: str, value: int) -> None:
    policy_values, policy_issues = _parse_policy_parameters(POLICY_FIXTURE)
    assert policy_issues == []
    metadata = {
        **valid_meta(),
        "params": {**valid_meta()["params"], key: value},
    }
    assert any(
        f"{key}={value}" in issue for issue in _validate_meta(metadata, policy_values)
    )


def test_store_policy_and_filename_exposure_match_loader_contract(
    tmp_path: Path,
) -> None:
    (tmp_path / "customers.csv").write_text("id\n1\n", encoding="utf-8")
    (tmp_path / "credit_policy.md").write_text("root policy", encoding="utf-8")
    policy_folder = tmp_path / "policy"
    policy_folder.mkdir()
    (policy_folder / "credit_policy.md").write_text(
        "subfolder policy", encoding="utf-8"
    )

    store = Store()
    loaded = store.load_dir(tmp_path)

    assert loaded == ["raw.customers", "documents:policy"]
    assert store.tables() == ["raw.customers"]
    assert store.documents("policy")[0]["text"] == "subfolder policy"
    with pytest.raises(StoreError, match="no document folder 'root'"):
        store.documents("root")
    # The loader retains the mapped table, not a source path or extension.
    assert all("customers.csv" not in table for table in store.tables())


def test_run_reports_multiple_independent_malformed_inputs() -> None:
    store = Store()
    store.meta = {"statement": 3, "as_of_date": "not-a-date", "params": {}}
    store.load_rows(
        "raw.customers",
        [
            {
                "customer_id": "bad",
                "city": "Mars",
                "employment_type": "salaried",
                "employer_id": "EM999",
                "months_with_bank": -2,
            }
        ],
    )
    result = ValidateData().run(ValidateDataInput(), make_context(store=store))
    assert any("required table is missing" in issue for issue in result.output.issues)
    assert "meta.json: statement must equal 2" in result.output.issues
    assert any("invalid customer_id format" in issue for issue in result.output.issues)
    assert any(
        "credit_policy.md: not readable through the store" in issue
        for issue in result.output.issues
    )
    assert result.record.writes == []


def test_run_reports_missing_columns_without_crashing() -> None:
    store = Store()
    store.load_rows("raw.customers", [{"customer_id": "CU0001"}])
    result = ValidateData().run(ValidateDataInput(), make_context(store=store))
    assert "raw.customers: missing required column city" in result.output.issues
    assert any("required table is missing" in item for item in result.output.issues)
    assert result.output.valid is False


def test_run_handles_malformed_store_rows_without_crashing() -> None:
    class MalformedStore(Store):
        def query(
            self, sql: str, params: Sequence[Any] | None = None
        ) -> list[dict[str, Any]]:
            if sql == "SELECT * FROM raw.customers":
                return [None]  # type: ignore[list-item]
            return super().query(sql, params)

    store = MalformedStore()
    store.load_rows("raw.customers", [{"customer_id": "CU0001"}])
    result = ValidateData().run(ValidateDataInput(), make_context(store=store))
    assert (
        "raw.customers: store returned malformed rows; expected a list of row dictionaries"
        in result.output.issues
    )
    assert result.output.valid is False


def test_block_source_does_not_reference_restricted_inputs() -> None:
    source = Path(__file__).with_name("block.py").read_text(encoding="utf-8")
    assert "_key/answer_key.json" not in source
    assert "research/hand_labels.csv" not in source
    assert "open(" not in source
    assert "read_text(" not in source
    assert "Path(" not in source


def test_run_reports_a_missing_or_wrong_policy(
    valid_data: dict[str, list[dict[str, Any]]],
    tmp_path: Path,
) -> None:
    def run_with(policy: str | None) -> list[str]:
        folder = tmp_path / ("p" + str(abs(hash(policy))))
        folder.mkdir()
        if policy is not None:
            (folder / "root").mkdir()
            (folder / "root" / "credit_policy.md").write_text(policy, encoding="utf-8")
        store = Store()
        store.load_dir(folder)
        for table, rows in valid_data.items():
            store.load_rows(f"raw.{table}", rows)
        store.meta = valid_meta()
        result = ValidateData().run(ValidateDataInput(), make_context(store=store))
        return result.output.issues

    assert run_with(None) == [
        "credit_policy.md: not readable through the store "
        "(documents:root/credit_policy)"
    ]
    wrong = POLICY_FIXTURE.replace("10.5%", "11%")
    assert run_with(wrong) == [
        "credit_policy.md: does not state stress_rate_pct as '10.5%'"
    ]
