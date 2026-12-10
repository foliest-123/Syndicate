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
        for table in (
            "kpi.customer",
            "clean.transactions",
            "raw.accounts",
            "raw.bureau_loans",
        ):
            if table not in available:
                raise ValueError(f"missing required table: {table}")

        account_rows = ctx.store.query(
            "SELECT account_id, customer_id, type, joint_with FROM raw.accounts"
        )
        loan_rows = ctx.store.query(
            "SELECT customer_id, lender, product, end_date FROM raw.bureau_loans"
        )
        if loan_rows and not bank_name:
            raise ValueError(
                "store metadata params.bank_name is required for bureau_loans"
            )

        kpi_by_customer: dict[str, dict[str, object]] = {}
        for row in ctx.store.query(
            "SELECT customer_id, net_monthly_income, savings_rises_12m, "
            "savings_growth_12m, rent_min_12m, rent_months_ge_25pct, "
            "property_count_6m, loan_ending_flag, has_bank_mortgage "
            "FROM kpi.customer"
        ):
            cid = _clean_str(row.get("customer_id"))
            if cid:
                kpi_by_customer[cid] = row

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

        # Index only rent and property_related debits from clean.transactions for evidence.
        evidence_txns_by_account: dict[str, list[dict[str, object]]] = defaultdict(list)
        for txn in ctx.store.query(
            "SELECT txn_id, account_id, date, description, category "
            "FROM clean.transactions "
            "WHERE lower(CAST(direction AS VARCHAR)) = 'debit' "
            "AND lower(CAST(category AS VARCHAR)) IN ('rent', 'property_related')"
        ):
            aid = _clean_str(txn.get("account_id"))
            if aid:
                evidence_txns_by_account[aid].append(txn)

        months_12_keys = {
            _add_months_end(as_of_date, offset).strftime("%Y-%m")
            for offset in range(-11, 1)
        }
        property_start = _add_months_end(
            as_of_date, -(PROPERTY_WINDOW_MONTHS - 1)
        ).replace(day=1)
        loan_window_end = _add_months_end(as_of_date, LOAN_ENDING_MONTHS)

        records: list[IntentRecord] = []
        intent_count = 0

        for cid in sorted(kpi_by_customer):
            kpi_row = kpi_by_customer[cid]
            held_accounts = held_accounts_by_customer.get(cid, [])
            savings_accounts = [
                a for a in held_accounts if _clean_str(a.get("type")) == "savings"
            ]
            mortgage_accounts = [
                a for a in held_accounts if _clean_str(a.get("type")) == "mortgage"
            ]

            customer_txns: list[dict[str, object]] = []
            for acct in held_accounts:
                aid = _clean_str(acct.get("account_id"))
                customer_txns.extend(evidence_txns_by_account.get(aid, []))

            nmi = _to_float(kpi_row.get("net_monthly_income"))
            savings_rises = _to_int(kpi_row.get("savings_rises_12m"))
            savings_growth = _to_float(kpi_row.get("savings_growth_12m"))
            rent_months_ge_25pct = _to_int(kpi_row.get("rent_months_ge_25pct"))
            rent_min = _to_float(kpi_row.get("rent_min_12m"))
            property_count = _to_int(kpi_row.get("property_count_6m"))
            kpi_loan_ending = bool(kpi_row.get("loan_ending_flag"))
            kpi_bank_mortgage = bool(kpi_row.get("has_bank_mortgage"))

            # 1. Savings signal
            savings_fired = (
                nmi > 0
                and savings_rises >= MIN_SAVINGS_RISES
                and savings_growth >= MIN_SAVINGS_GROWTH_NMI * nmi
            )

            # 2. Rent signal
            rent_fired = nmi > 0 and rent_months_ge_25pct >= RENT_WINDOW_MONTHS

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
                        if _clean_str(t.get("category")).lower() == "rent"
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
                        if _clean_str(t.get("category")).lower() == "property_related"
                        and property_start
                        <= _as_date(t.get("date"), field="transactions.date")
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
