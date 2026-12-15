"""Statement 2 research question: how should transactions be categorised?

    uv run --env-file .env python -m research.compare_categorise --data-dir data/out --repeats 3

For rules_only, model_only and hybrid it reports:
- accuracy on the 500 labelled transactions in the answer key,
- accuracy on research/testset/hard_descriptions.csv (the 30 SCHEMA section 5
  examples plus 30 hand-written descriptions with merchants and phrasing our
  generator never uses; written before measuring, rules not tuned on it),
- model cost per 10,000 transactions and model calls,
- for rules_only and hybrid, how many final decisions (after policy_guard)
  differ from the rules_only run, and planted decisions right.

model_only on the full history needs thousands of calls, so it runs on the 500
labelled transactions only and its cost is scaled to 10k. Model replies vary, so
--repeats runs the model methods several times and reports the spread. Without
MODEL_PROVIDER the model methods fall back to rules and the table says so.
Writes research/categorise_comparison.md.
"""

from __future__ import annotations

import argparse
import csv
import re
import statistics
from pathlib import Path
from typing import Any

from blocks.categorise_transactions.block import (
    CategoriseTransactions,
    CategoriseTransactionsInput,
)
from contract.block import make_context
from contract.model import Model
from contract.scoring import load_key
from contract.store import Store
from research.eval import decision_matches, normalise_customer_key
from usecase.model import make_model
from usecase.run import ROOT, run_usecase

OUT = ROOT / "research" / "categorise_comparison.md"
HARD = ROOT / "research" / "testset" / "hard_descriptions.csv"
METHODS = ("rules_only", "model_only", "hybrid")


FAILED = " **INVALID: 0 model calls (model unreachable; rows are rule fallbacks)**"


def spread(values: list[float], fmt: str) -> str:
    if len(values) == 1:
        return format(values[0], fmt)
    return f"{statistics.mean(values):{fmt}} (min {min(values):{fmt}}, max {max(values):{fmt}})"


def full_run(data_dir: Path, mode: str) -> dict[str, Any]:
    run = run_usecase(
        ROOT / "usecase" / "usecase.yaml",
        data_dir=data_dir,
        unattended=True,
        overrides={"categorise": {"mode": mode}},
        log=lambda _line: None,
        write_record=False,
    )
    step = next(s for s in run.record.steps if s.step_id == "categorise")
    labels = run.outputs["categorise"].label_categories  # type: ignore[attr-defined]
    guard = run.outputs["guard"].decisions  # type: ignore[attr-defined]
    n_txn = raw_transaction_count(data_dir)
    return {
        "labels": {lab.txn_id: lab.category for lab in labels},
        "decisions": {d.customer_id: d.model_dump() for d in guard},
        "cost": step.record.cost_usd if step.record else 0.0,
        "calls": len(step.record.model_calls) if step.record else 0,
        "transactions": n_txn,
    }


def raw_transaction_count(data_dir: Path) -> int:
    store = Store()
    store.load_dir(data_dir)
    return int(store.query("SELECT count(*) AS n FROM raw.transactions")[0]["n"])


def _small_store(meta: dict[str, Any]) -> Store:
    store = Store()
    store.meta = meta
    return store


def labelled_only(
    data_dir: Path, ids: set[str], mode: str, model: Model | None
) -> dict[str, Any]:
    full = Store()
    full.load_dir(data_dir)
    small = _small_store(full.meta)
    for table in ("customers", "accounts", "employers"):
        small.load_rows(f"raw.{table}", full.query(f"SELECT * FROM raw.{table}"))
    every = full.query("SELECT * FROM raw.transactions")
    txns = [r for r in every if r["txn_id"] in ids]
    # An own transfer is verified only when both legs are present (same date and
    # amount, opposite direction, on the account its description names). Keep
    # each labelled leg's partner too, or the slice turns verified transfers into
    # unverified ones that no method may call own_transfer.
    by_leg: dict[tuple[Any, Any, str, str], list[dict[str, Any]]] = {}
    for row in every:
        leg_key = (row["date"], row["amount"], row["direction"], row["account_id"])
        by_leg.setdefault(leg_key, []).append(row)
    partners: dict[str, dict[str, Any]] = {}
    for row in txns:
        other = "debit" if row["direction"] == "credit" else "credit"
        for account in re.findall(r"\bAC\d{5}\b", str(row["description"]).upper()):
            for leg in by_leg.get((row["date"], row["amount"], other, account), []):
                if leg["txn_id"] not in ids:
                    partners[leg["txn_id"]] = leg
    small.load_rows("raw.transactions", [*txns, *partners.values()])
    small.load_rows("raw.label_queue", [{"txn_id": t} for t in sorted(ids)])
    ctx = make_context(store=small, model=model, settings={"mode": mode})
    result = CategoriseTransactions().run(CategoriseTransactionsInput(), ctx)
    return {
        "labels": {lab.txn_id: lab.category for lab in result.output.label_categories},
        "decisions": None,
        "cost": result.record.cost_usd,
        "calls": len(result.record.model_calls),
        "transactions": len(txns),
    }


