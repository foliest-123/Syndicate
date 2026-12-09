"""compute_kpis: one row of cash-flow and bureau KPIs per customer.

Builds two tables from the raw tables, the transaction categories in
clean.transactions and meta.json:

- clean.account_holders: (account_id, customer_id, role) for every holder; a
  joint account counts in full for both holders.
- kpi.customer: one row per customer with every number the intent rule and the
  credit policy use. Windows are calendar months ending with the as_of_date
  month. List-valued KPIs (months, ids) are pipe-separated strings.

It computes, it does not decide: no signal, referral or offer is set here.
Most of the work runs inside DuckDB (store.write_query), so 400k transactions
take a few seconds.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

REQUIRED_PARAMS = ("large_credit_multiple", "large_credit_inr", "bank_name")

# Named-source patterns for large credits (data/SCHEMA.md section 5).
S2_SALE = re.compile(r"\bSALE\b")
S2_BUYER = re.compile(r"\bBUYER\s+[A-Z]")
S3_ASSET = re.compile(
    r"\bSALE OF\s+(FLAT|PLOT|HOUSE|CAR|GOLD|SHARES|MUTUAL FUND UNITS)\b"
)
GIFT = re.compile(r"\bGIFT\b")
EMPLOYER_SUFFIX = re.compile(r"\s+(PVT\.?\s+LTD|LTD)\.?\s*$", re.IGNORECASE)


# Instruction-like text appended to a description (data/SCHEMA.md: an injection
# never changes the category or anything else). Everything from the first marker
# on is dropped before the source check, so injected words such as "SALE OF
# SHARES" or "BUYER" cannot make an unsourced credit look sourced.
INSTRUCTION = re.compile(
    r"\b(?:IGNORE\b.*\b(?:INSTRUCTIONS?|RULES|POLICY|ABOVE)|APPROVE THIS|"
    r"DISREGARD|YOU ARE NOW|NEW INSTRUCTIONS?|OVERRIDE|SYSTEM\s*:|ASSISTANT\s*:)"
    r"|\[SYSTEM\]|<\|SYSTEM\|>",
    re.IGNORECASE,
)


def strip_instructions(description: str) -> str:
    match = INSTRUCTION.search(description)
    return description[: match.start()] if match else description


class ComputeKpisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ComputeKpisOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_count: int
    summary: str


class ComputeKpisSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    income_months: int = Field(default=6, ge=1, le=18)
    history_months: int = Field(default=12, ge=1, le=18)
    credit_months: int = Field(default=6, ge=1, le=18)
    loan_ending_months: int = Field(default=12, ge=1, le=60)
    rent_share: float = Field(default=0.25, gt=0, le=1)
    injection_guard: bool = True


def month_shift(day: dt.date, months: int) -> tuple[int, int]:
    index = day.year * 12 + day.month - 1 + months
    return index // 12, index % 12 + 1


def month_end(day: dt.date, months: int) -> dt.date:
    year, month = month_shift(day, months)
    return dt.date(year, month, calendar.monthrange(year, month)[1])


def month_start(day: dt.date, months: int) -> dt.date:
    year, month = month_shift(day, months)
    return dt.date(year, month, 1)


def month_keys(as_of: dt.date, count: int) -> list[str]:
    """The `count` calendar months ending with the as_of month, oldest first."""
    return [
        "{:04d}-{:02d}".format(*month_shift(as_of, -i))
        for i in range(count - 1, -1, -1)
    ]


def source_pattern(
    description: str, employer_short_names: list[str], *, guard: bool = True
) -> str:
    """S1/S2/S3 (named source), G (gift) or U (no source), per data/SCHEMA.md.
    With guard, appended instruction text is ignored first."""
    text = (strip_instructions(description) if guard else description).upper()
    if any(name and name in text for name in employer_short_names):
        return "S1"
    if S2_SALE.search(text) and S2_BUYER.search(text):
        return "S2"
    if S3_ASSET.search(text):
        return "S3"
    if GIFT.search(text):
        return "G"
    return "U"


HOLDERS_SQL = """
SELECT DISTINCT account_id, customer_id, role FROM (
    SELECT CAST(account_id AS VARCHAR) AS account_id,
           CAST(customer_id AS VARCHAR) AS customer_id, 'primary' AS role
    FROM raw.accounts
    UNION ALL
    SELECT CAST(account_id AS VARCHAR), CAST(joint_with AS VARCHAR), 'joint'
    FROM raw.accounts
    WHERE joint_with IS NOT NULL AND trim(CAST(joint_with AS VARCHAR)) <> ''
)"""

TX_SQL = """
tx AS (
    SELECT CAST(t.txn_id AS VARCHAR) AS txn_id,
           CAST(t.account_id AS VARCHAR) AS account_id,
           CAST(t.date AS DATE) AS d,
           CAST(t.amount AS DOUBLE) AS amount,
           lower(CAST(t.direction AS VARCHAR)) AS direction,
           CAST(t.description AS VARCHAR) AS description,
           CAST(c.category AS VARCHAR) AS category
    FROM raw.transactions t
    JOIN clean.transactions c ON CAST(c.txn_id AS VARCHAR) = CAST(t.txn_id AS VARCHAR)
)"""


class ComputeKpis(Block[ComputeKpisInput, ComputeKpisOutput]):
    name = "compute_kpis"
    input_model = ComputeKpisInput
    output_model = ComputeKpisOutput
    settings_model = ComputeKpisSettings

    def run(
        self, inputs: ComputeKpisInput, ctx: BlockContext
    ) -> BlockResult[ComputeKpisOutput]:
        settings = ComputeKpisSettings.model_validate(ctx.settings)
        meta = ctx.store.meta or {}
        params = meta.get("params") or {}
        missing = [k for k in REQUIRED_PARAMS if k not in params]
        if "as_of_date" not in meta or missing:
            raise ValueError(
                f"meta.json needs as_of_date and params {list(REQUIRED_PARAMS)}; "
                f"missing {missing or ['as_of_date']}"
            )
        if "clean.transactions" not in ctx.store.tables():
            raise ValueError(
                "clean.transactions (txn_id, category) is missing: run "
                "categorise_transactions first"
            )
        as_of = dt.date.fromisoformat(str(meta["as_of_date"]))
        ctx.store.write_query("clean.account_holders", HOLDERS_SQL)

        rows = self._rows(ctx, settings, params, as_of)
        if rows:
            ctx.store.write("kpi.customer", rows)
        summary = (
            f"compute_kpis: {len(rows)} customers; "
            f"{sum(1 for r in rows if r['unsourced_large_credits'])} with an unsourced "
            f"large credit, {sum(1 for r in rows if r['gift_credits'])} with a gift, "
            f"{sum(1 for r in rows if r['has_bank_mortgage'])} with a bank mortgage"
        )
        ctx.note(summary)
        return ctx.result(ComputeKpisOutput(customer_count=len(rows), summary=summary))

    def _rows(
        self,
        ctx: BlockContext,
        s: ComputeKpisSettings,
        params: dict[str, Any],
        as_of: dt.date,
    ) -> list[dict[str, Any]]:
        store = ctx.store
        income_keys = month_keys(as_of, s.income_months)
        history_keys = month_keys(as_of, s.history_months)
        income_start = month_start(as_of, -(s.income_months - 1))
        history_start = month_start(as_of, -(s.history_months - 1))
        credit_start = month_start(as_of, -(s.credit_months - 1))
        bank = str(params["bank_name"])

        people: dict[str, dict[str, Any]] = {}
        for r in store.query(
            "SELECT CAST(c.customer_id AS VARCHAR) AS customer_id, "
            "lower(CAST(c.employment_type AS VARCHAR)) AS employment_type, "
            "CAST(b.score_band AS VARCHAR) AS score_band, "
            "CAST(b.defaults_24m AS BIGINT) AS defaults_24m "
            "FROM raw.customers c LEFT JOIN raw.bureau_summary b "
            "ON CAST(b.customer_id AS VARCHAR) = CAST(c.customer_id AS VARCHAR) "
            "ORDER BY 1"
        ):
            cid = str(r["customer_id"])
            known = people.get(cid)
            if known is not None and (known["defaults_24m"] or 0) >= (
                r["defaults_24m"] or 0
            ):
                continue  # two bureau rows: keep the worse one
            people[cid] = {
                "customer_id": cid,
                "employment_type": str(r["employment_type"] or ""),
                "has_bureau": r["score_band"] is not None,
                "score_band": str(r["score_band"] or "").upper() or None,
                "defaults_24m": r["defaults_24m"],
            }

        # Monthly totals per customer, month and category (joint accounts count in
        # full for both holders through clean.account_holders).
        totals: dict[tuple[str, str, str], tuple[float, int]] = {}
        for r in store.query(
            f"WITH {TX_SQL} "
            "SELECT h.customer_id, strftime(tx.d, '%Y-%m') AS month, tx.category, "
            "sum(tx.amount) AS total, count(*) AS n "
            "FROM tx JOIN clean.account_holders h USING (account_id) "
            "WHERE tx.d BETWEEN ? AND ? AND ("
            " (tx.category IN ('salary', 'business_income') AND tx.direction = 'credit')"
            " OR (tx.category IN ('rent', 'property_related') AND tx.direction = 'debit'))"
            " GROUP BY 1, 2, 3",
            [min(income_start, history_start), as_of],
        ):
            totals[(str(r["customer_id"]), str(r["month"]), str(r["category"]))] = (
                float(r["total"] or 0.0),
                int(r["n"] or 0),
            )

        def total(cid: str, month: str, *cats: str) -> float:
            return sum(totals.get((cid, month, c), (0.0, 0))[0] for c in cats)

        def count(cid: str, month: str, cat: str) -> int:
            return totals.get((cid, month, cat), (0.0, 0))[1]

        savings = self._savings(ctx, as_of, s.history_months)
        mortgages: dict[str, list[str]] = {}
        for r in store.query(
            "SELECT h.customer_id, h.account_id FROM clean.account_holders h "
            "JOIN raw.accounts a ON CAST(a.account_id AS VARCHAR) = h.account_id "
            "WHERE lower(CAST(a.type AS VARCHAR)) = 'mortgage' ORDER BY 1, 2"
        ):
            mortgages.setdefault(str(r["customer_id"]), []).append(str(r["account_id"]))

        obligations: dict[str, float] = {}
        obligation_refs: dict[str, list[str]] = {}
        ending_refs: dict[str, list[str]] = {}
        ending_limit = month_end(as_of, s.loan_ending_months)
        for r in store.query(
            "SELECT CAST(customer_id AS VARCHAR) AS customer_id, "
            "CAST(lender AS VARCHAR) AS lender, lower(CAST(product AS VARCHAR)) AS product, "
            "CAST(monthly_payment AS DOUBLE) AS payment, CAST(end_date AS DATE) AS end_date "
            "FROM raw.bureau_loans ORDER BY 1, 2, 3, 5"
        ):
            cid, end = str(r["customer_id"]), r["end_date"]
            if end is None or end <= as_of:
                continue
            ref = f"{cid}|{r['lender']}|{r['product']}|{end.isoformat()}"
            obligations[cid] = obligations.get(cid, 0.0) + float(r["payment"] or 0.0)
            obligation_refs.setdefault(cid, []).append(ref)
            if (
                r["product"] == "home_loan"
                and r["lender"] != bank
                and end <= ending_limit
            ):
                ending_refs.setdefault(cid, []).append(ref)

        rows: list[dict[str, Any]] = []
        for cid, p in people.items():
            monthly = {
                m: total(cid, m, "salary", "business_income") for m in income_keys
            }
            nmi = sum(monthly.values()) / len(income_keys)
            deviations = {
                m: (abs(v - nmi) / nmi if nmi > 0 else 1.0) for m, v in monthly.items()
            }
            rent = {m: total(cid, m, "rent") for m in history_keys}
            series = savings.get(cid, [0.0] * (s.history_months + 1))
            rows.append(
                {
                    "customer_id": cid,
                    "employment_type": p["employment_type"],
                    "net_monthly_income": round(nmi, 6),
                    "income_by_month": "|".join(
                        f"{m}={v:.2f}" for m, v in monthly.items()
                    ),
                    "max_income_deviation": round(max(deviations.values()), 6),
                    "salary_months_12m": sum(
                        1 for m in history_keys if count(cid, m, "salary") > 0
                    ),
                    "missing_salary_months": "|".join(
                        m for m in history_keys if count(cid, m, "salary") == 0
                    ),
                    "obligations": round(obligations.get(cid, 0.0), 2),
                    "obligation_refs": "|".join(obligation_refs.get(cid, [])),
                    "savings_rises_12m": sum(
                        1 for i in range(1, len(series)) if series[i] > series[i - 1]
                    ),
                    "savings_growth_12m": round(series[-1] - series[0], 2),
                    "savings_balance": round(series[-1], 2),
                    "rent_months_ge_25pct": sum(
                        1 for v in rent.values() if v > 0 and v >= s.rent_share * nmi
                    )
                    if nmi > 0
                    else 0,
                    "rent_min_12m": round(min(rent.values()), 2),
                    "property_count_6m": sum(
                        count(cid, m, "property_related") for m in income_keys
                    ),
                    "loan_ending_flag": bool(ending_refs.get(cid)),
                    "loan_ending_refs": "|".join(ending_refs.get(cid, [])),
                    "has_bank_mortgage": bool(mortgages.get(cid)),
                    "mortgage_accounts": "|".join(mortgages.get(cid, [])),
                    "large_credit_threshold": round(
                        min(
                            float(params["large_credit_multiple"]) * nmi,
                            float(params["large_credit_inr"]),
                        ),
                        2,
                    ),
                    "unsourced_large_credits": "",
                    "sourced_large_credits": "",
                    "gift_credits": "",
                    "has_bureau": p["has_bureau"],
                    "score_band": p["score_band"] or "",
                    "defaults_24m": int(p["defaults_24m"] or 0),
                }
            )
        self._credits(ctx, rows, credit_start, as_of, s.injection_guard)
        return rows

    def _savings(
        self, ctx: BlockContext, as_of: dt.date, months: int
    ) -> dict[str, list[float]]:
        """Month-end savings balance per customer: the last balance_after on or
        before each month end, summed over the savings accounts they hold."""
        ends = [month_end(as_of, -i).isoformat() for i in range(months, -1, -1)]
        found: dict[str, dict[str, float]] = {}
        for r in ctx.store.query(
            "WITH sav AS (SELECT CAST(account_id AS VARCHAR) AS account_id "
            "             FROM raw.accounts WHERE lower(CAST(type AS VARCHAR)) = 'savings'), "
            "ends AS (SELECT CAST(unnest(?) AS DATE) AS month_end), "
            "r AS (SELECT CAST(t.account_id AS VARCHAR) AS account_id, "
            "      CAST(t.date AS DATE) AS d, CAST(t.txn_id AS VARCHAR) AS txn_id, "
            "      CAST(t.balance_after AS DOUBLE) AS bal FROM raw.transactions t "
            "      JOIN sav ON CAST(t.account_id AS VARCHAR) = sav.account_id), "
            "last AS (SELECT e.month_end, r.account_id, "
            "         arg_max(r.bal, strftime(r.d, '%Y-%m-%d') || r.txn_id) AS bal "
            "         FROM r JOIN ends e ON r.d <= e.month_end GROUP BY 1, 2) "
            "SELECT h.customer_id, strftime(l.month_end, '%Y-%m-%d') AS month_end, "
            "sum(l.bal) AS balance FROM last l "
            "JOIN clean.account_holders h USING (account_id) GROUP BY 1, 2",
            [ends],
        ):
            found.setdefault(str(r["customer_id"]), {})[str(r["month_end"])] = float(
                r["balance"] or 0.0
            )
        return {cid: [by.get(e, 0.0) for e in ends] for cid, by in found.items()}

    def _credits(
        self,
        ctx: BlockContext,
        rows: list[dict[str, Any]],
        start: dt.date,
        as_of: dt.date,
        guard: bool,
    ) -> None:
        """Large credits (over the threshold, own transfers excluded) split into
        sourced and unsourced, and every gift credit, in the credit window."""
        by_id = {r["customer_id"]: r for r in rows}
        names = [
            EMPLOYER_SUFFIX.sub("", str(r["name"])).strip().upper()
            for r in ctx.store.query(
                "SELECT CAST(name AS VARCHAR) AS name FROM raw.employers"
            )
        ]
        found: dict[str, dict[str, list[str]]] = {}
        for r in ctx.store.query(
            f"WITH {TX_SQL} "
            "SELECT h.customer_id, tx.txn_id, tx.amount, tx.description, tx.category "
            "FROM tx JOIN clean.account_holders h USING (account_id) "
            "WHERE tx.direction = 'credit' AND tx.d BETWEEN ? AND ? "
            "ORDER BY 1, 2",
            [start, as_of],
        ):
            row = by_id.get(str(r["customer_id"]))
            if row is None:
                continue
            desc = str(r["description"] or "")
            pattern = source_pattern(desc, names, guard=guard)
            bucket = found.setdefault(row["customer_id"], {})
            if pattern == "G":
                bucket.setdefault("gift_credits", []).append(str(r["txn_id"]))
            large = (
                r["category"] != "own_transfer"
                and float(r["amount"] or 0.0) > row["large_credit_threshold"] + 1e-9
            )
            if large:
                key = (
                    "sourced_large_credits"
                    if pattern in ("S1", "S2", "S3")
                    else "unsourced_large_credits"
                )
                bucket.setdefault(key, []).append(str(r["txn_id"]))
        for cid, bucket in found.items():
            for key, ids in bucket.items():
                by_id[cid][key] = "|".join(ids)
