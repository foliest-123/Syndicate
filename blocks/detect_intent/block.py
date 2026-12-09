"""detect_intent: apply the four binding intent signals and bank-mortgage exclusion."""

from __future__ import annotations

import calendar
import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult

SignalName = Literal["savings", "rent", "loan_ending", "property"]

MIN_SAVINGS_RISES = 9
MIN_SAVINGS_GROWTH_NMI = 6.0
MIN_RENT_SHARE_NMI = 0.25
RENT_WINDOW_MONTHS = 12
LOAN_ENDING_MONTHS = 12
MIN_PROPERTY_DEBITS_6M = 2
PROPERTY_WINDOW_MONTHS = 6


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    id: str
    quote: str


class IntentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: str
    has_intent: bool
    signals_fired: list[SignalName]
    evidence: list[Evidence]


class DetectIntentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DetectIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    records: list[IntentRecord]


class DetectIntentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _as_date(value: object, *, field: str) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if value is None or not str(value).strip():
        raise ValueError(f"missing required date for {field}")
    text = str(value).strip()[:10]
    try:
        return dt.date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"invalid ISO date {value!r} for {field}") from exc


def _is_month_end(d: dt.date) -> bool:
    return d.day == calendar.monthrange(d.year, d.month)[1]


def _add_months_end(d: dt.date, months_delta: int) -> dt.date:
    total = (d.year * 12 + (d.month - 1)) + months_delta
    year, month_zero = divmod(total, 12)
    month = month_zero + 1
    last_day = calendar.monthrange(year, month)[1]
    return dt.date(year, month, last_day)


def _to_float(value: object, *, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, bool):
        return float(int(value))
    if isinstance(value, int | float | Decimal):
        return float(value)
    text = str(value).strip()
    return float(text) if text else default


def _to_int(value: object, *, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float | Decimal):
        return int(value)
    text = str(value).strip()
    return int(float(text)) if text else default


def _to_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return False


def _pick(row: dict[str, object], *keys: str) -> object:
    for key in keys:
        if key in row and row[key] is not None:
            return row[key]
    return None


def _clean_str(value: object) -> str:
    return str(value).strip() if value is not None else ""


def _add_evidence(
    items: list[Evidence],
    seen: set[tuple[str, str, str]],
    source: str,
    item_id: str,
    quote: str,
) -> None:
    key = (source, item_id, quote)
    if key not in seen:
        seen.add(key)
        items.append(Evidence(source=source, id=item_id, quote=quote))


