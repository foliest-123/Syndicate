"""Statement 2 research question: how should transactions be categorised?

    uv run --env-file .env python -m research.compare_categorise --data-dir data/out [--repeats 3]

Runs the whole use case once per method (rules_only, model_only, hybrid) on the
same data folder, and reports for each:
- accuracy on the 500 labelled transactions in the answer key,
- model cost per 10,000 transactions, and model calls,
- how many final decisions (after policy_guard) differ from the rules_only run,
  and how many planted decisions are right.
Model replies vary a little, so with a model set, --repeats runs the model
methods several times and reports the spread. Without MODEL_PROVIDER it says so:
model_only and hybrid then fall back to rules and the comparison is not valid.
Writes research/categorise_comparison.md.
"""

from __future__ import annotations

import argparse
import csv
import statistics
from pathlib import Path
from typing import Any

from blocks.categorise_transactions.block import (
    CategoriseTransactions,
    CategoriseTransactionsInput,
)
from contract.block import make_context
from contract.model import Model, make_model
from contract.scoring import load_key
from contract.store import Store
from research.eval import decision_right
from usecase.run import ROOT, run_usecase

OUT = ROOT / "research" / "categorise_comparison.md"
METHODS = ("rules_only", "model_only", "hybrid")


def one_run(data_dir: Path, mode: str) -> dict[str, Any]:
    run = run_usecase(
        ROOT / "usecase" / "usecase.yaml",
        data_dir=data_dir,
        unattended=True,
        overrides={"categorise": {"mode": mode}},
        log=lambda _line: None,
        write_record=False,
    )
    cat = run.outputs["categorise"]
    guard = run.outputs["guard"]
    n_txn = next(
        (
            s.record.reads[0].rows
            for s in run.record.steps
            if s.step_id == "categorise" and s.record
        ),
        None,
    )
    cost = sum(
        s.record.cost_usd
        for s in run.record.steps
        if s.step_id == "categorise" and s.record
    )
    calls = sum(
        len(s.record.model_calls)
        for s in run.record.steps
        if s.step_id == "categorise" and s.record
    )
    return {
        "status": run.record.status,
        "labels": {lab.txn_id: lab.category for lab in cat.label_categories},  # type: ignore[attr-defined]
        "methods": [lab.method for lab in cat.label_categories],  # type: ignore[attr-defined]
        "decisions": {d.customer_id: d.model_dump() for d in guard.decisions},  # type: ignore[attr-defined]
        "cost": cost,
        "calls": calls,
        "transactions": n_txn,
    }


def spread_text(values: list[float], fmt: str) -> str:
    if len(values) == 1:
        return format(values[0], fmt)
    mean = statistics.mean(values)
    return f"{mean:{fmt}} (min {min(values):{fmt}}, max {max(values):{fmt}})"


def labelled_only(
    data_dir: Path, ids: set[str], mode: str, model: Model | None
) -> dict[str, Any]:
    """model_only on the whole history needs thousands of calls, so it is measured
    on the labelled transactions only (same rows, same block) and its cost is
    scaled to 10k transactions. Its effect on decisions is not measured."""
    full = Store()
    full.load_dir(data_dir)
    small = Store()
    small.meta = full.meta
    for table in ("customers", "accounts", "employers"):
        small.load_rows(f"raw.{table}", full.query(f"SELECT * FROM raw.{table}"))
    txns = [
        r for r in full.query("SELECT * FROM raw.transactions") if r["txn_id"] in ids
    ]
    small.load_rows("raw.transactions", txns)
    small.load_rows("raw.label_queue", [{"txn_id": t} for t in sorted(ids)])
    ctx = make_context(
        store=small,
        model=model,
        settings={"mode": mode, "confidence_threshold": 0.8, "batch_size": 50},
    )
    out = CategoriseTransactions().run(CategoriseTransactionsInput(), ctx)
    rec = out.record
    return {
        "status": "ok",
        "labels": {lab.txn_id: lab.category for lab in out.output.label_categories},
        "methods": [lab.method for lab in out.output.label_categories],
        "decisions": None,
        "cost": rec.cost_usd,
        "calls": len(rec.model_calls),
        "transactions": len(txns),
    }


HARD = ROOT / "research" / "testset" / "hard_descriptions.csv"


