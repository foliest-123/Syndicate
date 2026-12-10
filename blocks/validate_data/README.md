# Dataset validation

## Goal of the module

`validate_data` checks the loaded banking dataset before other blocks use it.
It finds missing inputs, invalid values, broken links and policy inconsistencies.
It does not repair records, categorise transactions or decide loan eligibility.

The runner must first load the selected CSV files and `meta.json` into the shared
store. This block uses the provided store APIs and does not open input files,
read evaluation labels or call a model.

## What it produces

A valid dataset returns:

```json
{"valid": true, "issues": []}
```

By default, invalid data raises `DataValidationError`, stopping the step. Its
`issues` attribute contains the reported problem groups. Notes are also written
to the run record so failures can be inspected.

With `fail_on_error=false`, the block instead returns an inspection report:

```json
{
  "valid": false,
  "issues": ["meta.json: dti_max_pct must equal 45"]
}
```

Inspection mode does not stop later steps automatically. A caller must check
`valid` before continuing; keep the default strict mode for a pipeline gate.
The block creates or modifies no tables, files or customer offers.

### Checks performed

| Area | What is checked |
|---|---|
| Tables and columns | All seven binding raw tables and their required columns exist. Missing-column tables are skipped by dependent checks to avoid misleading query failures. |
| Required cells | Required values are not null or blank; empty joint holder and employer fields are handled separately. |
| Unique records | Customer, employer, account, transaction, queue and bureau-summary IDs; bureau loans use the agreed composite key. |
| Value lists | Employment types, account types, transaction directions, bureau score bands and loan products. |
| Numbers | Positive transaction/loan amounts, non-negative balances, integer non-negative defaults and months with the bank. |
| Dates | Valid YYYY-MM-DD dates; month-end decision date; transactions within the 18-calendar-month history and after account opening. |
| Relationships | Known account holders, transaction accounts, queued transactions, bureau customers and current employers. Every customer needs a bureau summary and a current/savings account. |
| Joint accounts | Second holder must exist and differ from the primary holder. |
| Bank loans | Per-holder counts of mortgage/personal-loan accounts match this bank's corresponding bureau rows, including joint holders. No unprovided account-to-loan ID is assumed. |
| Balances | After the first transaction, each balance follows the preceding balance plus/minus the current amount, ordered by date and transaction ID. The first opening balance is unknown and is not invented. |
| Metadata | Statement 2, integer seed, month-end as_of_date and exactly the eight agreed parameter keys with the fixed numeric values. |
| Policy | Heading, numbered nonempty clauses, duplicate references, required rule sections and expected numeric/wording patterns. The income-swing rule must use strictly more than 30%. |
| Prohibited columns | The explicit demographic column denylist in constants.py. Other extra columns are not used by validation rules. |

A credit default, score D/E or short salary history is valid input describing a
customer. This block does not reject a dataset simply because a customer should
receive no offer. Those decisions belong to underwriting.

### Policy-loading handoff

`ValidateDataInput` accepts optional `policy_text`, which must come from the
selected dataset. Without it, the block asks `ctx.store.documents(policy_folder)`
for exactly one document with ID `credit_policy`.

The default document is DATA_DIR/credit_policy.md, but the unchanged store reads document subfolders only. A runner-level adapter must pass the selected root document as policy_text, or prepare an identical indexed copy under the configured policy folder. Do not replace the supplied policy with a repository template.
This block never silently reads the repository's own policy as a replacement.
A missing policy is a validation failure.

### Settings

| Setting | Default | Behaviour |
|---|---|---|
| `policy_folder` | `policy` | Dataset document folder used when policy_text is absent. |
| `fail_on_error` | `true` | Raise on invalid data; false is for inspecting issues. |
| `enforce_minimum_sizes` | `false` | When true, require at least 1000 customers and 2000 queue rows. False allows small development fixtures. |
| `max_reported_issues` | `100` | Limit detailed issue groups, with an extra omitted-count summary. All checks still run. |

Approximate employer/account counts, planted groups/tags, private evaluation
labels and classification accuracy belong to generator/research checks. They
are not inferred by this block. Size checks do not claim complete generator
conformance.

The policy checker uses explicit text patterns, not a model or complete semantic
proof. Unexpected wording may need pattern updates after review. It checks fixed
values in relevant clauses but cannot prove every possible natural-language rule
is consistent. Original CSV quote style, original decimal formatting and file
encoding cannot be established once the loader has converted values into tables.

## File names and their behaviour

### `block.py` — coordinates small validation steps

| Function | Behaviour |
|---|---|
| `run()` | Calls the validation steps, collects issues and finishes with success or failure. |
| `validate_required_tables_and_columns()` | Identifies available, complete schemas and checks the prohibited-column list. |
| `validate_dataset_metadata()` | Checks statement, seed, fixed parameters and bank name. |
| `parse_decision_date()` | Checks ISO format, real calendar dates and month end. |
| `validate_table_values()` | Coordinates required-cell and uniqueness checks, then delegates values to specialised functions. |
| `validate_enum_values()` | Checks fixed allowed values using parameterised SQL. |
| `validate_numeric_values()` | Checks amount signs, finite numbers and integer constraints. |
| `validate_date_values()` | Checks typed date conversion and the agreed date format. |
| `validate_record_relationships()` | Finds missing parent records and invalid holder/employer relationships. |
| `validate_transaction_history()` | Checks account opening dates, history boundaries and balance continuity. |
| `validate_bank_loan_coverage()` | Compares bank loan-account and bureau coverage per holder/product. |
| `validate_minimum_sizes()` | Runs optional dataset-size checks. |
| `load_supplied_policy()` | Reads injected policy text or the configured dataset document folder. |
| `validate_policy_document()` | Checks policy heading and required rule/value patterns. |
| `parse_policy_clauses()` | Extracts clauses and reports duplicate references or empty text. |
| `count_violations()` / `check_column_predicate()` | Shared helpers for fixed SQL checks and issue counts. |
| `finish_validation()` | Logs a bounded report, raises by default or returns an inspection result. |

Input/output/settings models and `DataValidationError` are defined in the same
file. No other block implementation is imported.

### `constants.py` — contains values only

Stores required columns, unique keys, allowed values, fixed parameter values,
SQL statements, policy rule patterns and date/heading regex strings.
It contains no imports, compiled patterns or executable validation logic.

SQL identifiers come only from these fixed application values. Customer values,
enum values and decision dates are supplied as query parameters.

### `manifest.yaml` — describes the block

Declares the optional policy input, valid/issues outputs, required raw tables,
settings, no writes and no approval requirement. It does not load the dataset or
activate the pipeline step by itself.

The currently commented validation step in usecase.yaml was left unchanged.
Enable the step after the selected policy is made available through policy_text or the configured document subfolder. Root policy loading is not automatic with the unchanged contract.

### `test_block.py` — contains authored checks

Includes a small valid fixture and checks for strict/inspection modes, metadata,
missing columns, unknown queue IDs, invalid amounts/balances, duplicate keys,
missing policy, policy wording and optional minimum sizes.

No tests, pipeline runs or model calls were performed during implementation.
The code still needs user-run validation, formatting/type checks and integration.


