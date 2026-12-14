"""Categorise canonical transactions with rules, model batches, or hybrid routing."""

from __future__ import annotations

import datetime as dt
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.model import ModelError, ModelOutputError
from contract.scoring import Evidence

from .categories import DEFINITIONS, Category, allowed
from .constants import (
    ACCOUNT_REFERENCE_PATTERN,
    BUILD_CLEAN_TRANSACTIONS,
    COUNT_CLEAN_TRANSACTIONS,
    DEFAULT_MODEL_MAX_OUTPUT_TOKENS,
    EMPLOYER_SUFFIX_PATTERN,
    EMPTY_PREDICTIONS,
    EMPTY_TRANSFERS,
    LITERAL_TOKEN_PATTERN,
    SELECT_ACCOUNTS,
    SELECT_CUSTOMERS,
    SELECT_EMPLOYERS,
    SELECT_LABEL_CATEGORIES,
    SELECT_LABEL_QUEUE,
    SELECT_TRANSACTIONS,
    SYSTEM_PROMPT,
)
from .rules import RuleMatch, classify, normalise, trusted_description


class LabelCategory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    txn_id: str
    category: Category
    evidence: list[Evidence] = Field(min_length=1)


class CategoriseTransactionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CategoriseTransactionsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label_categories: list[LabelCategory]


class CategoriseTransactionsSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["rules_only", "model_only", "hybrid"] = "hybrid"
    confidence_threshold: float = Field(default=0.8, ge=0, le=1)
    batch_size: int = Field(default=50, ge=1, le=200)
    max_output_tokens: int = Field(
        default=DEFAULT_MODEL_MAX_OUTPUT_TOKENS, ge=1024, le=65536
    )
    # Most this block may spend on the model in one run; None = the run's budget.
    max_cost_usd: float | None = Field(default=None, gt=0)


class Transaction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    txn_id: str
    account_id: str
    date: dt.date
    amount: Decimal = Field(gt=0, allow_inf_nan=False)
    direction: Literal["credit", "debit"]
    balance_after: Decimal = Field(ge=0, allow_inf_nan=False)
    description: str


