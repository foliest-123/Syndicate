"""What a credit officer needs to check for each referred customer.

Each referral is turned into specific items: the large credit and its amount, the gift
credit, or the months whose income moved too far. Everything comes from the stored
decision's evidence and the run's transactions file; nothing is inferred by a model.
"""

from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

GIFT = re.compile(r"\bGIFT\b", re.IGNORECASE)
SALARY = re.compile(r"\bSALARY\b", re.IGNORECASE)


def _inr(value: float) -> str:
    """Indian digit grouping: 1234567 -> 12,34,567."""
    whole = str(int(round(value)))
    head, tail = whole[:-3], whole[-3:]
    groups = [head[max(0, i - 2) : i] for i in range(len(head), 0, -2)][::-1]
    return "INR " + ",".join([g for g in groups if g] + [tail])


def _transactions(data_dir: Path, wanted: set[str]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    path = data_dir / "transactions.csv"
    if not wanted or not path.is_file():
        return found
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("txn_id") in wanted:
                found[row["txn_id"]] = {
                    "id": row["txn_id"],
                    "date": row.get("date", ""),
                    "amount": float(row.get("amount") or 0),
                    "direction": row.get("direction", ""),
                    "description": row.get("description", ""),
                }
    return found


def _line(tx: dict[str, Any]) -> str:
    return f'{_inr(tx["amount"])} on {tx["date"]}: "{tx["description"]}" ({tx["id"]})'


def _checks(
    record: dict[str, Any], txs: dict[str, dict[str, Any]], params: dict[str, Any]
) -> list[str]:
    clauses = set(record.get("deciding_clauses", []))
    credits = sorted(
        (
            txs[e["id"]]
            for e in record.get("evidence", [])
            if e.get("source") == "transactions.csv"
            and e.get("id") in txs
            and txs[e["id"]]["direction"] == "credit"
        ),
        key=lambda t: t["date"],
    )
    employment = next(
        (
            e["quote"].split("=", 1)[1]
            for e in record.get("evidence", [])
            if e.get("source") == "customers.csv"
            and e.get("quote", "").startswith("employment_type=")
        ),
        "",
    )
    gifts = [t for t in credits if GIFT.search(t["description"])]
    # Income credits: salary for salaried customers; every other non-gift credit cited for the self-employed
    income = [
        t
        for t in credits
        if not GIFT.search(t["description"])
        and (SALARY.search(t["description"]) or employment == "self_employed")
    ]
    months: dict[str, float] = defaultdict(float)
    for tx in income:
        months[tx["date"][:7]] += tx["amount"]
    latest = sorted(months)[-6:]
    nmi = sum(months[m] for m in latest) / 6 if latest else None
    checks: list[str] = []

    if "§3.3" in clauses:
        swing = float(params.get("income_swing_pct", 30))
        if nmi:
            off = [
                f"{m}: {_inr(months[m])} ({(months[m] - nmi) / nmi:+.0%})"
                for m in latest
                if abs(months[m] - nmi) > swing / 100 * nmi
            ]
            checks.append(
                f"Self-employed income moves more than {swing:g}% from the {_inr(nmi)} monthly average"
                + (f" in {', '.join(off)}." if off else ".")
            )
        else:
            checks.append(
                f"Self-employed income moves more than {swing:g}% month to month."
            )
        checks.append(
            "Ask for business statements or ITRs that explain the swing and confirm the income is ongoing."
        )

    if "§3.4" in clauses:
        cap = float(params.get("large_credit_inr", 500000))
        threshold = (
            min(float(params.get("large_credit_multiple", 3)) * nmi, cap)
            if nmi
            else None
        )
        large = [
            t
            for t in credits
            if t not in income
            and t not in gifts
            and (threshold is None or t["amount"] > threshold)
        ]
        if threshold is None and large:
            large = [max(large, key=lambda t: t["amount"])]
        limit = f" (above the {_inr(threshold)} limit)" if threshold else ""
        if large:
            checks += [
                f"Large credit with no stated source{limit}: {_line(t)}."
                for t in large[:3]
            ]
        else:
            checks.append(
                "A large credit has no stated source; see the customer's credits in the summary."
            )
        checks.append(
            "Confirm where the money came from: a sale agreement, employer letter or the payer's details."
        )

    if "§3.5" in clauses:
        if gifts:
            checks += [f"Gift credit: {_line(t)}." for t in gifts[:3]]
        else:
            checks.append("A credit is described as a gift.")
        checks.append(
            "Get a gift declaration from the donor and check the money does not have to be repaid."
        )

    return checks or [
        "Referred under "
        + ", ".join(sorted(clauses))
        + "; review the customer's summary."
    ]


def referral_checks(
    records: list[dict[str, Any]], data_dir: Path
) -> list[dict[str, Any]]:
    referred = [row for row in records if row.get("decision") == "refer"]
    wanted = {
        e["id"]
        for row in referred
        for e in row.get("evidence", [])
        if e.get("source") == "transactions.csv"
    }
    txs = _transactions(data_dir, wanted)
    try:
        params = json.loads((data_dir / "meta.json").read_text(encoding="utf-8")).get(
            "params", {}
        )
    except (OSError, ValueError):
        params = {}
    return [
        {
            "customer_id": row["customer_id"],
            "deciding_clauses": row.get("deciding_clauses", []),
            "checks": _checks(row, txs, params),
        }
        for row in referred
    ]