def hard_set(
    mode: str, model: Model | None
) -> tuple[float, dict[str, float], float, int]:
    rows = list(csv.DictReader(HARD.open(encoding="utf-8")))
    store = _small_store(
        {"statement": 2, "seed": 0, "as_of_date": "2026-11-30", "params": {}}
    )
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
    ctx = make_context(store=store, model=model, settings={"mode": mode})
    result = CategoriseTransactions().run(CategoriseTransactionsInput(), ctx)
    got = {lab.txn_id: lab.category for lab in result.output.label_categories}
    right: dict[str, list[int]] = {"schema": [0, 0], "hand": [0, 0]}
    for txn, row in zip(txns, rows, strict=True):
        right[row["source"]][0] += got.get(txn["txn_id"]) == row["category"]
        right[row["source"]][1] += 1
    total = sum(a for a, _ in right.values()) / len(rows)
    by_source = {k: a / n for k, (a, n) in right.items()}
    return total, by_source, result.record.cost_usd, len(result.record.model_calls)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "out")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    data_dir = args.data_dir.resolve()
    key = load_key(data_dir)
    tx_key = {r["txn_id"]: r["category"] for r in key.records["transactions"]}
    customers, _ = normalise_customer_key(key.records["customers"])
    planted = [
        k
        for k in customers
        if any(t.startswith(("planted_", "lookalike_")) for t in k["tags"])
    ]
    has_model = make_model() is not None

    runs: dict[str, list[dict[str, Any]]] = {}
    for mode in METHODS:
        repeats = args.repeats if (has_model and mode != "rules_only") else 1
        if mode == "rules_only":
            runs[mode] = [full_run(data_dir, mode)]
        else:
            # On the full history hybrid sends ~36,500 low-confidence contexts to
            # the model (far over the run budget), so both model methods are
            # measured on the same 500 labelled transactions.
            runs[mode] = [
                labelled_only(data_dir, set(tx_key), mode, make_model())
                for _ in range(repeats)
            ]
    base = runs["rules_only"][0]["decisions"]

    model_note = (
        "configured"
        if has_model
        else (
            "NONE: model_only and hybrid fell back to rules, so their rows are not a valid comparison"
        )
    )
    lines = [
        "# Research: how should transactions be categorised?",
        "",
        f"- Data: `{data_dir.name}` (seed {key.seed}); model: {model_note}",
        "",
        "| Method | Accuracy (500 labelled) | Cost per 10k txns | Model calls | "
        "Decisions changed vs rules | Planted right |",
        "|---|---|---|---|---|---|",
    ]
    for mode, rs in runs.items():
        accs = [
            sum(r["labels"].get(t) == c for t, c in tx_key.items()) / len(tx_key)
            for r in rs
        ]
        costs = [r["cost"] / max(1, r["transactions"]) * 10000 for r in rs]
        calls = [float(r["calls"]) for r in rs]
        if rs[0]["decisions"] is None:
            bad = has_model and any(r["calls"] == 0 for r in rs)
            lines.append(
                f"| {mode} (500 labelled only){FAILED if bad else ''} | {spread(accs, '.1%')} | ${spread(costs, '.4f')} "
                f"| {spread(calls, '.0f')} | not run on the full history (over the run budget) | - |"
            )
            continue
        changed = [
            float(
                sum(
                    1
                    for cid, d in r["decisions"].items()
                    if base[cid]["decision"] != d["decision"]
                )
            )
            for r in rs
        ]
        right = [
            float(
                sum(
                    decision_matches(k, r["decisions"].get(k["customer_id"]))
                    for k in planted
                )
            )
            for r in rs
        ]
        lines.append(
            f"| {mode} | {spread(accs, '.1%')} | ${spread(costs, '.4f')} | {spread(calls, '.0f')} "
            f"| {spread(changed, '.0f')} | {spread(right, '.0f')}/{len(planted)} |"
        )
    lines += [
        "",
        "## Hard set (60 descriptions: 30 SCHEMA examples, 30 new merchants and phrasing)",
        "",
        "| Method | Accuracy | SCHEMA wording (30) | New wording (30) | Model calls | Cost |",
        "|---|---|---|---|---|---|",
    ]
    for mode in METHODS:
        repeats = args.repeats if (has_model and mode != "rules_only") else 1
        results = [hard_set(mode, make_model()) for _ in range(repeats)]
        bad = has_model and mode != "rules_only" and any(r[3] == 0 for r in results)
        lines.append(
            f"| {mode}{FAILED if bad else ''} | {spread([r[0] for r in results], '.1%')} | "
            f"{spread([r[1]['schema'] for r in results], '.1%')} | "
            f"{spread([r[1]['hand'] for r in results], '.1%')} | "
            f"{spread([float(r[3]) for r in results], '.0f')} | ${spread([r[2] for r in results], '.4f')} |"
        )
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
