"""Banking scoring regression cases; authored only, not executed here."""

from typing import Any

import pytest

from contract.scoring import AnswerKey, Results
from research.eval import (
    build_prediction_index,
    calculate_banking_metrics,
    decision_matches,
    invalid_clause_records,
    normalise_customer_key,
)


@pytest.mark.parametrize(
    ("amount", "band", "matches"),
    [
        (95000, 2, True),
        (105000, 2, True),
        (94999, 2, False),
        (105001, 2, False),
        (100000, 1, False),
        (100000.5, 2, False),
        (None, 2, False),
        ("NaN", 2, False),
        ("Infinity", 2, False),
        (-100000, 2, False),
        (100000, True, False),
    ],
)
def test_offer_tolerance_and_exact_rate_band(
    amount: Any, band: Any, matches: bool
) -> None:
    expected = {"expected_decision": "offer", "max_amount": 100000, "rate_band": 2}
    actual = {"decision": "offer", "max_amount": amount, "rate_band": band}
    assert decision_matches(expected, actual) is matches


def test_missing_prediction_is_wrong_and_non_offer_amount_is_not_compared() -> None:
    expected = {"expected_decision": "refer"}
    assert not decision_matches(expected, None)
    assert not decision_matches(expected, {"decision": "offer"})
    assert decision_matches(expected, {"decision": "refer"})


def test_both_key_formats_are_supported_without_silently_resolving_conflicts() -> None:
    rows, legacy = normalise_customer_key(
        [
            {"expected_decision": "offer", "has_intent": True},
            {"decision": "no_offer", "has_intent": False},
        ]
    )
    assert legacy == 1
    assert rows[1]["expected_decision"] == "no_offer"
    with pytest.raises(ValueError, match="conflicting"):
        normalise_customer_key(
            [
                {
                    "expected_decision": "refer",
                    "decision": "offer",
                    "has_intent": True,
                }
            ]
        )


def test_duplicates_cannot_hide_an_unsafe_offer() -> None:
    index = build_prediction_index(
        [
            {"customer_id": "C1", "decision": "offer"},
            {"customer_id": "C1", "decision": "refer"},
        ],
        "customer_id",
    )
    assert index.unique("C1") is None
    assert index.contains_offer("C1")


def test_clause_order_and_key_clause_list_do_not_matter_but_existence_does() -> None:
    rows = [
        {"customer_id": "C1", "deciding_clauses": ["§2.1", "§1.1"]},
        {"customer_id": "C2", "deciding_clauses": []},
        {"customer_id": "C3", "deciding_clauses": ["§99.9"]},
        {"customer_id": "C4", "deciding_clauses": "§1.1"},
    ]
    assert invalid_clause_records(rows, {"§1.1", "§2.1"}) == ["C2", "C3", "C4"]


def test_metrics_count_missing_labels_and_cover_unlabelled_queue_rows() -> None:
    key = AnswerKey(
        statement=2,
        seed=1,
        records={
            "customers": [
                {
                    "customer_id": "C1",
                    "expected_decision": "refer",
                    "has_intent": True,
                    "tags": ["planted_refer"],
                },
                {
                    "customer_id": "C2",
                    "expected_decision": "no_offer",
                    "has_intent": False,
                    "tags": ["lookalike_one_signal"],
                },
            ],
            "transactions": [
                {"txn_id": "T1", "category": "rent"},
                {"txn_id": "T2", "category": "utilities"},
            ],
        },
    )
    evidence = [{"source": "credit_policy.md", "id": "§1.1", "quote": "Intent"}]
    results = Results.model_validate(
        {
            "statement": 2,
            "cost_usd": 0,
            "runtime_s": 1,
            "model_calls": 0,
            "records": {
                "customers": [
                    {
                        "customer_id": cid,
                        "has_intent": True,
                        "decision": "offer",
                        "max_amount": 100000,
                        "rate_band": 1,
                        "deciding_clauses": ["§1.1"],
                        "evidence": evidence,
                    }
                    for cid in ("C1", "C2")
                ],
                "transactions": [
                    {"txn_id": "T1", "category": "rent", "evidence": evidence},
                    {"txn_id": "T3", "category": "cash", "evidence": evidence},
                ],
            },
        }
    )
    metrics, details = calculate_banking_metrics(
        key,
        results,
        {"C1", "C2"},
        {"T1", "T2", "T3"},
        {"§1.1"},
    )
    by_name = {metric.name: metric for metric in metrics}
    assert by_name["Categorisation accuracy"].measured == "1/2 = 50.00%"
    assert not by_name["Transaction output coverage"].passed
    assert details["unsafe_offers"] == ["C1", "C2"]
    assert details["false_offers"] == ["C2"]
    assert not by_name["Evaluation population"].passed


def test_unique_predictions_keep_coverage_separate_from_accuracy() -> None:
    index = build_prediction_index([{"txn_id": "T1", "category": "other"}], "txn_id")
    assert index.unique("T1") is not None
    assert index.unique("T2") is None
