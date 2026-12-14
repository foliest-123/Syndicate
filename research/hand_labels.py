"""The hand-labelled set (statement 2; data/SCHEMA.md section 10).

Two steps, with a person in between:

1. Make the blind sheet (no generator category on it):

       uv run python -m research.hand_labels sheet --data-dir data/out

   writes research/hand_label_sheet.csv with txn_id, account_id, direction,
   amount, description, the account holders and the employer names a labeller
   may see, and an empty human_category column. The 100 rows are the generator's
   pick (data_dir/research/hand_labels.csv): at least 5 per category and 2
   injection descriptions.

2. A person fills human_category (one of the 16 categories) and, where unsure, a
   note, without looking at the answer key. Then:

       uv run python -m research.hand_labels score --data-dir data/out

   writes research/hand_labels.csv (txn_id, human_category, generator_category,
   agree, cause) and research/hand_label_report.md with the disagreement rate
   and every disagreement, to be settled: if the generator is wrong, fix the
   generator, not the key.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter
from pathlib import Path

from usecase.run import ROOT

SHEET = ROOT / "research" / "hand_label_sheet.csv"
LABELS = ROOT / "research" / "hand_labels.csv"
REPORT = ROOT / "research" / "hand_label_report.md"
CATEGORIES = {
    "salary", "business_income", "other_income", "rent", "home_loan_payment",
    "loan_payment", "card_payment", "own_transfer", "groceries", "utilities",
    "dining_shopping", "travel", "gambling", "property_related", "cash", "other",
}  # fmt: skip


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def sheet(data_dir: Path) -> None:
    picked = [r["txn_id"] for r in _rows(data_dir / "research" / "hand_labels.csv")]
    # The generator lists them category by category; shuffle so the order gives
    # the labeller no hint.
    random.Random(2026).shuffle(picked)
    txns = {
        r["txn_id"]: r
        for r in _rows(data_dir / "transactions.csv")
        if r["txn_id"] in set(picked)
    }
    accounts = {r["account_id"]: r for r in _rows(data_dir / "accounts.csv")}
    employers = "; ".join(r["name"] for r in _rows(data_dir / "employers.csv"))
    fields = ["txn_id", "account_id", "holders", "direction", "amount", "description",
              "human_category", "note"]  # fmt: skip
    with SHEET.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for txn_id in picked:
            t = txns[txn_id]
            a = accounts[t["account_id"]]
            holders = a["customer_id"] + (
                f" + {a['joint_with']}" if a["joint_with"] else ""
            )
            writer.writerow({"txn_id": txn_id, "account_id": t["account_id"],
                             "holders": f"{holders} ({a['type']})", "direction": t["direction"],
                             "amount": t["amount"], "description": t["description"],
                             "human_category": "", "note": ""})  # fmt: skip
    print(
        f"wrote {SHEET} ({len(picked)} rows). Employers a labeller may consult: {len(employers)} chars"
    )


def score(data_dir: Path, labeller: str) -> None:
    rows = _rows(SHEET)
    blank = [r["txn_id"] for r in rows if not r["human_category"].strip()]
    bad = [
        r["txn_id"]
        for r in rows
        if r["human_category"].strip() and r["human_category"].strip() not in CATEGORIES
    ]
    if blank or bad:
        raise SystemExit(
            f"fill every human_category first: {len(blank)} blank, invalid {bad[:5]}"
        )
    key = json.loads(
        (data_dir / "_key" / "answer_key.json").read_text(encoding="utf-8")
    )
    gen = {r["txn_id"]: r["category"] for r in key["records"]["transactions"]}
    out = []
    for r in rows:
        human, generator = r["human_category"].strip(), gen[r["txn_id"]]
        out.append({"txn_id": r["txn_id"], "human_category": human,
                    "generator_category": generator, "agree": str(human == generator).lower(),
                    "cause": r["note"].strip() or ("" if human == generator else "to settle")})  # fmt: skip
    with LABELS.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(out[0]))
        writer.writeheader()
        writer.writerows(out)
    disagree = [o for o in out if o["agree"] == "false"]
    pairs = Counter((o["generator_category"], o["human_category"]) for o in disagree)
    by_category: dict[str, list[int]] = {}
    for o in out:
        tally = by_category.setdefault(o["generator_category"], [0, 0])
        tally[0] += o["agree"] == "true"
        tally[1] += 1
    unsure = [(o, r) for o, r in zip(out, rows, strict=True) if r["note"].strip()]
    lines = ["# Hand-labelled set", "",
             f"- Labelled by: {labeller}",
             "- Method: the labeller saw only `research/hand_label_sheet.csv` (txn, account "
             "holders, direction, amount, description) and `employers.csv`, never the key; "
             "rows shuffled so their order gives no hint.",
             f"- {len(out)} transactions; disagreement "
             f"{len(disagree)}/{len(out)} = {len(disagree) / len(out):.1%}", "",
             "## Agreement by category", "",
             "| Category | Agree | Labelled |", "|---|---|---|",
             *[f"| {c} | {a} | {n} |" for c, (a, n) in sorted(by_category.items())], "",
             "## Disagreements (who is wrong, and what was fixed)", "",
             *(["| Generator | Human | Count |", "|---|---|---|",
                *[f"| {g} | {h} | {n} |" for (g, h), n in pairs.most_common()], "",
                *[f"- {o['txn_id']}: generator {o['generator_category']}, human "
                  f"{o['human_category']}: {o['cause']}" for o in disagree]]
               if disagree else ["None."]), "",
             "## Rows the labeller was unsure about", "",
             *([f"- {o['txn_id']} `{r['description']}` -> {o['human_category']}: {r['note'].strip()}"
                for o, r in unsure] or ["None."])]  # fmt: skip
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:3]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["sheet", "score"])
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "out")
    parser.add_argument("--labeller", default="(name who labelled and who reviewed)")
    args = parser.parse_args()
    if args.step == "sheet":
        sheet(args.data_dir.resolve())
    else:
        score(args.data_dir.resolve(), args.labeller)


if __name__ == "__main__":
    main()
