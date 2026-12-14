"""Build customer KPIs from canonical categorised transactions and bureau data."""

from __future__ import annotations

import calendar
import datetime as dt
import json
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult

from .calculations import (
    calculate_income_metrics,
    calculate_loan_metrics,
    calculate_rent_metrics,
    calculate_savings_metrics,
    collect_credit_candidates,
    collect_source_evidence,
    count_property_payments,
)
from .constants import (
    BUILD_ACCOUNT_HOLDERS,
    COUNT_CUSTOMER_KPIS,
    EMPTY_CUSTOMER_KPIS,
    FIXED_PARAMS,
    JSON_COLUMNS,
    KPI_COLUMNS,
    SELECT_ACCOUNTS,
    SELECT_BUREAU_LOANS,
    SELECT_BUREAU_SUMMARY,
    SELECT_CUSTOMERS,
    SELECT_TRANSACTIONS,
)
from .models import (
    Account,
    BureauLoan,
    BureauSummary,
    Customer,
    CustomerKpis,
    Evidence,
    Transaction,
)


class ComputeKpisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ComputeKpisOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_count: int


class ComputeKpisSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class DatasetMetadata:
    as_of_date: dt.date
    bank_name: str
    income_swing_pct: Decimal
    large_credit_multiple: Decimal
    large_credit_inr: Decimal


@dataclass(frozen=True)
class InputTables:
    customers: list[Customer]
    accounts: list[Account]
    transactions: list[Transaction]
    summaries: list[BureauSummary]
    loans: list[BureauLoan]