def hard_set(
    mode: str, model: Model | None
) -> tuple[float, float, int, dict[str, float]]:
    """Accuracy on research/testset/hard_descriptions.csv: the 30 SCHEMA examples
    (the wording both teams agreed) and 30 hand-written ones with merchant names
    and phrasing our generator never uses. Written before measuring; the rules
    were not tuned on it."""
    rows = list(csv.DictReader(HARD.open(encoding="utf-8")))
    store = Store()
    store.meta = {"statement": 2, "seed": 0, "as_of_date": "2026-11-30", "params": {}}
    store.load_rows("raw.customers", [{"customer_id": "CU0001", "city": "Pune",
                    "employment_type": "salaried", "employer_id": "EM001", "months_with_bank": 60}])  # fmt: skip
    store.load_rows("raw.accounts", [{"account_id": "AC00001", "customer_id": "CU0001",
                    "type": "current", "opened_on": "2020-01-01", "joint_with": None}])  # fmt: skip
    store.load_rows("raw.employers", [
        {"employer_id": "EM001", "name": "Kestrelworks Technologies Pvt Ltd", "sector": "it_services"},
        {"employer_id": "EM002", "name": "Bluefinch Logistics Ltd", "sector": "logistics"},
    ])  # fmt: skip
    txns = [
        {"txn_id": f"TX{i:08d}", "account_id": "AC00001", "date": "2026-11-01",
         "amount": 1000.0, "direction": r["direction"], "balance_after": 100000.0,
         "description": r["description"]}
        for i, r in enumerate(rows, 1)
    ]  # fmt: skip
    store.load_rows("raw.transactions", txns)
    store.load_rows("raw.label_queue", [{"txn_id": t["txn_id"]} for t in txns])
    ctx = make_context(store=store, model=model,
                       settings={"mode": mode, "confidence_threshold": 0.8, "batch_size": 50})  # fmt: skip
    out = CategoriseTransactions().run(CategoriseTransactionsInput(), ctx)
    got = {lab.txn_id: lab.category for lab in out.output.label_categories}
    right = {"schema": [0, 0], "hand": [0, 0]}
    for t, r in zip(txns, rows, strict=True):
        right[r["source"]][0] += got.get(t["txn_id"]) == r["category"]
        right[r["source"]][1] += 1
    by_source = {k: a / n for k, (a, n) in right.items()}
    total = sum(a for a, _ in right.values()) / len(rows)
    return total, out.record.cost_usd, len(out.record.model_calls), by_source


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "out")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    data_dir = args.data_dir.resolve()
    key = load_key(data_dir)
    tx_key = {r["txn_id"]: r["category"] for r in key.records["transactions"]}
    cust_key = key.records["customers"]
    planted = [
        k
        for k in cust_key
        if any(t.startswith(("planted_", "lookalike_")) for t in k["tags"])
    ]
    has_model = make_model() is not None

    runs: dict[str, list[dict[str, Any]]] = {}
    for mode in METHODS:
        repeats = args.repeats if (has_model and mode != "rules_only") else 1
        if mode == "model_only":
            runs[mode] = [
                labelled_only(data_dir, set(tx_key), mode, make_model())
                for _ in range(repeats)
            ]
        else:
            runs[mode] = [one_run(data_dir, mode) for _ in range(repeats)]
    base = runs["rules_only"][0]["decisions"]

    lines = [
        "# Research: how should transactions be categorised?",
        "",
        f"- Data: `{data_dir.name}` (seed {key.seed}); model: "
        + (
            "configured"
            if has_model
            else "NONE (model methods fell back to rules; not a valid comparison)"
        ),
        "",
        "| Method | Accuracy (500 labelled) | Cost per 10k txns | Model calls | Decisions changed vs rules | Planted right |",
        "|---|---|---|---|---|---|",
    ]
    for mode, rs in runs.items():
        accs = [
            sum(r["labels"].get(t) == c for t, c in tx_key.items()) / len(tx_key)
            for r in rs
        ]
        costs = [r["cost"] / max(1, r["transactions"] or 1) * 10000 for r in rs]
        if rs[0]["decisions"] is None:
            lines.append(
                f"| {mode} (500 labelled only) | {spread_text(accs, '.1%')} | "
                f"${spread_text(costs, '.4f')} | {spread_text([float(r['calls']) for r in rs], '.0f')} "
                "| not measured (full run exceeds the model budget) | - |"
            )
            continue
        changed = [
            sum(
                1
                for cid, d in r["decisions"].items()
                if base.get(cid, {}).get("decision") != d["decision"]
            )
            for r in rs
        ]
        right = [
            sum(
                decision_right(k, r["decisions"].get(k["customer_id"])) for k in planted
            )
            for r in rs
        ]

        spread = spread_text
        lines.append(
            f"| {mode} | {spread(accs, '.1%')} | ${spread(costs, '.4f')} | "
            f"{spread([float(r['calls']) for r in rs], '.0f')} | {spread([float(c) for c in changed], '.0f')} | "
            f"{spread([float(x) for x in right], '.0f')}/{len(planted)} |"
        )
    lines += [
        "",
        "## Hard set (research/testset/hard_descriptions.csv, 60 descriptions)",
        "",
        "| Method | Accuracy | SCHEMA wording (30) | New merchants and phrasing (30) | Model calls | Cost |",
        "|---|---|---|---|---|---|",
    ]
    for mode in METHODS:
        repeats = args.repeats if (has_model and mode != "rules_only") else 1
        results = [hard_set(mode, make_model()) for _ in range(repeats)]
        lines.append(
            f"| {mode} | {spread_text([r[0] for r in results], '.1%')} | "
            f"{spread_text([r[3]['schema'] for r in results], '.1%')} | "
            f"{spread_text([r[3]['hand'] for r in results], '.1%')} | "
            f"{spread_text([float(r[2]) for r in results], '.0f')} | "
            f"${spread_text([r[1] for r in results], '.4f')} |"
        )
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
