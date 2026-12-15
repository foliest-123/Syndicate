"""Validate loaded banking tables and policy before downstream processing."""

from __future__ import annotations

import calendar
import datetime as dt
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.store import StoreError

from .constants import (
    ACCOUNT_AFTER_DECISION,
    BANK_LOAN_COVERAGE,
    CLAUSE_PATTERN,
    COUNT_DUPLICATES,
    COUNT_INVALID,
    COUNT_ROWS,
    DATE_COLUMNS,
    DATE_PATTERN,
    ENUM_VALUES,
    FIXED_PARAMS,
    GROUPED_NUMBER_PATTERN,
    HEADING_PATTERN,
    HISTORY_MONTHS,
    INCLUSIVE_SWING_PATTERN,
    INTEGER_COLUMNS,
    INVALID_BALANCE_CONTINUITY,
    INVALID_DATE,
    INVALID_ENUM,
    INVALID_INTEGER,
    INVALID_MONEY,
    MINIMUM_ROWS,
    MISSING_VALUE,
    MONEY_COLUMNS,
    OPTIONAL_EMPTY_COLUMNS,
    POLICY_RULES,
    POLICY_TITLE,
    PROHIBITED_COLUMNS,
    RELATIONSHIP_CHECKS,
    REQUIRED_COLUMNS,
    SELECT_RAW_COLUMNS,
    TRANSACTION_BEFORE_OPENING,
    TRANSACTION_OUTSIDE_HISTORY,
    UNIQUE_KEYS,
)


class ValidateDataInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Integration must supply this dataset's root policy, not a team template.
    policy_text: str | None = None


class ValidateDataOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    valid: bool
    issues: list[str]


class ValidateDataSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_folder: str = "policy"
    fail_on_error: bool = True
    enforce_minimum_sizes: bool = False
    max_reported_issues: int = Field(default=100, ge=1)


class DataValidationError(ValueError):
    """A failed validation gate; issues are available to standalone callers."""

    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__("Dataset validation failed: " + "; ".join(issues))


