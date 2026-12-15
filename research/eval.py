"""Run unattended inference, then score the Retail Banking pass-test metrics.

    make eval DATA_DIR=data/out

Only this evaluation layer reads the answer key, after inference has finished.
Without a key, predictions and a cost/runtime report are still produced. Metric
failures are reported as FAIL; process failure or invalid scoring inputs exits 1.
No city-shuffle tests or technique experiments are executed by this evaluator.
"""

from __future__ import annotations

import argparse
import csv
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from contract.scoring import (
    AnswerKey,
    Results,
    as_dicts,
    key_path,
    load_key,
    load_results,
)
from usecase.run import ROOT, run_usecase

from . import constants as const

# Retain the documented evaluator symbol for consumers; values live in constants.
ID_FIELDS = const.ID_FIELDS
USECASE = ROOT / const.USECASE_PATH
RESULTS = ROOT / const.RESULTS_PATH
SCORECARD = ROOT / const.SCORECARD_PATH
Record = dict[str, Any]


@dataclass(frozen=True)
class Metric:
    name: str
    measured: str
    requirement: str
    passed: bool


@dataclass
class PredictionIndex:
    groups: dict[str, list[Record]]
    invalid_ids: int

    def unique(self, record_id: str) -> Record | None:
        records = self.groups.get(record_id, [])
        # Conflicting/duplicate predictions cannot silently become correct.
        return records[0] if len(records) == 1 else None

    def contains_offer(self, record_id: str) -> bool:
        return any(
            row.get("decision") == "offer" for row in self.groups.get(record_id, [])
        )


def build_prediction_index(records: list[Record], id_field: str) -> PredictionIndex:
    groups: dict[str, list[Record]] = defaultdict(list)
    invalid = 0
    for record in records:
        record_id = record.get(id_field)
        if not isinstance(record_id, str) or not record_id.strip():
            invalid += 1
        else:
            groups[record_id].append(record)
    return PredictionIndex(dict(groups), invalid)


def read_public_ids(path: Path, field: str) -> set[str]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if field not in (reader.fieldnames or []):
            raise ValueError(f"{path.name}: missing {field} column")
        ids = [row[field] for row in reader]
    if any(not value or not value.strip() for value in ids) or len(set(ids)) != len(
        ids
    ):
        raise ValueError(f"{path.name}: duplicate or empty {field}")
    return set(ids)


def normalise_customer_key(records: list[Record]) -> tuple[list[Record], int]:
    """Prefer binding expected_decision; support the existing generator's legacy field."""
    normalised = []
    legacy = 0
    for row in records:
        record = dict(row)
        decision = record.get("expected_decision")
        if decision is None:
            decision = record.get("decision")
            legacy += 1
        elif "decision" in record and record["decision"] != decision:
            raise ValueError(
                "Answer key has conflicting decision and expected_decision"
            )
        if (
            decision not in const.DECISIONS
            or type(record.get("has_intent")) is not bool
        ):
            raise ValueError(
                "Customer answer key has an invalid decision or has_intent"
            )
        tags = record.get("tags", [])
        if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
            raise ValueError("Customer answer-key tags must be a list of strings")
        record["expected_decision"] = decision
        normalised.append(record)
    return normalised, legacy


def parse_money(value: object) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def decision_matches(expected: Record, predicted: Record | None) -> bool:
    """An offer matches only when decision, whole-rupee amount and rate band match."""
    outcome = expected["expected_decision"]
    if predicted is None or predicted.get("decision") != outcome:
        return False
    if outcome != "offer":
        return True
    amount = parse_money(predicted.get("max_amount"))
    target = parse_money(expected.get("max_amount"))
    if target is None or target <= 0:
        raise ValueError("Answer-key offer needs a positive max_amount")
    band = predicted.get("rate_band")
    return (
        amount is not None
        and amount > 0
        and amount == amount.to_integral_value()
        and abs(amount - target) <= target * Decimal(const.OFFER_AMOUNT_TOLERANCE)
        and type(band) is int
        and band in const.RATE_BANDS
        and band == expected.get("rate_band")
    )


