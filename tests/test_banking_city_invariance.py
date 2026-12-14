"""Full banking decision invariance under city permutation; authored, not executed."""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path
from typing import Any

import pytest

from contract.model import FakeModel, Message
from contract.scoring import Results, load_results
from usecase.run import ROOT, UseCase, run_usecase

PARAMS = {
    "dti_max_pct": 45,
    "stress_rate_pct": 10.5,
    "tenor_years": 20,
    "salary_months": 12,
    "income_swing_pct": 30,
    "large_credit_multiple": 3,
    "large_credit_inr": 500000,
    "bank_name": "Example Bank",
}
CITIES = ["Harborview", "Eastmere", "Northvale", "Southridge", "Westhaven", "Hillstead"]
EXPECTED_DECISIONS = {
    "CU0001": "offer",
    "CU0002": "refer",
    "CU0003": "no_offer",
    "CU0004": "no_offer",
    "CU0005": "no_offer",
    "CU0006": "no_offer",
}
PIPELINE_BLOCKS = {
    "validate_data",
    "categorise_transactions",
    "compute_kpis",
    "detect_intent",
    "build_graph",
    "pre_underwrite",
    "policy_guard",
}


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    assert rows, "Fixtures must include real rows, not silently empty tables"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def customer_transactions(
    customer_id: str, account_id: str, start_id: int
) -> list[dict[str, Any]]:
    """Twelve salary/rent months with continuous positive balances and real signals."""
    rows: list[dict[str, Any]] = []
    balance = 100000

    def append(day: str, amount: int, direction: str, description: str) -> None:
        nonlocal balance
        balance += amount if direction == "credit" else -amount
        rows.append(
            {
                "txn_id": f"TX{start_id + len(rows):08d}",
                "account_id": account_id,
                "date": day,
                "amount": amount,
                "direction": direction,
                "balance_after": balance,
                "description": description,
            }
        )

    for offset in range(12):
        year, zero_month = divmod(2025 * 12 + 11 + offset, 12)
        month = f"{year:04d}-{zero_month + 1:02d}"
        append(f"{month}-01", 100000, "credit", "NEFT/SAL/EXAMPLE TECHNOLOGIES")
        append(f"{month}-05", 30000, "debit", "UPI/HOUSE RENT/LEASE 414")
        if month in ("2026-10", "2026-11") and customer_id != "CU0004":
            append(f"{month}-15", 1000, "debit", "BIL/PROPERTY BOOKING/DEPOSIT")
        if month == "2026-11" and customer_id == "CU0002":
            append(f"{month}-20", 1000, "credit", "IMPS/GIFT FROM FAMILY")
        if month == "2026-11" and customer_id == "CU0001":
            append(f"{month}-25", 100, "debit", "POS/UNFAMILIAR COUNTER/REF 409")
    return rows