class Account(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str
    customer_id: str
    joint_with: str | None
    type: Literal["current", "savings", "mortgage", "personal_loan"]

    def holders(self) -> set[str]:
        return {self.customer_id} | ({self.joint_with} if self.joint_with else set())


class ModelLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str
    category: Category


class BatchLabels(BaseModel):
    model_config = ConfigDict(extra="forbid")
    labels: list[ModelLabel]


# Cache keys include all row-level context actually used by these classifiers.
Signature = tuple[str, str, bool]


def verified_transfers(
    transactions: list[Transaction], accounts: dict[str, Account]
) -> set[str]:
    """Verify transfers between accounts with shared holders."""
    transaction_index: dict[tuple[str, dt.date, Decimal, str], list[Transaction]] = (
        defaultdict(list)
    )

    for transaction in transactions:
        transaction_key = (
            transaction.account_id,
            transaction.date,
            transaction.amount,
            transaction.direction,
        )
        transaction_index[transaction_key].append(transaction)

    accounts_by_upper_id = {
        account_id.upper(): account for account_id, account in accounts.items()
    }

    verified_transaction_ids: set[str] = set()

    for transaction in transactions:
        source_account = accounts[transaction.account_id]

        if source_account.type not in ("current", "savings"):
            continue

        # Find account references in the transaction description.
        referenced_account_ids = re.findall(
            ACCOUNT_REFERENCE_PATTERN, normalise(transaction.description)
        )

        for referenced_account_id in referenced_account_ids:
            target_account = accounts_by_upper_id.get(referenced_account_id)

            if target_account is None:
                continue

            if target_account.account_id == source_account.account_id:
                continue

            if target_account.type not in ("current", "savings"):
                continue

            shared_holders = source_account.holders() & target_account.holders()

            if not shared_holders:
                continue

            opposite_direction = (
                "debit" if transaction.direction == "credit" else "credit"
            )

            matching_transactions = transaction_index.get(
                (
                    target_account.account_id,
                    transaction.date,
                    transaction.amount,
                    opposite_direction,
                ),
                [],
            )

            source_account_id = re.escape(source_account.account_id.upper())

            account_reference_pattern = LITERAL_TOKEN_PATTERN.format(
                value=source_account_id
            )

            for matching_transaction in matching_transactions:
                matching_description = normalise(matching_transaction.description)

                if re.search(account_reference_pattern, matching_description):
                    verified_transaction_ids.add(transaction.txn_id)
                    break

            if transaction.txn_id in verified_transaction_ids:
                break

    return verified_transaction_ids


def bulk_write(ctx: BlockContext, table: str, rows: list[dict[str, object]]) -> int:
    """Write many rows in one store.write_query.

    Text columns are hex-encoded, so the statement holds only [0-9a-f] inside
    its literals whatever the descriptions contain (quotes, semicolons or
    injected text); DuckDB decodes them. Booleans go in as a 0/1 string.
    """
    parts = []
    for column in rows[0]:
        values = [row[column] for row in rows]
        if all(isinstance(value, bool) for value in values):
            bits = "".join("1" if value else "0" for value in values)
            parts.append(f"unnest(string_split_regex('{bits}', '')) = '1' AS {column}")
        else:
            packed = ",".join(str(value).encode("utf-8").hex() for value in values)
            parts.append(
                f"decode(unhex(unnest(string_split('{packed}', ',')))) AS {column}"
            )
    return ctx.store.write_query(table, "SELECT " + ", ".join(parts))


class CategoriseTransactions(
    Block[CategoriseTransactionsInput, CategoriseTransactionsOutput]
):
    name = "categorise_transactions"
    input_model = CategoriseTransactionsInput
    output_model = CategoriseTransactionsOutput
    settings_model = CategoriseTransactionsSettings

    def run(
        self, inputs: CategoriseTransactionsInput, ctx: BlockContext
    ) -> BlockResult[CategoriseTransactionsOutput]:
        # Cap this block's own model spend so later steps (the underwriting agent)
        # keep budget; rows past the cap fall back to rules.
        settings = CategoriseTransactionsSettings.model_validate(ctx.settings)
        model = ctx.model
        if model is None or settings.max_cost_usd is None:
            return self._run(inputs, ctx, settings)
        previous_cap = model.budget.cap_usd
        model.budget.cap_usd = min(
            previous_cap, model.budget.spent_usd + settings.max_cost_usd
        )
        try:
            return self._run(inputs, ctx, settings)
        finally:
            model.budget.cap_usd = previous_cap

    def _run(
        self,
        inputs: CategoriseTransactionsInput,
        ctx: BlockContext,
        settings: CategoriseTransactionsSettings,
    ) -> BlockResult[CategoriseTransactionsOutput]:
        started = perf_counter()
        model_call_start = len(ctx.model.calls) if ctx.model else 0

        transactions, customer_ids, label_queue, employer_names = (
            self.get_raw_tables_to_process(ctx)
        )

        accounts = self.get_accounts_to_validate(transactions, customer_ids, ctx)

        (
            transaction_groups,
            original_signatures,
            assigned_categories,
            unresolved_signatures,
            verified_transfer_ids,
        ) = self.classify_data(transactions, accounts, employer_names, settings, ctx)

        label_categories = self.save_categorisation_results(
            original_signatures, assigned_categories, verified_transfer_ids, ctx
        )

        self.validate_output(transactions, label_queue, label_categories, ctx)

        metrics = self.build_metrics(
            transactions,
            transaction_groups,
            unresolved_signatures,
            assigned_categories,
            verified_transfer_ids,
            settings,
            model_call_start,
            started,
            ctx,
        )

        ctx.note("categorisation_metrics=" + json.dumps(metrics, sort_keys=True))

        return ctx.result(
            CategoriseTransactionsOutput(label_categories=label_categories)
        )

    def get_raw_tables_to_process(
        self, ctx: BlockContext
    ) -> tuple[list[Transaction], set[str], list[str], list[str]]:
        """Load and validate transactions, customers, label queue and employers."""

        transaction_rows = ctx.store.query(SELECT_TRANSACTIONS)

        transactions = [Transaction.model_validate(row) for row in transaction_rows]

        transaction_ids = {transaction.txn_id for transaction in transactions}

        if len(transaction_ids) != len(transactions):
            raise ValueError("Duplicate transaction IDs")

        customer_rows = ctx.store.query(SELECT_CUSTOMERS)

        customer_ids = {str(row["customer_id"]) for row in customer_rows}

        queue_rows = ctx.store.query(SELECT_LABEL_QUEUE)

        label_queue = [str(row["txn_id"]) for row in queue_rows]

        if (
            len(set(label_queue)) != len(label_queue)
            or not set(label_queue) <= transaction_ids
        ):
            raise ValueError("Label queue must contain unique existing transaction IDs")

        employer_rows = ctx.store.query(SELECT_EMPLOYERS)

        employer_names = [str(row["name"]) for row in employer_rows]

        return transactions, customer_ids, label_queue, employer_names

    def get_accounts_to_validate(
        self, transactions: list[Transaction], customer_ids: set[str], ctx: BlockContext
    ) -> dict[str, Account]:
        """Load accounts and validate account ownership and transaction references."""

        account_rows = ctx.store.query(SELECT_ACCOUNTS)

        account_records = [Account.model_validate(row) for row in account_rows]

        accounts = {account.account_id: account for account in account_records}

        if len(accounts) != len(account_records):
            raise ValueError("Duplicate account IDs")

        for account in account_records:
            if not account.holders() <= customer_ids:
                raise ValueError("Unknown primary or joint account holder")

        for transaction in transactions:
            if transaction.account_id not in accounts:
                raise ValueError("Transaction references an unknown account")

        return accounts

    def classify_data(
        self,
        transactions: list[Transaction],
        accounts: dict[str, Account],
        employer_names: list[str],
        settings: CategoriseTransactionsSettings,
        ctx: BlockContext,
    ) -> tuple[
        dict[Signature, RuleMatch],
        dict[Signature, Signature],
        dict[Signature, tuple[Category, str]],
        list[Signature],
        set[str],
    ]:
        """Identify transfers, group transactions and assign categories."""

        if settings.mode == "hybrid" and ctx.model is None:
            ctx.note(
                "Hybrid mode has no configured model; uncertain contexts use "
                "logged rule fallbacks. Accuracy is not verified."
            )
        employer_patterns = []

        for employer_name in employer_names:
            short_name = re.sub(
                EMPLOYER_SUFFIX_PATTERN, "", normalise(employer_name)
            ).strip()

            if short_name:
                employer_patterns.append(
                    re.compile(
                        LITERAL_TOKEN_PATTERN.format(value=re.escape(short_name))
                    )
                )

        verified_transfer_ids = verified_transfers(transactions, accounts)

        transaction_groups: dict[Signature, RuleMatch] = {}
        original_signatures: dict[Signature, Signature] = {}

        for transaction in transactions:
            is_verified_transfer = transaction.txn_id in verified_transfer_ids

            original_signature = (
                transaction.description,
                transaction.direction,
                is_verified_transfer,
            )

            normalized_signature = (
                normalise(transaction.description),
                transaction.direction,
                is_verified_transfer,
            )

            original_signatures[original_signature] = normalized_signature

            if normalized_signature not in transaction_groups:
                transaction_groups[normalized_signature] = classify(
                    transaction.description,
                    transaction.direction,
                    employer_patterns,
                    is_verified_transfer,
                )

        assigned_categories: dict[Signature, tuple[Category, str]] = {}
        unresolved_signatures: list[Signature] = []

        for signature, rule_match in transaction_groups.items():
            if settings.mode == "rules_only" or (
                settings.mode == "hybrid"
                and rule_match.confidence >= settings.confidence_threshold
            ):
                assigned_categories[signature] = (
                    rule_match.category,
                    "rule",
                )
            else:
                unresolved_signatures.append(signature)

        for offset in range(
            0,
            len(unresolved_signatures),
            settings.batch_size,
        ):
            can_call_model = (
                ctx.model is not None
                and ctx.model.budget.spent_usd < ctx.model.budget.cap_usd
            )

            if can_call_model:
                batch = unresolved_signatures[offset : offset + settings.batch_size]
            else:
                batch = unresolved_signatures[offset:]

            batch_categories = self._model_batch(
                batch, transaction_groups, employer_names, settings, ctx, can_call_model
            )

            assigned_categories.update(batch_categories)

            if not can_call_model:
                break

        return (
            transaction_groups,
            original_signatures,
            assigned_categories,
            unresolved_signatures,
            verified_transfer_ids,
        )

    def save_categorisation_results(
        self,
        original_signatures: dict[Signature, Signature],
        assigned_categories: dict[Signature, tuple[Category, str]],
        verified_transfer_ids: set[str],
        ctx: BlockContext,
    ) -> list[LabelCategory]:
        """Save predictions and return categories for the label queue."""

        predictions = []

        for original_signature, normalized_signature in original_signatures.items():
            category, method = assigned_categories[normalized_signature]

            predictions.append(
                {
                    "description": original_signature[0],
                    "direction": original_signature[1],
                    "own_transfer_verified": original_signature[2],
                    "category": category,
                    "method": method,
                }
            )

        if verified_transfer_ids:
            transfer_rows = [
                {"txn_id": transaction_id}
                for transaction_id in sorted(verified_transfer_ids)
            ]

            ctx.store.write(
                "clean.categorisation_transfers",
                transfer_rows,
            )
        else:
            ctx.store.write_query(
                "clean.categorisation_transfers",
                EMPTY_TRANSFERS,
            )

        if predictions:
            # One bulk statement instead of row-by-row inserts: the run trace
            # showed store.write taking ~25 of ~33 seconds for ~240k rows.
            bulk_write(ctx, "clean.categorisation_predictions", predictions)
        else:
            ctx.store.write_query(
                "clean.categorisation_predictions",
                EMPTY_PREDICTIONS,
            )

        ctx.store.write_query(
            "clean.transactions",
            BUILD_CLEAN_TRANSACTIONS,
        )

        label_rows = ctx.store.query(SELECT_LABEL_CATEGORIES)

        return [
            LabelCategory(
                txn_id=row["txn_id"],
                category=row["category"],
                evidence=[
                    Evidence(
                        source="transactions.csv",
                        id=row["txn_id"],
                        quote=row["description"],
                    )
                ],
            )
            for row in label_rows
        ]

    def validate_output(
        self,
        transactions: list[Transaction],
        label_queue: list[str],
        label_categories: list[LabelCategory],
        ctx: BlockContext,
    ) -> None:
        """Check whether all transactions and queued labels were processed."""

        output_count = ctx.store.query(COUNT_CLEAN_TRANSACTIONS)[0]["n"]

        if output_count != len(transactions) or len(label_categories) != len(
            label_queue
        ):
            raise ValueError("Categorisation output coverage mismatch")

    def build_metrics(
        self,
        transactions: list[Transaction],
        transaction_groups: dict[Signature, RuleMatch],
        unresolved_signatures: list[Signature],
        assigned_categories: dict[Signature, tuple[Category, str]],
        verified_transfer_ids: set[str],
        settings: CategoriseTransactionsSettings,
        model_call_start: int,
        started: float,
        ctx: BlockContext,
    ) -> dict[str, object]:
        """Calculate categorisation, model usage and execution metrics."""

        methods = Counter(
            assigned_categories[
                (
                    normalise(transaction.description),
                    transaction.direction,
                    transaction.txn_id in verified_transfer_ids,
                )
            ][1]
            for transaction in transactions
        )

        model_calls = ctx.model.calls[model_call_start:] if ctx.model else []

        metrics: dict[str, object] = {
            "mode": settings.mode,
            "transactions": len(transactions),
            "unique_contexts": len(transaction_groups),
            "reused_contexts": len(transactions) - len(transaction_groups),
            "methods": dict(methods),
            "unresolved_contexts": len(unresolved_signatures),
            "model_calls": len(model_calls),
            "low_confidence_contexts": sum(
                rule_match.confidence < settings.confidence_threshold
                for rule_match in transaction_groups.values()
            ),
            "repaired_calls": sum(call.repaired for call in model_calls),
            "input_tokens": sum(call.input_tokens for call in model_calls),
            "output_tokens": sum(call.output_tokens for call in model_calls),
            "cost_usd": sum(call.cost_usd for call in model_calls),
            "runtime_s": round(perf_counter() - started, 6),
        }

        return metrics

    def _model_batch(
        self,
        batch: list[Signature],
        rules: dict[Signature, RuleMatch],
        employers: list[str],
        settings: CategoriseTransactionsSettings,
        ctx: BlockContext,
        can_call: bool,
    ) -> dict[Signature, tuple[Category, str]]:
        """Classify unresolved transaction groups using the model."""

        def get_fallback_category(signature: Signature) -> tuple[Category, str]:
            if settings.mode == "hybrid":
                return rules[signature].category, "fallback"

            if signature[1] == "credit":
                return "other_income", "fallback"

            return "other", "fallback"

        category_assignments = {
            signature: get_fallback_category(signature) for signature in batch
        }

        model = ctx.model
        if model is None or not can_call:
            ctx.note(
                f"Model unavailable or budget exhausted: "
                f"{len(batch)} contexts use fallback"
            )
            return category_assignments

        item_signatures = {
            f"item_{index}": signature for index, signature in enumerate(batch)
        }

        transaction_payload = [
            {
                "item_id": item_id,
                "description": trusted_description(signature[0]),
                "direction": signature[1],
                "verified_shared_account_transfer": signature[2],
            }
            for item_id, signature in item_signatures.items()
        ]

        system_prompt = SYSTEM_PROMPT.format(
            employers=json.dumps(employers),
            definitions=json.dumps(DEFINITIONS),
        )

        model_call_start = len(model.calls)
        ctx.note(
            f"Categorisation model batch: {len(batch)} contexts; "
            f"max_output_tokens={settings.max_output_tokens}"
        )
        try:
            response = model.complete(
                [
                    {
                        "role": "system",
                        "content": system_prompt,
                    },
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "transactions": transaction_payload,
                            }
                        ),
                    },
                ],
                schema=BatchLabels,
                max_tokens=settings.max_output_tokens,
                purpose=f"categorise_transactions:{settings.mode}",
            )

            labels = response.parsed.labels

            returned_item_ids = {label.item_id for label in labels}

            if len(labels) != len(item_signatures) or returned_item_ids != set(
                item_signatures
            ):
                ctx.note("Invalid model batch coverage: entire batch uses fallback")
                return category_assignments

            for label in labels:
                signature = item_signatures[label.item_id]

                if not allowed(label.category, signature[1]) or (
                    label.category == "own_transfer" and not signature[2]
                ):
                    ctx.note(
                        f"Invalid model direction/ownership label "
                        f"for {label.item_id}; fallback"
                    )
                    continue

                category_assignments[signature] = (
                    label.category,
                    "model",
                )

        except ModelError as error:
            ctx.note(
                f"Categorisation model failure "
                f"({type(error).__name__}); batch uses fallback"
            )
            if isinstance(error, ModelOutputError):
                output_counts = [
                    call.output_tokens for call in model.calls[model_call_start:]
                ]
                ctx.note(
                    "No valid JSON after the model adapter's repair. "
                    f"Output token counts={output_counts}; "
                    f"request limit={settings.max_output_tokens}. "
                    "If the limit is reached, increase max_output_tokens or "
                    "reduce batch_size. No raw model response is logged here."
                )

        return category_assignments