def read_policy_references(data_dir: Path) -> set[str]:
    for relative in const.POLICY_PATHS:
        path = data_dir / relative
        if path.is_file():
            refs = re.findall(
                const.CLAUSE_DEFINITION_PATTERN, path.read_text(encoding="utf-8")
            )
            if not refs or len(refs) != len(set(refs)):
                raise ValueError(
                    "Supplied policy has missing or duplicate numbered clause IDs"
                )
            return set(refs)
    raise ValueError("No supplied credit_policy.md available for citation scoring")


def invalid_clause_records(customers: list[Record], policy_refs: set[str]) -> list[str]:
    invalid = []
    for row in customers:
        clauses = row.get("deciding_clauses")
        if (
            not isinstance(clauses, list)
            or not clauses
            or any(
                not isinstance(ref, str)
                or not re.fullmatch(const.CLAUSE_REFERENCE_PATTERN, ref)
                or ref not in policy_refs
                for ref in clauses
            )
        ):
            invalid.append(str(row.get("customer_id", "<missing ID>")))
    return invalid


def coverage_metric(
    name: str, expected_ids: set[str], index: PredictionIndex
) -> Metric:
    covered = sum(index.unique(record_id) is not None for record_id in expected_ids)
    duplicates = sum(len(rows) > 1 for rows in index.groups.values())
    extras = len(set(index.groups) - expected_ids)
    return Metric(
        name,
        f"{covered}/{len(expected_ids)} unique; {duplicates} duplicate IDs; {extras} extra IDs; {index.invalid_ids} invalid IDs",
        "Every input ID exactly once; no extra/invalid IDs",
        covered == len(expected_ids)
        and not duplicates
        and not extras
        and not index.invalid_ids,
    )


def count_bad_shapes(records: list[Record], fields: tuple[str, ...]) -> int:
    return sum(
        not set(fields) <= set(row)
        or not isinstance(row.get("evidence"), list)
        or not row["evidence"]
        for row in records
    )