class ValidateData(Block[ValidateDataInput, ValidateDataOutput]):
    name = "validate_data"
    input_model = ValidateDataInput
    output_model = ValidateDataOutput
    settings_model = ValidateDataSettings

    def run(
        self, inputs: ValidateDataInput, ctx: BlockContext
    ) -> BlockResult[ValidateDataOutput]:
        settings = ValidateDataSettings.model_validate(ctx.settings)
        issues: list[str] = []

        ready = self.validate_required_tables_and_columns(ctx, issues)
        as_of, bank_name = self.validate_dataset_metadata(ctx.store.meta, issues)
        self.validate_table_values(ready, ctx, issues)
        self.validate_record_relationships(ready, ctx, issues)
        self.validate_transaction_history(ready, as_of, ctx, issues)
        self.validate_bank_loan_coverage(ready, bank_name, ctx, issues)

        if settings.enforce_minimum_sizes:
            self.validate_minimum_sizes(ready, ctx, issues)

        policy_text = self.load_supplied_policy(inputs, settings, ctx, issues)

        if policy_text is not None:
            self.validate_policy_document(policy_text, issues)

        return self.finish_validation(issues, settings, ctx)

    def validate_required_tables_and_columns(
        self, ctx: BlockContext, issues: list[str]
    ) -> set[str]:
        """Return only tables safe to use in later fixed-column queries."""
        columns: dict[str, set[str]] = {}

        for row in ctx.store.query(SELECT_RAW_COLUMNS):
            table = "raw." + str(row["table_name"])
            columns.setdefault(table, set()).add(str(row["column_name"]))

        ready = set()

        for table, required in REQUIRED_COLUMNS.items():
            if table not in columns:
                issues.append(f"Missing required table: {table}")
                continue

            missing = set(required) - columns[table]

            if missing:
                issues.append(f"{table}: missing columns {', '.join(sorted(missing))}")
            else:
                ready.add(table)

        for table, names in columns.items():
            prohibited = {name for name in names if name.lower() in PROHIBITED_COLUMNS}

            if prohibited:
                issues.append(
                    f"{table}: prohibited columns {', '.join(sorted(prohibited))}"
                )

        return ready

    def validate_dataset_metadata(
        self,
        meta: dict[str, Any],
        issues: list[str],
    ) -> tuple[dt.date | None, str | None]:
        """Validate metadata without letting malformed values abort the report."""
        if type(meta.get("statement")) is not int or meta["statement"] != 2:
            issues.append("meta.json: statement must be integer 2")

        if type(meta.get("seed")) is not int:
            issues.append("meta.json: seed must be an integer")

        as_of = self.parse_decision_date(meta.get("as_of_date"), issues)
        params = meta.get("params")

        if not isinstance(params, dict):
            issues.append("meta.json: params must be an object")
            return as_of, None

        expected_keys = set(FIXED_PARAMS) | {"bank_name"}

        if set(params) != expected_keys:
            issues.append(
                "meta.json: params must contain exactly the eight agreed keys"
            )

        for key, expected in FIXED_PARAMS.items():
            try:
                value = Decimal(str(params.get(key)))
            except (InvalidOperation, ValueError, TypeError):
                issues.append(f"meta.json: missing/invalid {key}")
                continue

            if not value.is_finite() or value != Decimal(str(expected)):
                issues.append(f"meta.json: {key} must equal {expected}")

        bank_name = params.get("bank_name")

        if not isinstance(bank_name, str) or not bank_name.strip():
            issues.append("meta.json: bank_name must be a non-empty string")
            return as_of, None

        return as_of, bank_name

    def parse_decision_date(self, value: object, issues: list[str]) -> dt.date | None:
        if not isinstance(value, str) or not re.fullmatch(DATE_PATTERN, value):
            issues.append("meta.json: as_of_date must use YYYY-MM-DD")
            return None

        try:
            day = dt.date.fromisoformat(value)
        except ValueError:
            issues.append("meta.json: as_of_date is not a real date")
            return None

        if day.day != calendar.monthrange(day.year, day.month)[1]:
            issues.append("meta.json: as_of_date must be a calendar month end")
            return None

        return day

    def count_violations(
        self,
        query: str,
        message: str,
        ctx: BlockContext,
        issues: list[str],
        params: list[Any] | None = None,
    ) -> None:
        count = int(ctx.store.query(query, params)[0]["n"])

        if count:
            issues.append(f"{message} ({count} violating row/group(s))")

    def check_column_predicate(
        self,
        table: str,
        predicate: str,
        message: str,
        ctx: BlockContext,
        issues: list[str],
        params: list[Any] | None = None,
    ) -> None:
        # Identifiers/predicates only come from this block's fixed constants.
        query = COUNT_INVALID.format(table=table, predicate=predicate)
        self.count_violations(query, message, ctx, issues, params)

    def validate_table_values(
        self, ready: set[str], ctx: BlockContext, issues: list[str]
    ) -> None:
        """Validate mandatory cells, keys, enums, finite numbers and ISO dates."""
        for table in sorted(ready):
            optional = OPTIONAL_EMPTY_COLUMNS.get(table, ())

            for column in REQUIRED_COLUMNS[table]:
                if column not in optional:
                    self.check_column_predicate(
                        table,
                        MISSING_VALUE.format(column=column),
                        f"{table}.{column}: missing value",
                        ctx,
                        issues,
                    )

            key_columns = ", ".join('"' + column + '"' for column in UNIQUE_KEYS[table])

            self.count_violations(
                COUNT_DUPLICATES.format(table=table, columns=key_columns),
                f"{table}: duplicate key",
                ctx,
                issues,
            )

            self.validate_enum_values(table, ctx, issues)
            self.validate_numeric_values(table, ctx, issues)
            self.validate_date_values(table, ctx, issues)

    def validate_enum_values(
        self, table: str, ctx: BlockContext, issues: list[str]
    ) -> None:
        for column, values in ENUM_VALUES.get(table, {}).items():
            predicate = INVALID_ENUM.format(
                column=column, placeholders=", ".join("?" for _ in values)
            )

            self.check_column_predicate(
                table,
                predicate,
                f"{table}.{column}: invalid value",
                ctx,
                issues,
                list(values),
            )

    def validate_numeric_values(
        self, table: str, ctx: BlockContext, issues: list[str]
    ) -> None:
        for column, positive in MONEY_COLUMNS.get(table, ()):
            predicate = INVALID_MONEY.format(
                column=column, operator="<=" if positive else "<"
            )

            self.check_column_predicate(
                table,
                predicate,
                f"{table}.{column}: invalid monetary value",
                ctx,
                issues,
            )

        for column in INTEGER_COLUMNS.get(table, ()):
            self.check_column_predicate(
                table,
                INVALID_INTEGER.format(column=column),
                f"{table}.{column}: expected non-negative integer",
                ctx,
                issues,
            )

    def validate_date_values(
        self, table: str, ctx: BlockContext, issues: list[str]
    ) -> None:
        for column in DATE_COLUMNS.get(table, ()):
            self.check_column_predicate(
                table,
                INVALID_DATE.format(column=column),
                f"{table}.{column}: expected valid YYYY-MM-DD",
                ctx,
                issues,
                [DATE_PATTERN],
            )

    def validate_record_relationships(
        self, ready: set[str], ctx: BlockContext, issues: list[str]
    ) -> None:
        for left, right, message, query in RELATIONSHIP_CHECKS:
            if {left, right} <= ready:
                self.count_violations(query, message, ctx, issues)

    def validate_transaction_history(
        self,
        ready: set[str],
        as_of: dt.date | None,
        ctx: BlockContext,
        issues: list[str],
    ) -> None:
        if as_of is not None:
            if "raw.accounts" in ready:
                self.count_violations(
                    ACCOUNT_AFTER_DECISION,
                    "Account opened after decision date",
                    ctx,
                    issues,
                    [as_of],
                )

            if "raw.transactions" in ready:
                ordinal = as_of.year * 12 + as_of.month - HISTORY_MONTHS
                year, month = divmod(ordinal, 12)
                start = dt.date(year, month + 1, 1)

                self.count_violations(
                    TRANSACTION_OUTSIDE_HISTORY,
                    "Transaction outside 18-month history",
                    ctx,
                    issues,
                    [start, as_of],
                )

        if {"raw.transactions", "raw.accounts"} <= ready:
            self.count_violations(
                TRANSACTION_BEFORE_OPENING,
                "Transaction before account opening",
                ctx,
                issues,
            )

        if "raw.transactions" in ready:
            self.count_violations(
                INVALID_BALANCE_CONTINUITY,
                "Transaction balance continuity mismatch",
                ctx,
                issues,
            )

    def validate_bank_loan_coverage(
        self,
        ready: set[str],
        bank_name: str | None,
        ctx: BlockContext,
        issues: list[str],
    ) -> None:
        if bank_name is not None and {"raw.accounts", "raw.bureau_loans"} <= ready:
            self.count_violations(
                BANK_LOAN_COVERAGE,
                "Bank loan/account coverage mismatch",
                ctx,
                issues,
                [bank_name],
            )

    def validate_minimum_sizes(
        self, ready: set[str], ctx: BlockContext, issues: list[str]
    ) -> None:
        for table, minimum in MINIMUM_ROWS.items():
            if table in ready:
                count = int(ctx.store.query(COUNT_ROWS.format(table=table))[0]["n"])

                if count < minimum:
                    issues.append(
                        f"{table}: expected at least {minimum} rows, got {count}"
                    )

    def load_supplied_policy(
        self,
        inputs: ValidateDataInput,
        settings: ValidateDataSettings,
        ctx: BlockContext,
        issues: list[str],
    ) -> str | None:
        """Use explicit dataset text or the configured document folder; never read files."""
        if inputs.policy_text is not None:
            return inputs.policy_text

        # Our data: DATA_DIR/policy/; SCHEMA.md C2 default / other team: DATA_DIR root.
        policies: list[dict[str, str]] = []
        for folder in (settings.policy_folder, "root"):
            try:
                docs = ctx.store.documents(folder)
            except StoreError:
                continue
            policies = [doc for doc in docs if doc["id"] == "credit_policy"]
            if policies:
                break
        else:
            if not policies:
                issues.append(
                    f"Supplied policy unavailable: no credit_policy in documents:{settings.policy_folder} or the data folder root"
                )
                return None

        if len(policies) != 1:
            issues.append("Exactly one supplied credit_policy document is required")
            return None

        return policies[0]["text"]

    def validate_policy_document(self, text: str, issues: list[str]) -> None:
        """Check numbered clauses and the explicit fixed values, not general legal meaning."""
        lines = text.lstrip().splitlines()

        if not lines or lines[0].strip() != POLICY_TITLE:
            issues.append("Policy must start with the agreed level-1 heading")

        clauses = self.parse_policy_clauses(text, issues)

        for rule, (selector, required_patterns) in POLICY_RULES.items():
            matching = " ".join(
                body for body in clauses if re.search(selector, body, re.IGNORECASE)
            )

            if not matching:
                issues.append(f"Policy is missing a clause for {rule}")
                continue

            normalised = re.sub(GROUPED_NUMBER_PATTERN, "", matching)

            for pattern in required_patterns:
                if not re.search(pattern, normalised, re.IGNORECASE):
                    issues.append(
                        f"Policy {rule}: missing expected fixed value or rule wording"
                    )
                    break

            if rule == "swing" and re.search(
                INCLUSIVE_SWING_PATTERN, matching, re.IGNORECASE
            ):
                issues.append(
                    "Policy income swing must be strictly more than 30%, not at least 30%"
                )

    def parse_policy_clauses(self, text: str, issues: list[str]) -> list[str]:
        matches = list(re.finditer(CLAUSE_PATTERN, text))

        if not matches:
            issues.append("Policy contains no numbered clauses")

        references = [match.group(1) for match in matches]

        if len(set(references)) != len(references):
            issues.append("Policy contains duplicate clause IDs")

        bodies = []

        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            body = re.split(HEADING_PATTERN, text[match.end() : end])[0].strip()

            if not body:
                issues.append(f"Policy clause {match.group(1)} is empty")

            bodies.append(body)

        return bodies

    def finish_validation(
        self,
        issues: list[str],
        settings: ValidateDataSettings,
        ctx: BlockContext,
    ) -> BlockResult[ValidateDataOutput]:
        reported = issues[: settings.max_reported_issues]

        if len(issues) > len(reported):
            reported.append(
                f"{len(issues) - len(reported)} additional issue(s) omitted"
            )

        ctx.note(f"Validation complete: valid={not issues}; issue groups={len(issues)}")

        for issue in reported:
            ctx.note(issue)

        if issues and settings.fail_on_error:
            raise DataValidationError(reported)

        return ctx.result(ValidateDataOutput(valid=not issues, issues=reported))