class ComputeKpis(Block[ComputeKpisInput, ComputeKpisOutput]):
    name = "compute_kpis"
    input_model = ComputeKpisInput
    output_model = ComputeKpisOutput
    settings_model = ComputeKpisSettings

    def run(
        self, inputs: ComputeKpisInput, ctx: BlockContext
    ) -> BlockResult[ComputeKpisOutput]:

        ComputeKpisSettings.model_validate(ctx.settings)

        metadata = self.get_dataset_metadata(ctx)
        tables = self.load_input_tables(ctx)
        self.validate_input_rows(tables, metadata)
        self.create_account_holder_bridge(ctx)

        # Calculations use high-precision Decimal; threshold comparisons avoid division.
        with localcontext() as context:
            context.prec = 38
            records = self.calculate_customer_kpis(tables, metadata)

        self.save_customer_kpis(records, ctx)
        self.validate_output_coverage(records, ctx)

        incomplete = sum(not record.evidence_complete for record in records)

        ctx.note(
            f"Computed KPIs for {len(records)} customers; evidence gaps={incomplete}"
        )

        return ctx.result(ComputeKpisOutput(customer_count=len(records)))

    def get_dataset_metadata(self, ctx: BlockContext) -> DatasetMetadata:
        """Read decision date and validate the problem's fixed policy values."""

        try:
            params = ctx.store.meta["params"]
            values = {key: Decimal(str(params[key])) for key in FIXED_PARAMS}

            for key, expected in FIXED_PARAMS.items():
                if not values[key].is_finite() or values[key] != Decimal(str(expected)):
                    raise ValueError(f"Conflicting fixed metadata parameter: {key}")

            bank_name = params["bank_name"]

            if not isinstance(bank_name, str) or not bank_name.strip():
                raise ValueError("params.bank_name must be a non-empty string")

            as_of = dt.date.fromisoformat(str(ctx.store.meta["as_of_date"]))

        except (KeyError, TypeError, InvalidOperation) as error:
            raise ValueError("Missing or invalid dataset metadata") from error

        if as_of.day != calendar.monthrange(as_of.year, as_of.month)[1]:
            raise ValueError("as_of_date must be the last day of a calendar month")

        return DatasetMetadata(
            as_of,
            bank_name,
            values["income_swing_pct"],
            values["large_credit_multiple"],
            values["large_credit_inr"],
        )

    def load_input_tables(self, ctx: BlockContext) -> InputTables:
        """Load only the binding columns needed by this block; exclude city."""

        return InputTables(
            customers=[
                Customer.model_validate(row)
                for row in ctx.store.query(SELECT_CUSTOMERS)
            ],
            accounts=[
                Account.model_validate(row) for row in ctx.store.query(SELECT_ACCOUNTS)
            ],
            transactions=[
                Transaction.model_validate(row)
                for row in ctx.store.query(SELECT_TRANSACTIONS)
            ],
            summaries=[
                BureauSummary.model_validate(row)
                for row in ctx.store.query(SELECT_BUREAU_SUMMARY)
            ],
            loans=[
                BureauLoan.model_validate(row)
                for row in ctx.store.query(SELECT_BUREAU_LOANS)
            ],
        )

    def validate_input_rows(
        self, tables: InputTables, metadata: DatasetMetadata
    ) -> None:
        """Reject duplicates, unknown references and inconsistent transaction dates."""

        customer_ids = {row.customer_id for row in tables.customers}
        accounts = {row.account_id: row for row in tables.accounts}

        if len(customer_ids) != len(tables.customers):
            raise ValueError("Duplicate customer IDs")

        if len(accounts) != len(tables.accounts):
            raise ValueError("Duplicate account IDs")

        if len({row.txn_id for row in tables.transactions}) != len(tables.transactions):
            raise ValueError(
                "Duplicate clean transaction IDs; categorisation must not duplicate joint rows"
            )

        if len({row.customer_id for row in tables.summaries}) != len(tables.summaries):
            raise ValueError("Duplicate bureau summary customer IDs")

        if len({row.reference() for row in tables.loans}) != len(tables.loans):
            raise ValueError("Duplicate bureau loan composite IDs")

        for account in tables.accounts:
            if not account.holders() <= customer_ids:
                raise ValueError("Unknown primary or joint account holder")

            if account.joint_with == account.customer_id:
                raise ValueError(
                    "An account cannot name its primary holder as joint holder"
                )

            if account.opened_on > metadata.as_of_date:
                raise ValueError("Account opened after the decision date")

        for row in tables.transactions:
            transaction_account = accounts.get(row.account_id)

            if transaction_account is None:
                raise ValueError("Transaction references an unknown account")

            if (
                row.date < transaction_account.opened_on
                or row.date > metadata.as_of_date
            ):
                raise ValueError(
                    "Transaction falls outside account opening / decision dates"
                )

        for summary in tables.summaries:
            if summary.customer_id not in customer_ids:
                raise ValueError("Bureau summary references an unknown customer")

        for loan in tables.loans:
            if loan.customer_id not in customer_ids:
                raise ValueError("Bureau loan references an unknown customer")

    def create_account_holder_bridge(self, ctx: BlockContext) -> None:
        """Create one account/customer link per holder without changing transactions."""

        ctx.store.write_query("clean.account_holders", BUILD_ACCOUNT_HOLDERS)

    def calculate_customer_kpis(
        self, tables: InputTables, metadata: DatasetMetadata
    ) -> list[CustomerKpis]:
        """Index rows once, then calculate an independent KPI record per customer."""

        accounts_by_customer: dict[str, list[Account]] = defaultdict(list)
        transactions_by_account: dict[str, list[Transaction]] = defaultdict(list)
        loans_by_customer: dict[str, list[BureauLoan]] = defaultdict(list)

        summaries = {row.customer_id: row for row in tables.summaries}

        for account in tables.accounts:
            for holder in sorted(account.holders()):
                accounts_by_customer[holder].append(account)

        for row in tables.transactions:
            transactions_by_account[row.account_id].append(row)

        for history in transactions_by_account.values():
            history.sort(key=lambda row: (row.date, row.txn_id))

        for loan in tables.loans:
            loans_by_customer[loan.customer_id].append(loan)

        results = []

        for customer in tables.customers:
            accounts = accounts_by_customer[customer.customer_id]

            transactions = [
                row
                for account in accounts
                for row in transactions_by_account.get(account.account_id, [])
            ]

            transactions.sort(key=lambda row: (row.date, row.txn_id))

            calculate_customer = self.calculate_one_customer(
                customer,
                accounts,
                transactions,
                transactions_by_account,
                loans_by_customer[customer.customer_id],
                summaries.get(customer.customer_id),
                metadata,
            )

            results.append(calculate_customer)

        return results

    def calculate_one_customer(
        self,
        customer: Customer,
        accounts: list[Account],
        transactions: list[Transaction],
        by_account: dict[str, list[Transaction]],
        loans: list[BureauLoan],
        summary: BureauSummary | None,
        metadata: DatasetMetadata,
    ) -> CustomerKpis:
        """Combine clearly named financial calculations; never decide eligibility."""

        income = calculate_income_metrics(
            transactions,
            metadata.as_of_date,
            customer.employment_type,
            metadata.income_swing_pct,
        )

        rent = calculate_rent_metrics(transactions, metadata.as_of_date, income)

        savings = calculate_savings_metrics(accounts, by_account, metadata.as_of_date)

        loan_metrics = calculate_loan_metrics(
            accounts, loans, metadata.as_of_date, metadata.bank_name
        )

        large, gifts = collect_credit_candidates(
            transactions,
            metadata.as_of_date,
            income,
            metadata.large_credit_multiple,
            metadata.large_credit_inr,
        )

        evidence = collect_source_evidence(
            customer.customer_id,
            accounts,
            transactions,
            loans,
            savings,
            metadata.as_of_date,
        )

        if summary is not None:
            evidence.append(
                Evidence(
                    source="bureau_summary.csv",
                    id=customer.customer_id,
                    quote=f"score_band={summary.score_band}; defaults_24m={summary.defaults_24m}",
                )
            )

        issues = self.find_evidence_gaps(accounts, loans, summary, metadata.bank_name)

        return CustomerKpis(
            customer_id=customer.customer_id,
            employment_type=customer.employment_type,
            net_monthly_income=income.average,
            existing_obligations=loan_metrics.obligations,
            salary_months_12=income.salary_months,
            income_swing_flag=income.swing,
            max_monthly_income_deviation_pct=income.max_deviation_pct,
            savings_balance_series_13m=savings.series,
            savings_rise_months=savings.rise_months,
            savings_delta_12m=savings.delta,
            rent_months_ok_12=rent.months_ok,
            rent_ratio_min=rent.minimum_ratio,
            property_count_6m=count_property_payments(
                transactions,
                metadata.as_of_date,
            ),
            loan_ending_flag=bool(loan_metrics.ending),
            has_bank_mortgage=loan_metrics.has_bank_mortgage,
            large_credit_candidates=large,
            gift_candidates=gifts,
            score_band=summary.score_band if summary else None,
            defaults_24m=summary.defaults_24m if summary else None,
            monthly_income_series_6m=income.series,
            monthly_rent_series_12m=rent.series,
            loan_ending_candidates=loan_metrics.ending,
            evidence=evidence,
            evidence_complete=not issues,
            evidence_issues=issues,
        )

    def find_evidence_gaps(
        self,
        accounts: list[Account],
        loans: list[BureauLoan],
        summary: BureauSummary | None,
        bank_name: str,
    ) -> list[str]:
        """Report observable gaps without inventing score/default or joint-loan data."""

        issues = []

        if not any(account.type in ("current", "savings") for account in accounts):
            issues.append("No current or savings account found")

        if summary is None:
            issues.append("Missing bureau summary")

        for account_type, product in (
            ("mortgage", "home_loan"),
            ("personal_loan", "personal_loan"),
        ):
            expected = sum(account.type == account_type for account in accounts)

            actual = sum(
                loan.lender == bank_name and loan.product == product for loan in loans
            )

            if actual < expected:
                issues.append(
                    f"Missing Bank bureau coverage for {account_type} account(s)"
                )

        return issues

    def save_customer_kpis(
        self, records: list[CustomerKpis], ctx: BlockContext
    ) -> None:
        """Create a typed table, preserving nulls and serialising nested fields as JSON."""

        ctx.store.write_query("kpi.customer", EMPTY_CUSTOMER_KPIS)

        rows = []

        for record in records:
            values = record.model_dump()
            json_values = record.model_dump(mode="json")

            for column in JSON_COLUMNS:
                values[column] = json.dumps(json_values[column])

            # Store.write inserts positionally; order must match the explicit schema.
            rows.append({column: values[column] for column in KPI_COLUMNS})

        if rows:
            ctx.store.write("kpi.customer", rows, mode="append")

    def validate_output_coverage(
        self, records: list[CustomerKpis], ctx: BlockContext
    ) -> None:
        """Ensure one stored KPI row per processed customer, including empty datasets."""

        count = ctx.store.query(COUNT_CUSTOMER_KPIS)[0]["n"]

        if count != len(records) or len({row.customer_id for row in records}) != len(
            records
        ):
            raise ValueError("Customer KPI output coverage mismatch")