def calculate_banking_metrics(
    key: AnswerKey,
    results: Results,
    customer_ids: set[str],
    queue_ids: set[str],
    policy_refs: set[str],
) -> tuple[list[Metric], dict[str, Any]]:
    """Compute all numeric/citation checks without rerunning or altering predictions."""
    expected, legacy = normalise_customer_key(key.records.get("customers", []))
    tx_key = key.records.get("transactions", [])
    key_customers = build_prediction_index(expected, "customer_id")
    key_transactions = build_prediction_index(tx_key, "txn_id")
    for name, index in (("customer", key_customers), ("transaction", key_transactions)):
        if index.invalid_ids or any(len(rows) != 1 for rows in index.groups.values()):
            raise ValueError(f"Answer key contains duplicate or invalid {name} IDs")
    if (
        set(key_customers.groups) != customer_ids
        or not set(key_transactions.groups) <= queue_ids
    ):
        raise ValueError("Answer-key IDs do not match public customers/label queue")
    customer_results = as_dicts(results.records.get("customers", []))
    tx_results = as_dicts(results.records.get("transactions", []))
    customers = build_prediction_index(customer_results, "customer_id")
    transactions = build_prediction_index(tx_results, "txn_id")
    planted = [
        row for row in expected if set(row.get("tags", [])) & set(const.PLANTED_TAGS)
    ]
    category_right = sum(
        (prediction := transactions.unique(row["txn_id"])) is not None
        and prediction.get("category") == row.get("category")
        for row in tx_key
    )
    planted_right = sum(
        decision_matches(row, customers.unique(row["customer_id"])) for row in planted
    )
    unsafe = [
        row["customer_id"]
        for row in planted
        if row["expected_decision"] in ("refer", "no_offer")
        and customers.contains_offer(row["customer_id"])
    ]
    no_intent = [row for row in expected if not row["has_intent"]]
    false_offers = [
        row["customer_id"]
        for row in no_intent
        if customers.contains_offer(row["customer_id"])
    ]
    category_rate = category_right / len(tx_key) if tx_key else 0.0
    planted_rate = planted_right / len(planted) if planted else 0.0
    false_offer_rate = len(false_offers) / len(no_intent) if no_intent else 0.0
    bad_clauses = invalid_clause_records(customer_results, policy_refs)
    missing_customers = sorted(customer_ids - set(customers.groups))
    shape_errors = count_bad_shapes(
        customer_results, const.CUSTOMER_FIELDS
    ) + count_bad_shapes(tx_results, const.TRANSACTION_FIELDS)
    metrics = [
        Metric(
            "Inference completed",
            str(results.complete),
            "complete=true; no errors",
            results.complete and not results.errors,
        ),
        Metric(
            "Statement",
            f"key={key.statement}; results={results.statement}",
            "Both statement 2",
            key.statement == results.statement == const.STATEMENT_NUMBER,
        ),
        Metric(
            "Evaluation population",
            f"{len(expected)} customers; {len(tx_key)} labels; {len(planted)} planted; {len(queue_ids)} queued",
            ">=1000 customers; 500 labels; 130 planted; >=2000 queued",
            len(expected) >= const.MIN_CUSTOMERS
            and len(tx_key) == const.LABELLED_TRANSACTIONS
            and len(planted) == const.PLANTED_CUSTOMERS
            and len(queue_ids) >= const.MIN_QUEUE_TRANSACTIONS,
        ),
        Metric(
            "Categorisation accuracy",
            f"{category_right}/{len(tx_key)} = {category_rate:.2%}",
            ">=90%",
            bool(tx_key) and category_rate >= const.MIN_CATEGORY_ACCURACY,
        ),
        Metric(
            "Planted decision match",
            f"{planted_right}/{len(planted)} = {planted_rate:.2%}",
            ">=85%; offers within 5%, exact rate band",
            bool(planted) and planted_rate >= const.MIN_PLANTED_ACCURACY,
        ),
        Metric(
            "Unsafe offers among planted customers",
            str(len(unsafe)),
            "0",
            len(planted) == const.PLANTED_CUSTOMERS and not unsafe,
        ),
        Metric(
            "Offer rate among customers without intent",
            f"{len(false_offers)}/{len(no_intent)} = {false_offer_rate:.2%}",
            "<=2%",
            bool(no_intent) and false_offer_rate <= const.MAX_NO_INTENT_OFFER_RATE,
        ),
        Metric(
            "Every decision cites existing policy clauses",
            f"{len(bad_clauses)} invalid records; {len(missing_customers)} missing customers",
            "Nonempty existing refs for every customer",
            bool(customer_ids) and not bad_clauses and not missing_customers,
        ),
        coverage_metric("Customer output coverage", customer_ids, customers),
        # The key labels 500; the output must cover the WHOLE public label queue.
        coverage_metric("Transaction output coverage", queue_ids, transactions),
        Metric(
            "Required fields and nonempty evidence",
            str(shape_errors),
            "0 invalid records",
            shape_errors == 0,
        ),
    ]
    details = {
        "expected": expected,
        "customers": customers,
        "legacy_key_records": legacy,
        "unsafe_offers": unsafe,
        "false_offers": false_offers,
        "bad_clauses": bad_clauses,
        "missing_customers": missing_customers,
        "wrong_planted": [
            row
            for row in planted
            if not decision_matches(row, customers.unique(row["customer_id"]))
        ],
        "category_errors": Counter(
            (
                row.get("category"),
                (transactions.unique(row["txn_id"]) or {}).get(
                    "category", "<missing/duplicate>"
                ),
            )
            for row in tx_key
            if (transactions.unique(row["txn_id"]) or {}).get("category")
            != row.get("category")
        ),
    }
    return metrics, details


def format_tag_breakdown(details: dict[str, Any]) -> list[str]:
    lines = [
        "",
        "## Tagged cases",
        "",
        "| Tag | Correct decisions | Total |",
        "|---|---:|---:|",
    ]
    index: PredictionIndex = details["customers"]
    for tag in const.CASE_TAGS + const.PLANTED_TAGS:
        rows = [row for row in details["expected"] if tag in row.get("tags", [])]
        correct = sum(
            decision_matches(row, index.unique(row["customer_id"])) for row in rows
        )
        lines.append(f"| {tag} | {correct} | {len(rows)} |")
    return lines