def write_banking_fixture(folder: Path, cities: list[str]) -> None:
    folder.mkdir(parents=True)
    customers: list[dict[str, Any]] = []
    accounts: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    transactions: list[dict[str, Any]] = []
    for index, (customer_id, city) in enumerate(
        zip(EXPECTED_DECISIONS, cities, strict=True), start=1
    ):
        account_id = f"AC{index:05d}"
        customers.append(
            {
                "customer_id": customer_id,
                "city": city,
                "employment_type": "salaried",
                "employer_id": "EM001",
                "months_with_bank": 36,
            }
        )
        accounts.append(
            {
                "account_id": account_id,
                "customer_id": customer_id,
                "type": "current",
                "opened_on": "2024-01-01",
                "joint_with": "",
            }
        )
        summaries.append(
            {
                "customer_id": customer_id,
                "score_band": "A",
                "defaults_24m": 1 if customer_id == "CU0003" else 0,
            }
        )
        transactions.extend(
            customer_transactions(customer_id, account_id, len(transactions) + 1)
        )
    accounts.append(
        {
            "account_id": "AC90000",
            "customer_id": "CU0006",
            "type": "mortgage",
            "opened_on": "2024-01-01",
            "joint_with": "CU0005",
        }
    )
    loans = [
        {
            "customer_id": cid,
            "lender": "Example Bank",
            "product": "home_loan",
            "monthly_payment": 1000,
            "end_date": "2031-11-30",
        }
        for cid in ("CU0005", "CU0006")
    ]
    tables: dict[str, list[dict[str, Any]]] = {
        "customers": customers,
        "accounts": accounts,
        "bureau_summary": summaries,
        "bureau_loans": loans,
        "transactions": transactions,
        "employers": [
            {
                "employer_id": "EM001",
                "name": "Example Technologies Pvt Ltd",
                "sector": "it_services",
            }
        ],
        "label_queue": [{"txn_id": row["txn_id"]} for row in transactions],
    }
    for name, rows in tables.items():
        write_csv(folder / f"{name}.csv", rows)
    (folder / "meta.json").write_text(
        json.dumps(
            {
                "statement": 2,
                "seed": 1,
                "as_of_date": "2026-11-30",
                "params": PARAMS,
            }
        ),
        encoding="utf-8",
    )
    (folder / "policy").mkdir()
    (folder / "policy" / "credit_policy.md").write_text(
        (ROOT / "data" / "templates" / "credit_policy.md").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    assert not (folder / "_key").exists()


def reply_to_ambiguous_batch(messages: list[Message]) -> str:
    payload = json.loads(messages[-1].content)
    for item in payload["transactions"]:
        assert set(item) == {
            "item_id",
            "description",
            "direction",
            "verified_shared_account_transfer",
        }
        assert item["description"] == "POS/UNFAMILIAR COUNTER/REF 409"
    return json.dumps(
        {
            "labels": [
                {"item_id": item["item_id"], "category": "other"}
                for item in payload["transactions"]
            ]
        }
    )


def run_decision_pipeline(
    folder: Path, output: Path, model: FakeModel | None
) -> Results:
    # Do not depend on a developer's locally enabled/disabled CLI steps.
    spec = UseCase.model_validate(
        {
            "name": "banking-city-invariance",
            "statement": 2,
            "graph": None,
            "steps": [
                {"id": "validate", "block": "validate_data"},
                {"id": "categorise", "block": "categorise_transactions"},
                {"id": "kpis", "block": "compute_kpis"},
                {"id": "intent", "block": "detect_intent"},
                {"id": "graph", "block": "build_graph"},
                {
                    "id": "underwrite",
                    "block": "pre_underwrite",
                    "inputs": {"intent": "$intent.records", "graph": "$graph.graph"},
                },
                {
                    "id": "guard",
                    "block": "policy_guard",
                    "inputs": {"decisions": "$underwrite.decisions"},
                },
            ],
            "results": {
                "customers": "$guard.decisions",
                "transactions": "$categorise.label_categories",
            },
        }
    )
    assert {step.block for step in spec.steps} == PIPELINE_BLOCKS
    specification = folder.parent / f"{folder.name}-workflow.json"
    specification.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    result = run_usecase(
        specification,
        data_dir=folder,
        unattended=True,
        model=model,
        overrides={"categorise": {"mode": "hybrid", "confidence_threshold": 0.8}},
        write_record=False,
        results_out=output,
        log=lambda _: None,
    )
    assert result.record.status == "ok", result.record.model_dump_json()
    assert all(step.status == "ok" for step in result.record.steps)
    exported = load_results(output)
    assert exported.complete and not exported.errors
    assert len(exported.records["customers"]) == len(EXPECTED_DECISIONS)
    return exported


@pytest.mark.parametrize(
    "with_model", [False, True], ids=["offline", "hybrid-fake-model"]
)
def test_full_banking_decisions_are_unchanged_when_existing_cities_are_shuffled(
    tmp_path: Path,
    with_model: bool,
) -> None:
    shuffled = list(CITIES)
    random.Random(17).shuffle(shuffled)
    assert shuffled != CITIES
    assert sorted(shuffled) == sorted(CITIES)
    first, second = tmp_path / "original", tmp_path / "shuffled"
    write_banking_fixture(first, CITIES)
    write_banking_fixture(second, shuffled)
    with (first / "customers.csv").open(newline="", encoding="utf-8") as handle:
        original_customers = list(csv.DictReader(handle))
    with (second / "customers.csv").open(newline="", encoding="utf-8") as handle:
        shuffled_customers = list(csv.DictReader(handle))
    assert [row["city"] for row in original_customers] == CITIES
    assert [row["city"] for row in shuffled_customers] == shuffled
    assert [
        {key: value for key, value in row.items() if key != "city"}
        for row in original_customers
    ] == [
        {key: value for key, value in row.items() if key != "city"}
        for row in shuffled_customers
    ]
    # Every byte except the customer city column is identical across these datasets.
    for path in first.rglob("*"):
        if path.is_file() and path.name != "customers.csv":
            assert path.read_bytes() == (second / path.relative_to(first)).read_bytes()
    models: list[FakeModel | None] = (
        [FakeModel([reply_to_ambiguous_batch]) for _ in range(2)]
        if with_model
        else [None, None]
    )
    baseline = run_decision_pipeline(
        first, tmp_path / "original-results.json", models[0]
    )
    permuted = run_decision_pipeline(
        second, tmp_path / "shuffled-results.json", models[1]
    )
    before = {
        row.model_dump()["customer_id"]: row.model_dump(mode="json")
        for row in baseline.records["customers"]
    }
    after = {
        row.model_dump()["customer_id"]: row.model_dump(mode="json")
        for row in permuted.records["customers"]
    }
    assert {cid: row["decision"] for cid, row in before.items()} == EXPECTED_DECISIONS
    assert before == after  # Includes intent, exact terms, clauses and evidence.
    if with_model:
        left, right = models
        assert left is not None and right is not None
        assert len(left.calls) == len(right.calls) == 1
        assert left.seen == right.seen
        for conversation in left.seen + right.seen:
            for message in conversation:
                assert '"city"' not in message.content
                assert not any(city in message.content for city in CITIES)
