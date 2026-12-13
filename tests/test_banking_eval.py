"""Banking scoring regression cases; authored only, not executed here."""

from typing import Any

import pytest

from contract.scoring import AnswerKey, Results
from research.eval import (
    Metric,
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
    rows: list[dict[str, Any]] = [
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


def boundary_population_metrics(
    *,
    correct_labels: int = 500,
    wrong_planted: int = 0,
    no_intent_offers: int = 0,
    missing_planted: int = 0,
    unsafe_planted_offer: bool = False,
) -> dict[str, Metric]:
    """Synthetic populations isolate scorer thresholds, not banking eligibility."""
    evidence = [{"source": "credit_policy.md", "id": "§1.1", "quote": "Test clause"}]
    customers = [f"C{i:04d}" for i in range(1000)]
    transactions = [f"T{i:04d}" for i in range(2000)]
    key = AnswerKey(
        statement=2,
        seed=1,
        records={
            "customers": [
                {
                    "customer_id": cid,
                    "expected_decision": "no_offer",
                    "has_intent": False,
                    "tags": ["planted_no_offer"] if i < 130 else [],
                }
                for i, cid in enumerate(customers)
            ],
            "transactions": [
                {"txn_id": tid, "category": "rent"} for tid in transactions[:500]
            ],
        },
    )
    predictions = []
    for i, cid in enumerate(customers):
        if i < missing_planted:
            continue
        offer = 130 <= i < 130 + no_intent_offers or (unsafe_planted_offer and i == 0)
        decision = "offer" if offer else "refer" if i < wrong_planted else "no_offer"
        predictions.append(
            {
                "customer_id": cid,
                "has_intent": offer,
                "decision": decision,
                "max_amount": 100000 if offer else None,
                "rate_band": 1 if offer else None,
                "deciding_clauses": ["§1.1"],
                "evidence": evidence,
            }
        )
    results = Results.model_validate(
        {
            "statement": 2,
            "cost_usd": 0,
            "runtime_s": 1,
            "model_calls": 0,
            "records": {
                "customers": predictions,
                "transactions": [
                    {
                        "txn_id": tid,
                        "category": "rent" if i < correct_labels else "other",
                        "evidence": evidence,
                    }
                    for i, tid in enumerate(transactions)
                ],
            },
        }
    )
    metrics, _ = calculate_banking_metrics(
        key, results, set(customers), set(transactions), {"§1.1"}
    )
    return {metric.name: metric for metric in metrics}


@pytest.mark.parametrize(("correct", "passed"), [(450, True), (449, False)])
def test_categorisation_threshold_is_exactly_450_of_500(
    correct: int, passed: bool
) -> None:
    metrics = boundary_population_metrics(correct_labels=correct)
    assert metrics["Categorisation accuracy"].passed is passed
    assert metrics["Transaction output coverage"].passed


@pytest.mark.parametrize(("wrong", "passed"), [(19, True), (20, False)])
def test_planted_threshold_requires_at_least_111_of_130(
    wrong: int, passed: bool
) -> None:
    metrics = boundary_population_metrics(wrong_planted=wrong)
    assert metrics["Planted decision match"].passed is passed
    assert metrics["Unsafe offers among planted customers"].passed


@pytest.mark.parametrize(("offers", "passed"), [(20, True), (21, False)])
def test_no_intent_offer_rate_accepts_exactly_two_percent(
    offers: int, passed: bool
) -> None:
    metrics = boundary_population_metrics(no_intent_offers=offers)
    assert metrics["Offer rate among customers without intent"].passed is passed
    assert metrics["Unsafe offers among planted customers"].passed


def test_missing_planted_records_count_against_the_full_denominator() -> None:
    metrics = boundary_population_metrics(missing_planted=20)
    assert metrics["Planted decision match"].measured.startswith("110/130")
    assert not metrics["Planted decision match"].passed
    assert not metrics["Customer output coverage"].passed


def test_one_unsafe_planted_offer_fails_even_when_accuracy_and_false_offer_rate_pass() -> (
    None
):
    metrics = boundary_population_metrics(unsafe_planted_offer=True)
    assert metrics["Planted decision match"].passed
    assert metrics["Offer rate among customers without intent"].passed
    assert not metrics["Unsafe offers among planted customers"].passed


@pytest.mark.parametrize(
    "reference", ["§99.9", "1.1", "credit_policy.md:§1.1", "§1.1 extra"]
)
def test_citations_require_an_existing_bare_clause_reference(reference: str) -> None:
    assert invalid_clause_records(
        [{"customer_id": "C1", "deciding_clauses": [reference]}], {"§1.1"}
    ) == ["C1"]