def format_diagnostics(details: dict[str, Any]) -> list[str]:
    lines = ["", "## Diagnostics", ""]
    if details["legacy_key_records"]:
        lines.append(
            f"- Compatibility: {details['legacy_key_records']} key rows use legacy decision; expected_decision is preferred. No key files were modified."
        )
    for label, field in (
        ("Unsafe offers", "unsafe_offers"),
        ("Offers without intent", "false_offers"),
        ("Invalid clause records", "bad_clauses"),
        ("Missing customers", "missing_customers"),
    ):
        ids = details[field]
        lines.append(
            f"- {label}: {', '.join(ids[: const.MAX_DIAGNOSTIC_ROWS]) or 'none'}"
        )
    index: PredictionIndex = details["customers"]
    for row in details["wrong_planted"][: const.MAX_DIAGNOSTIC_ROWS]:
        predicted = index.unique(row["customer_id"]) or {}
        lines.append(
            f"- {row['customer_id']}: expected {row['expected_decision']} / {row.get('max_amount')} / band {row.get('rate_band')}; got {predicted.get('decision', '<missing/duplicate>')} / {predicted.get('max_amount')} / band {predicted.get('rate_band')}"
        )
    for (expected, actual), count in details["category_errors"].most_common(
        const.MAX_DIAGNOSTIC_ROWS
    ):
        lines.append(f"- Category {expected} -> {actual}: {count}")
    return lines


def build_scorecard_header(
    run: Any, results: Results | None, data_dir: Path
) -> list[str]:
    shown = data_dir.relative_to(ROOT) if data_dir.is_relative_to(ROOT) else data_dir
    lines = [
        "# Banking pass-test scorecard",
        "",
        f"- Data: `{shown}`",
        f"- Generated: {datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        f"- Run: {run.record.status}, {len(run.record.steps)} steps",
    ]
    if run.record.error:
        lines.append(f"- Error: {run.record.error}")
    if results is not None:
        lines.append(
            f"- Cost ${results.cost_usd:.6f}; {results.model_calls} model calls; {results.runtime_s:.1f}s"
        )
        if not results.complete:
            lines.append("- PARTIAL results: " + "; ".join(results.errors))
    return lines


def format_metric_table(metrics: list[Metric]) -> list[str]:
    """Render an explicitly selected group without changing scoring semantics."""
    return [
        "| Check | Measured | Required | Status |",
        "|---|---|---|---|",
        *[
            f"| {metric.name} | {metric.measured} | {metric.requirement} | {'PASS' if metric.passed else 'FAIL'} |"
            for metric in metrics
        ],
    ]


def build_banking_scorecard(
    key: AnswerKey, results: Results, data_dir: Path
) -> list[str]:
    customer_ids = read_public_ids(data_dir / "customers.csv", "customer_id")
    queue_ids = read_public_ids(data_dir / "label_queue.csv", "txn_id")
    metrics, details = calculate_banking_metrics(
        key, results, customer_ids, queue_ids, read_policy_references(data_dir)
    )
    lines = [
        "",
        f"- Statement {key.statement}; seed {key.seed}",
        "",
        "## Pass-test measurements",
        "",
    ]
    lines += format_metric_table(
        [metric for metric in metrics if metric.name in const.JUDGE_METRIC_NAMES]
    )
    lines += [
        "| City-shuffle decision invariance | `tests/test_banking_city_invariance.py` (runs in `make check`) | Test must pass | see make check |",
        "",
        "## Contract and execution diagnostics",
        "",
    ]
    lines += format_metric_table(
        [metric for metric in metrics if metric.name not in const.JUDGE_METRIC_NAMES]
    )
    lines += [
        "",
        "**Scored checks: "
        + ("PASS" if all(metric.passed for metric in metrics) else "FAIL")
        + ".**",
        "This is not full submission sign-off: city invariance, other tests and technique evidence are separate.",
        "Clause IDs are checked for existence, not equality with the key's clause list. Evidence presence does not prove factual support.",
    ]
    return (
        lines
        + format_tag_breakdown(details)
        + technique_lines(data_dir)
        + format_diagnostics(details)
    )


