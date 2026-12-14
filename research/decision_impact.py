"""How many final decisions change with each categorisation method?

    uv run --env-file .env python -m research.decision_impact --data-dir data/out

A full run with the model is too expensive (hybrid sends ~36,500 low-confidence
transaction contexts to the model on the full history), so this runs the whole
use case on customer slices cut from the same data folder:

- hybrid: a 50-customer slice (every decision group: planted offers, referrals,
  no-offers, both look-alike groups and ordinary customers);
- model_only: a 10-customer slice from the same groups (it sends every context).

Each slice runs end to end with rules_only and with the method, and the final
decisions (after policy_guard) are compared customer by customer. The slice's
answer key is read only after both runs, to count planted decisions right.
Writes research/decision_impact.md. Joint accounts whose second holder is not in
the slice are kept as sole accounts of the first holder.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from contract.scoring import load_key
from research.eval import decision_matches, normalise_customer_key
from usecase.model import make_model
from usecase.run import ROOT, run_usecase

OUT = ROOT / "research" / "decision_impact.md"
GROUPS = {
    "planted offer": range(1, 16),
    "planted refer": range(61, 66),
    "refer (large credit / gift)": range(76, 81),
    "planted no-offer": range(91, 96),
    "no-offer (salary history)": range(106, 109),
    "look-alike, one signal": range(111, 114),
    "look-alike, bank mortgage": range(121, 124),
    "ordinary": range(131, 142),
}
SMALL = [1, 2, 5, 61, 62, 77, 91, 106, 111, 131]


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def _write(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def make_slice(src: Path, numbers: list[int], dest: Path) -> None:
    keep = {f"CU{n:04d}" for n in numbers}
    dest.mkdir(parents=True)
    shutil.copy(src / "meta.json", dest / "meta.json")
    for policy in (src / "credit_policy.md", src / "policy"):
        if policy.is_file():
            shutil.copy(policy, dest / policy.name)
        elif policy.is_dir():
            shutil.copytree(policy, dest / policy.name)
    fields, accounts = _read(src / "accounts.csv")
    kept_accounts = []
    for account in accounts:
        if account["customer_id"] in keep:
            if account["joint_with"] and account["joint_with"] not in keep:
                account = {**account, "joint_with": ""}
            kept_accounts.append(account)
    _write(dest / "accounts.csv", fields, kept_accounts)
    account_ids = {a["account_id"] for a in kept_accounts}
    for name, column, allowed in [
        ("customers.csv", "customer_id", keep),
        ("bureau_summary.csv", "customer_id", keep),
        ("bureau_loans.csv", "customer_id", keep),
        ("transactions.csv", "account_id", account_ids),
        ("employers.csv", None, None),
    ]:
        fields, rows = _read(src / name)
        if column and allowed is not None:
            rows = [r for r in rows if r[column] in allowed]
        _write(dest / name, fields, rows)
    txn_ids = {r["txn_id"] for r in _read(dest / "transactions.csv")[1]}
    fields, queue = _read(src / "label_queue.csv")
    _write(
        dest / "label_queue.csv", fields, [r for r in queue if r["txn_id"] in txn_ids]
    )
    key = json.loads((src / "_key" / "answer_key.json").read_text(encoding="utf-8"))
    key["records"]["customers"] = [
        r for r in key["records"]["customers"] if r["customer_id"] in keep
    ]
    key["records"]["transactions"] = [
        r for r in key["records"]["transactions"] if r["txn_id"] in txn_ids
    ]
    (dest / "_key").mkdir()
    (dest / "_key" / "answer_key.json").write_text(json.dumps(key), encoding="utf-8")


def run(data_dir: Path, mode: str, budget: float) -> dict[str, Any]:
    model = None
    if mode != "rules_only":
        model = make_model({**os.environ, "MODEL_BUDGET_USD": str(budget)})
        if model is None:
            raise SystemExit("No model configured: run with --env-file .env")
    result = run_usecase(
        ROOT / "usecase" / "usecase.yaml",
        data_dir=data_dir,
        unattended=True,
        model=model,
        overrides={"categorise": {"mode": mode}},
        log=lambda _line: None,
        write_record=False,
    )
    step = next(s for s in result.record.steps if s.step_id == "categorise")
    notes = step.record.notes if step.record else []
    problems = {
        n[:140]
        for n in notes
        if any(
            w in n.lower()
            for w in ("budget", "unavailable", "failure", "fallback", "invalid")
        )
    }
    fallback = "; ".join(sorted(problems))
    return {
        "status": result.record.status,
        "decisions": {
            d.customer_id: d.model_dump()
            for d in result.outputs["guard"].decisions  # type: ignore[attr-defined]
        },
        "cost": step.record.cost_usd if step.record else 0.0,
        "calls": len(step.record.model_calls) if step.record else 0,
        "seconds": step.seconds,
        "fallback": fallback,
    }


def compare(src: Path, numbers: list[int], mode: str, budget: float) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "slice"
        make_slice(src, numbers, data)
        base = run(data, "rules_only", budget)
        other = run(data, mode, budget)
        customers, _ = normalise_customer_key(load_key(data).records["customers"])
    changed = [
        (cid, d["decision"], other["decisions"][cid]["decision"])
        for cid, d in base["decisions"].items()
        if other["decisions"].get(cid, {}).get("decision") != d["decision"]
    ]
    amounts = sum(
        1
        for cid, d in base["decisions"].items()
        if d["decision"] == "offer"
        and other["decisions"].get(cid, {}).get("decision") == "offer"
        and other["decisions"][cid]["max_amount"] != d["max_amount"]
    )
    right = {
        name: sum(
            decision_matches(k, r["decisions"].get(k["customer_id"])) for k in customers
        )
        for name, r in (("rules_only", base), (mode, other))
    }
    invalid = " **INVALID: 0 model calls**" if other["calls"] == 0 else ""
    lines = [
        f"| {mode}{invalid} | {len(numbers)} | {other['calls']} | ${other['cost']:.4f} | "
        f"{other['seconds']:.0f} s | {len(changed)} | {amounts} | "
        f"{right['rules_only']}/{len(customers)} | {right[mode]}/{len(customers)} |"
    ]
    detail = [f"- {mode}: {cid} {a} -> {b}" for cid, a, b in changed]
    if other["fallback"]:
        detail.append(f"- {mode}: budget note: {other['fallback'][:160]}")
    return lines + detail


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "out")
    parser.add_argument(
        "--budget", type=float, default=3.0, help="model cap per slice run"
    )
    args = parser.parse_args()
    src = args.data_dir.resolve()
    big = [n for numbers in GROUPS.values() for n in numbers]
    rows: list[str] = []
    details: list[str] = []
    for mode, numbers in (("hybrid", big), ("model_only", SMALL)):
        out = compare(src, numbers, mode, args.budget)
        rows.append(out[0])
        details += out[1:]
    lines = [
        "# Research: how many final decisions change with each method?",
        "",
        f"Whole use case on customer slices of `{src.name}`, rules_only vs the method "
        "on the same slice; decisions after policy_guard.",
        "",
        "| Method | Customers | Model calls | Cost | Categorise time | Decisions changed vs rules "
        "| Offer amounts changed | Planted right (rules) | Planted right (method) |",
        "|---|---|---|---|---|---|---|---|---|",
        *rows,
        "",
        "Changed decisions and budget notes:",
        "",
        *(details or ["- none"]),
        "",
        "Slice groups (customer numbers): "
        + "; ".join(f"{g} {min(r)}-{max(r)}" for g, r in GROUPS.items())
        + f". model_only slice: {SMALL}.",
    ]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