class DetectIntent(Block[DetectIntentInput, DetectIntentOutput]):
    name = "detect_intent"
    input_model = DetectIntentInput
    output_model = DetectIntentOutput
    settings_model = DetectIntentSettings

    def run(
        self, inputs: DetectIntentInput, ctx: BlockContext
    ) -> BlockResult[DetectIntentOutput]:
        del inputs
        DetectIntentSettings.model_validate(ctx.settings)

        meta = ctx.store.meta
        if "as_of_date" not in meta:
            raise ValueError("store metadata is missing required 'as_of_date'")
        as_of_date = _as_date(meta.get("as_of_date"), field="meta.as_of_date")
        if not _is_month_end(as_of_date):
            raise ValueError(
                f"meta.as_of_date {as_of_date.isoformat()!r} must be a month-end date"
            )
        params = meta.get("params")
        bank_name = ""
        if isinstance(params, dict):
            bank_name = _clean_str(params.get("bank_name"))

        available = set(ctx.store.tables())
        for table in ("raw.accounts", "raw.bureau_loans"):
            if table not in available:
                raise ValueError(f"missing required table: {table}")

        has_kpi_table = "kpi.customer" in available
        has_clean_txns = "clean.transactions" in available
        if not has_kpi_table and not (has_clean_txns and "raw.customers" in available):
            raise ValueError(
                "missing required tables: need kpi.customer (or clean.transactions and raw.customers)"
            )

        account_rows = ctx.store.query(
            "SELECT account_id, customer_id, type, opened_on, joint_with FROM raw.accounts"
        )
        loan_rows = ctx.store.query(
            "SELECT customer_id, lender, product, monthly_payment, end_date "
            "FROM raw.bureau_loans"
        )
        if loan_rows and not bank_name:
            raise ValueError(
                "store metadata params.bank_name is required for bureau_loans"
            )

        kpi_by_customer: dict[str, dict[str, object]] = {}
        if has_kpi_table:
            for row in ctx.store.query("SELECT * FROM kpi.customer"):
                cid = _clean_str(row.get("customer_id"))
                if cid:
                    kpi_by_customer[cid] = row
        else:
            ctx.note(
                "kpi.customer not found; computing intent metrics from clean.transactions and raw tables"
            )

        # Gather customer IDs from kpi.customer and/or raw.customers.
        customer_ids: set[str] = set(kpi_by_customer)
        if "raw.customers" in available:
            for row in ctx.store.query("SELECT customer_id FROM raw.customers"):
                cid = _clean_str(row.get("customer_id"))
                if cid:
                    customer_ids.add(cid)

        # Map held accounts (primary and joint) per customer.
        held_accounts_by_customer: dict[str, list[dict[str, object]]] = defaultdict(
            list
        )
        for acct in account_rows:
            primary_cid = _clean_str(acct.get("customer_id"))
            joint_cid = _clean_str(acct.get("joint_with"))
            if primary_cid:
                held_accounts_by_customer[primary_cid].append(acct)
            if joint_cid and joint_cid != primary_cid:
                held_accounts_by_customer[joint_cid].append(acct)

        # Index bureau loans per customer.
        loans_by_customer: dict[str, list[dict[str, object]]] = defaultdict(list)
        for loan in loan_rows:
            cid = _clean_str(loan.get("customer_id"))
            if cid:
                loans_by_customer[cid].append(loan)

        # Index clean.transactions by account_id if available (for evidence + fallback KPIs).
        txns_by_account: dict[str, list[dict[str, object]]] = defaultdict(list)
        if has_clean_txns:
            for txn in ctx.store.query(
                "SELECT txn_id, account_id, date, amount, direction, balance_after, "
                "description, category FROM clean.transactions"
            ):
                aid = _clean_str(txn.get("account_id"))
                if aid:
                    txns_by_account[aid].append(txn)

        # Precompute calendar windows ending at as_of_date's month.
        months_13 = [
            _add_months_end(as_of_date, offset) for offset in range(-12, 1)
        ]  # 13 month-ends: t-12 .. t
        months_12_keys = [m.strftime("%Y-%m") for m in months_13[1:]]  # last 12 months
        months_6_keys = set(months_12_keys[-6:])
        property_start = _add_months_end(
            as_of_date, -(PROPERTY_WINDOW_MONTHS - 1)
        ).replace(day=1)
        loan_window_end = _add_months_end(as_of_date, LOAN_ENDING_MONTHS)

        records: list[IntentRecord] = []
        intent_count = 0

        for cid in sorted(customer_ids):
            kpi_row = kpi_by_customer.get(cid, {})
            held_accounts = held_accounts_by_customer.get(cid, [])
            savings_accounts = [
                a for a in held_accounts if _clean_str(a.get("type")) == "savings"
            ]
            mortgage_accounts = [
                a for a in held_accounts if _clean_str(a.get("type")) == "mortgage"
            ]

            # Gather all transactions across held accounts (full attribution for joint).
            customer_txns: list[dict[str, object]] = []
            for acct in held_accounts:
                aid = _clean_str(acct.get("account_id"))
                customer_txns.extend(txns_by_account.get(aid, []))

            # Fallback metric calculations when kpi.customer is absent or omits a metric.
            computed = self._compute_metrics_from_txns(
                customer_txns=customer_txns,
                savings_accounts=savings_accounts,
                txns_by_account=txns_by_account,
                months_13=months_13,
                months_12_keys=months_12_keys,
                months_6_keys=months_6_keys,
                property_start=property_start,
            )

            nmi_val = _pick(kpi_row, "net_monthly_income", "nmi")
            nmi = (
                _to_float(nmi_val)
                if nmi_val is not None
                else float(computed["net_monthly_income"])
            )

            rises_val = _pick(kpi_row, "savings_rises_12m", "savings_rises")
            savings_rises = (
                _to_int(rises_val)
                if rises_val is not None
                else int(computed["savings_rises"])
            )

            growth_val = _pick(
                kpi_row,
                "savings_growth_12m",
                "savings_delta_12m",
                "savings_growth",
                "savings_delta",
            )
            savings_growth = (
                _to_float(growth_val)
                if growth_val is not None
                else float(computed["savings_growth"])
            )

            rent_months_val = _pick(
                kpi_row, "rent_months_ge_25pct", "rent_months_covered", "rent_coverage"
            )
            rent_min_val = _pick(kpi_row, "rent_min_12m", "rent_monthly_min")
            if rent_months_val is not None:
                rent_ok = _to_int(rent_months_val) >= RENT_WINDOW_MONTHS
                rent_min = (
                    _to_float(rent_min_val)
                    if rent_min_val is not None
                    else float(computed["rent_monthly_min"])
                )
            elif rent_min_val is not None:
                rent_min = _to_float(rent_min_val)
                rent_ok = rent_min >= MIN_RENT_SHARE_NMI * nmi
            else:
                rent_min = float(computed["rent_monthly_min"])
                rent_ok = rent_min >= MIN_RENT_SHARE_NMI * nmi

            prop_val = _pick(
                kpi_row, "property_count_6m", "property_count", "property_debits_6m"
            )
            property_count = (
                _to_int(prop_val)
                if prop_val is not None
                else int(computed["property_count"])
            )

            # 1. Savings signal
            savings_fired = (
                nmi > 0
                and savings_rises >= MIN_SAVINGS_RISES
                and savings_growth >= MIN_SAVINGS_GROWTH_NMI * nmi
            )

            # 2. Rent signal
            rent_fired = nmi > 0 and rent_ok

            # 3. External home-loan ending signal
            qualifying_loans: list[tuple[str, str, str, str]] = []
            for loan in loans_by_customer.get(cid, []):
                product = _clean_str(loan.get("product"))
                lender = _clean_str(loan.get("lender"))
                if product != "home_loan" or lender == bank_name:
                    continue
                end_date = _as_date(loan.get("end_date"), field="bureau_loans.end_date")
                if as_of_date < end_date <= loan_window_end:
                    qualifying_loans.append(
                        (cid, lender, product, end_date.isoformat())
                    )
            kpi_loan_ending = _to_bool(
                _pick(
                    kpi_row,
                    "loan_ending_flag",
                    "has_external_home_loan_ending",
                    "loan_ending",
                )
            )
            loan_ending_fired = bool(qualifying_loans) or kpi_loan_ending

            # 4. Property-related debits signal
            property_fired = property_count >= MIN_PROPERTY_DEBITS_6M

            signals_fired: list[SignalName] = []
            if savings_fired:
                signals_fired.append("savings")
            if rent_fired:
                signals_fired.append("rent")
            if loan_ending_fired:
                signals_fired.append("loan_ending")
            if property_fired:
                signals_fired.append("property")

            kpi_bank_mortgage = _to_bool(
                _pick(
                    kpi_row,
                    "has_bank_mortgage",
                    "bank_mortgage",
                    "bank_mortgage_flag",
                )
            )
            has_bank_mortgage = bool(mortgage_accounts) or kpi_bank_mortgage
            has_intent = len(signals_fired) >= 2 and not has_bank_mortgage
            if has_intent:
                intent_count += 1

            # Build traceable evidence items for every customer.
            evidence: list[Evidence] = []
            seen_evidence: set[tuple[str, str, str]] = set()

            for acct in sorted(
                mortgage_accounts, key=lambda a: _clean_str(a.get("account_id"))
            ):
                aid = _clean_str(acct.get("account_id"))
                joint_with = _clean_str(acct.get("joint_with"))
                role = (
                    f"joint_with={joint_with}" if joint_with else "sole mortgage holder"
                )
                _add_evidence(
                    evidence,
                    seen_evidence,
                    "accounts.csv",
                    aid,
                    f"mortgage account {aid} ({role}) excludes prospect intent",
                )
            if kpi_bank_mortgage and not mortgage_accounts:
                _add_evidence(
                    evidence,
                    seen_evidence,
                    "customers.csv",
                    cid,
                    f"customer {cid} flagged with existing bank mortgage",
                )

            if savings_fired:
                if savings_accounts:
                    for acct in sorted(
                        savings_accounts, key=lambda a: _clean_str(a.get("account_id"))
                    ):
                        aid = _clean_str(acct.get("account_id"))
                        _add_evidence(
                            evidence,
                            seen_evidence,
                            "accounts.csv",
                            aid,
                            f"savings rises={savings_rises}/12, 12m growth={savings_growth:.2f} (NMI={nmi:.2f})",
                        )
                else:
                    _add_evidence(
                        evidence,
                        seen_evidence,
                        "customers.csv",
                        cid,
                        f"savings rises={savings_rises}/12, 12m growth={savings_growth:.2f} (NMI={nmi:.2f})",
                    )

            if rent_fired:
                rent_txns = sorted(
                    [
                        t
                        for t in customer_txns
                        if _clean_str(t.get("category")) == "rent"
                        and _clean_str(t.get("direction")) == "debit"
                        and _as_date(t.get("date"), field="transactions.date").strftime(
                            "%Y-%m"
                        )
                        in months_12_keys
                    ],
                    key=lambda t: (
                        _as_date(t.get("date"), field="transactions.date").isoformat(),
                        _clean_str(t.get("txn_id")),
                    ),
                    reverse=True,
                )
                if rent_txns:
                    for t in rent_txns[:2]:
                        _add_evidence(
                            evidence,
                            seen_evidence,
                            "transactions.csv",
                            _clean_str(t.get("txn_id")),
                            _clean_str(t.get("description")),
                        )
                else:
                    _add_evidence(
                        evidence,
                        seen_evidence,
                        "customers.csv",
                        cid,
                        f"12m monthly rent minimum={rent_min:.2f} >= 25% of NMI ({nmi:.2f})",
                    )

            if loan_ending_fired:
                if qualifying_loans:
                    for loan_cid, lender, product, end_iso in sorted(qualifying_loans):
                        _add_evidence(
                            evidence,
                            seen_evidence,
                            "bureau_loans.csv",
                            f"{loan_cid}|{lender}|{product}|{end_iso}",
                            f"external {product} with {lender} ending {end_iso}",
                        )
                else:
                    _add_evidence(
                        evidence,
                        seen_evidence,
                        "customers.csv",
                        cid,
                        "external home loan ending within 12 months",
                    )

            if property_fired:
                prop_txns = sorted(
                    [
                        t
                        for t in customer_txns
                        if _clean_str(t.get("category")) == "property_related"
                        and _clean_str(t.get("direction")) == "debit"
                        and _as_date(t.get("date"), field="transactions.date")
                        >= property_start
                        and _as_date(t.get("date"), field="transactions.date")
                        <= as_of_date
                    ],
                    key=lambda t: (
                        _as_date(t.get("date"), field="transactions.date").isoformat(),
                        _clean_str(t.get("txn_id")),
                    ),
                    reverse=True,
                )
                if prop_txns:
                    for t in prop_txns[:3]:
                        _add_evidence(
                            evidence,
                            seen_evidence,
                            "transactions.csv",
                            _clean_str(t.get("txn_id")),
                            _clean_str(t.get("description")),
                        )
                else:
                    _add_evidence(
                        evidence,
                        seen_evidence,
                        "customers.csv",
                        cid,
                        f"{property_count} property_related debits in last 6 months",
                    )

            if not evidence:
                _add_evidence(
                    evidence,
                    seen_evidence,
                    "customers.csv",
                    cid,
                    f"evaluated customer {cid}: {len(signals_fired)} intent signal(s) fired",
                )

            records.append(
                IntentRecord(
                    customer_id=cid,
                    has_intent=has_intent,
                    signals_fired=signals_fired,
                    evidence=evidence,
                )
            )
            ctx.decide(
                cid,
                "intent" if has_intent else "no_intent",
                f"signals={signals_fired}, bank_mortgage={has_bank_mortgage}",
            )

        ctx.note(
            f"evaluated {len(records)} customers; {intent_count} with home-loan intent"
        )
        return ctx.result(DetectIntentOutput(records=records))

    @staticmethod
    def _compute_metrics_from_txns(
        *,
        customer_txns: list[dict[str, object]],
        savings_accounts: list[dict[str, object]],
        txns_by_account: dict[str, list[dict[str, object]]],
        months_13: list[dt.date],
        months_12_keys: list[str],
        months_6_keys: set[str],
        property_start: dt.date,
    ) -> dict[str, float | int]:
        as_of_date = months_13[-1]

        # 6-month NMI: average of monthly (salary + business_income) credits, zeros included.
        income_total = 0.0
        rent_by_month: dict[str, float] = {m: 0.0 for m in months_12_keys}
        property_count = 0

        for txn in customer_txns:
            txn_date = _as_date(txn.get("date"), field="transactions.date")
            if txn_date > as_of_date:
                continue
            month_key = txn_date.strftime("%Y-%m")
            cat = _clean_str(txn.get("category"))
            direction = _clean_str(txn.get("direction"))
            amount = _to_float(txn.get("amount"))

            if (
                direction == "credit"
                and cat in {"salary", "business_income"}
                and month_key in months_6_keys
            ):
                income_total += amount
            elif direction == "debit" and cat == "rent" and month_key in rent_by_month:
                rent_by_month[month_key] += amount
            elif (
                direction == "debit"
                and cat == "property_related"
                and txn_date >= property_start
            ):
                property_count += 1

        nmi = income_total / 6.0

        # 13 monthly savings snapshots across all held savings accounts.
        snapshots: list[float] = []
        for month_end in months_13:
            total_balance = 0.0
            for acct in savings_accounts:
                aid = _clean_str(acct.get("account_id"))
                eligible = [
                    t
                    for t in txns_by_account.get(aid, [])
                    if _as_date(t.get("date"), field="transactions.date") <= month_end
                ]
                if eligible:
                    latest = max(
                        eligible,
                        key=lambda t: (
                            _as_date(
                                t.get("date"), field="transactions.date"
                            ).isoformat(),
                            _clean_str(t.get("txn_id")),
                        ),
                    )
                    total_balance += _to_float(latest.get("balance_after"))
            snapshots.append(total_balance)

        rises = sum(
            1 for idx in range(1, len(snapshots)) if snapshots[idx] > snapshots[idx - 1]
        )
        growth = snapshots[-1] - snapshots[0] if snapshots else 0.0
        rent_min = min(rent_by_month.values()) if rent_by_month else 0.0

        return {
            "net_monthly_income": nmi,
            "savings_rises": rises,
            "savings_growth": growth,
            "rent_monthly_min": rent_min,
            "property_count": property_count,
        }
