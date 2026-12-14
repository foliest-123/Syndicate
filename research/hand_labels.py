"""Blind hand-labelled set: 100 of the 500 key-labelled transactions.

Two steps, run separately so the labeller never sees the generator's category:

    uv run python -m research.hand_labels sample  --data-dir data/out
        writes research/hand_labels/to_label.csv (no category column from the key)
    # the labeller copies it to hand_labels.csv and fills hand_category
    uv run python -m research.hand_labels compare --data-dir data/out
        joins hand labels with the key and writes research/hand_labels/report.md
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter
from pathlib import Path

OUT_DIR = Path(__file__).parent / "hand_labels"
TO_LABEL = OUT_DIR / "to_label.csv"
HAND = OUT_DIR / "hand_labels.csv"
REPORT = OUT_DIR / "report.md"
SAMPLE_SIZE = 100
SAMPLE_SEED = 2025

CATEGORIES = {
    "salary",
    "business_income",
    "other_income",
    "rent",
    "home_loan_payment",
    "loan_payment",
    "card_payment",
    "own_transfer",
    "groceries",
    "utilities",
    "dining_shopping",
    "travel",
    "gambling",
    "property_related",
    "cash",
    "other",
}


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _key_labels(data_dir: Path) -> dict[str, str]:
    key = json.loads(
        (data_dir / "_key" / "answer_key.json").read_text(encoding="utf-8")
    )
    return {r["txn_id"]: r["category"] for r in key["records"]["transactions"]}


def sample(data_dir: Path) -> None:
    ids = sorted(_key_labels(data_dir))  # ids only; categories are not used here
    chosen = set(random.Random(SAMPLE_SEED).sample(ids, SAMPLE_SIZE))
    accounts = {a["account_id"]: a for a in _read(data_dir / "accounts.csv")}
    customers = {c["customer_id"]: c for c in _read(data_dir / "customers.csv")}
    employers = {e["employer_id"]: e["name"] for e in _read(data_dir / "employers.csv")}
    rows = []
    for t in _read(data_dir / "transactions.csv"):
        if t["txn_id"] not in chosen:
            continue
        acc = accounts[t["account_id"]]
        cust = customers[acc["customer_id"]]
        rows.append(
            {
                "txn_id": t["txn_id"],
                "account_id": t["account_id"],
                "account_type": acc["type"],
                "employment_type": cust["employment_type"],
                "employer_name": employers.get(cust["employer_id"], ""),
                "direction": t["direction"],
                "amount": t["amount"],
                "description": t["description"],
                "hand_category": "",
            }
        )
    OUT_DIR.mkdir(exist_ok=True)
    with TO_LABEL.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows to {TO_LABEL}")


def compare(data_dir: Path) -> None:
    key = _key_labels(data_dir)
    hand = _read(HAND)
    bad = [r["txn_id"] for r in hand if r["hand_category"] not in CATEGORIES]
    if bad:
        raise SystemExit(f"invalid or empty hand_category for: {bad}")
    rows = []
    for r in hand:
        rows.append({**r, "generator_category": key[r["txn_id"]]})
    with HAND.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    diff = [r for r in rows if r["hand_category"] != r["generator_category"]]
    pairs = Counter((r["generator_category"], r["hand_category"]) for r in diff)
    lines = [
        "# Hand-labelled set: blind labels vs generator labels",
        "",
        f"- Data: `{data_dir}`; {len(rows)} of the 500 key-labelled transactions,"
        f" sampled with seed {SAMPLE_SEED}.",
        "- Labeller saw description, direction, amount, account type, employment type"
        " and current employer name; not the generator's category.",
        f"- **Disagreement: {len(diff)}/{len(rows)} = {100 * len(diff) / len(rows):.1f}%**",
        "",
        "| Generator | Hand | Count |",
        "|---|---|---:|",
        *[f"| {g} | {h} | {n} |" for (g, h), n in pairs.most_common()],
        "",
        "## Disagreements",
        "",
        "| txn_id | Description | Generator | Hand |",
        "|---|---|---|---|",
        *[
            f"| {r['txn_id']} | `{r['description']}` | {r['generator_category']}"
            f" | {r['hand_category']} |"
            for r in diff
        ],
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"disagreement {len(diff)}/{len(rows)}; report at {REPORT}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("step", choices=["sample", "compare"])
    p.add_argument("--data-dir", type=Path, default=Path("data/out"))
    a = p.parse_args()
    (sample if a.step == "sample" else compare)(a.data_dir)


if __name__ == "__main__":
    main()