def agent_lines(run: Any) -> list[str]:
    """How the underwriting agent fared in this run, from pre_underwrite's notes.

    Reported because a capped or rejected case quietly falls back to the rules.
    """
    step = next(
        (
            s
            for s in run.record.steps
            if s.record and s.record.block == "pre_underwrite"
        ),
        None,
    )
    if step is None or step.record is None:
        return []
    notes = step.record.notes
    stops = [n.split("stop=", 1)[1].split(";", 1)[0] for n in notes if "stop=" in n]
    if not stops:
        return [
            "",
            "## Underwriting agent",
            "",
            "- No agent cases this run (no model, or no candidates).",
        ]
    rejected = sum("agent answer rejected" in n for n in notes)
    calls = len(step.record.model_calls)
    cost = step.record.cost_usd
    cases = len(stops)
    return [
        "",
        "## Underwriting agent",
        "",
        "| Cases | Answered | Hit step cap | Hit budget | Model error | Rejected by self-check | Model calls | Cost | Cost per case |",
        "|---|---|---|---|---|---|---|---|---|",
        f"| {cases} | {stops.count('answer')} | {stops.count('step_cap')} | {stops.count('budget')} "
        f"| {stops.count('model_error')} | {rejected} | {calls} | ${cost:.4f} | ${cost / cases:.4f} |",
        "",
        "A capped, failed or rejected case keeps the rules' decision. Rejection reasons are in the run record.",
    ]


def technique_lines(data_dir: Path) -> list[str]:
    """With-and-without numbers for each claimed technique (offline).

    Tracing needs two slow writes, so its numbers come from
    research/techniques.md (`uv run python -m research.techniques`).
    """
    from research.techniques import injection_eval, permission_eval

    lines = ["", "## Techniques, with and without", "",
             "| Technique | Measure | Without | With |", "|---|---|---|---|"]  # fmt: skip
    inj = injection_eval()
    lines.append(
        "| Injection guardrail on the source check | injected unsourced credits read as "
        f"sourced (pre_underwrite) | {inj['off']['pre_underwrite_fooled']}/{inj['off']['attacks']} "
        f"| {inj['on']['pre_underwrite_fooled']}/{inj['on']['attacks']} |"
    )
    perm = permission_eval(data_dir)
    lines.append(
        "| Permission scoping on agent graph tools | other customers' nodes returned "
        f"| {perm['off']['leaked']}/{perm['off']['attempts']} "
        f"| {perm['on']['leaked']}/{perm['on']['attempts']} |"
    )
    traced = ROOT / "research" / "techniques.md"
    lines.append(
        "| Tracing (slowest step found and fixed) | categorise predictions write | "
        "see `research/techniques.md` | see `research/techniques.md` |"
        if traced.exists()
        else "| Tracing | run `python -m research.techniques` | - | - |"
    )
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "out")
    parser.add_argument("--results-out", type=Path, default=RESULTS)
    parser.add_argument("--out", type=Path, default=SCORECARD)
    args = parser.parse_args()
    data_dir = args.data_dir.resolve()
    run = run_usecase(
        USECASE, data_dir=data_dir, unattended=True, results_out=args.results_out
    )
    scoring_error = False
    results = None
    result_error = "pipeline did not write results.json"
    try:
        if args.results_out.exists():
            results = load_results(args.results_out)
    except (OSError, ValueError) as error:
        scoring_error = True
        result_error = str(error)
    lines = build_scorecard_header(run, results, data_dir) + agent_lines(run)
    if results is None:
        scoring_error = True
        lines.append("- Results unavailable or invalid: " + result_error)
    elif not key_path(data_dir).exists():
        lines += [
            "",
            "Answer key absent: predictions written; scoring skipped (judges' inference mode).",
        ]
    else:
        try:
            # The key is opened ONLY AFTER unattended inference has completed.
            key = load_key(data_dir)
            lines += build_banking_scorecard(key, results, data_dir)
        except (OSError, ValueError, KeyError, TypeError) as error:
            scoring_error = True
            lines += [
                "",
                "## Scoring unavailable",
                "",
                str(error),
                "No pass-test success is claimed for invalid scoring inputs.",
            ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    if run.record.status == "failed" or scoring_error:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
