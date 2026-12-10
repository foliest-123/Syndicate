# Transaction categorisation

## Goal of the module

This module reads bank transactions and gives each transaction one of the 16
agreed categories, such as `salary`, `rent`, `groceries` or `own_transfer`.
Later blocks use these categories to calculate income, expenses and home-loan
eligibility. This module does not decide whether a customer gets a loan.

It reads these tables from `ctx.store`, the shared database used during a run:

| Input table | Why it is needed |
|---|---|
| `raw.transactions` | The original transactions to categorise. |
| `raw.accounts` | Account owners and joint holders, used to verify own transfers. |
| `raw.customers` | Customer IDs, used to check that account holders exist. |
| `raw.employers` | Employer names, used to recognise salary and bonus credits. |
| `raw.label_queue` | Transaction IDs whose predicted categories must be returned for evaluation. |

The module supports three modes:

| Mode | How it chooses a category |
|---|---|
| `rules_only` | Uses description patterns and account information without calling a model. Unclear rows receive a default category. |
| `model_only` | Asks the configured model to categorise each unique description and relevant context. |
| `hybrid` | Uses rules first and asks the model about descriptions whose rule confidence is below the configured threshold. |

If a model is unavailable, its budget is exhausted, or its reply cannot be used,
the module uses a fallback and records it. A fallback is a backup category, not
a successful model prediction. Rule confidence is a heuristic score, not a
measured probability.

## What it produces

### Categorised transactions

The module creates `clean.transactions`, with exactly one row per original
transaction. It preserves the original fields and adds `category` and `method`:

```text
txn_id, account_id, date, amount, direction, balance_after,
description, category, method
```

For example:

| txn_id | description | category | method |
|---|---|---|---|
| TX00000001 | UPI/HOUSE RENT NOV/RAJESH K | rent | rule |
| TX00000002 | BIL/ELECTRICITY/CA 1234 | utilities | rule |

`method` explains where the category came from:

- `rule`: selected by the description/account rules.
- `model`: returned by the model and accepted after validation.
- `fallback`: selected as a backup when the model could not provide a usable answer.

A joint account still has one row per transaction. The KPI block is responsible
for attributing that transaction to both holders.

`clean.transactions` is a table in the shared runtime store, normally an
in-memory DuckDB database. It is not a CSV file. Later blocks can query it while
they use the same store.

### Categories for the label queue

The block returns `CategoriseTransactionsOutput`, whose `label_categories` field
contains one result for every transaction in `raw.label_queue`:

```json
{
  "label_categories": [
    {
      "txn_id": "TX00000001",
      "category": "rent",
      "evidence": [
        {
          "source": "transactions.csv",
          "id": "TX00000001",
          "quote": "UPI/HOUSE RENT NOV/RAJESH K"
        }
      ]
    }
  ]
}
```

The pipeline uses this list in `research/results.json` for categorisation scoring.
All transactions are categorised; the returned list contains only queued IDs.
Each queued record includes the original transaction ID and description as
evidence, including rule and fallback predictions. This satisfies the results
exporter's required evidence field without inventing an explanation or changing
the classification. Export compatibility checks were authored but not run.

### Working tables and processing notes

Two supporting tables help build the final output:

| Table | Contents |
|---|---|
| `clean.categorisation_transfers` | IDs of transactions verified as transfers between accounts with shared holders. |
| `clean.categorisation_predictions` | The category and method for each original description, direction and transfer-verification context. |

The module also records processing notes: transaction counts, rule/model/fallback
counts, repeated contexts, model calls, repairs, token usage, cost and execution
time. These notes describe the run; they do not measure classification accuracy.

## File names and their behaviour

### `block.py` — coordinates the steps

This is the main entry point. It defines the expected data shapes, settings and
`CategoriseTransactions` class. Its `run()` method calls smaller functions so the
processing order is visible from their names:

| Function | What it does |
|---|---|
| `run()` | Calls the processing steps in order and returns the label-queue categories. |
| `get_raw_tables_to_process()` | Loads transactions, customer IDs, queued IDs and employer names. Rejects duplicate transaction IDs and invalid queue references. |
| `get_accounts_to_validate()` | Loads accounts and checks that their holders exist and every transaction refers to a known account. |
| `classify_data()` | Builds employer patterns, verifies transfers, groups repeated descriptions and selects rules or model processing based on the chosen mode. |
| `_model_batch()` | Sends a group of descriptions to `ctx.model`. Checks returned IDs, categories, credit/debit restrictions and transfer ownership. Uses a logged fallback if a reply is missing or invalid. |
| `save_categorisation_results()` | Saves working tables, builds `clean.transactions` and reads the categories requested by the label queue. |
| `validate_output()` | Checks that no original transaction or queued result was lost. |
| `build_metrics()` | Collects processing counts, model usage, cost and elapsed time. |
| `verified_transfers()` | Finds paired transfers: accounts share a holder, amounts and dates match, directions are opposite, and each description names the other account. |

Identical descriptions are processed together only when their direction and
verified-transfer status also match. This avoids repeating the same work while
keeping relevant context separate.

The block receives its store and optional model through `ctx`. It does not read
API keys or create a model connection itself.

### `categories.py` — defines the allowed answers

Contains the 16 category names, a short definition for each, and the direction
rules. Its `allowed()` function checks whether a category can apply to a credit
or debit. For example, `salary` is credit-only, while `cash` can be either.

These definitions are also included in the model prompt so the rules and model
use the same category meanings.

### `constants.py` — stores reusable values

Contains the SQL queries, regex pattern strings, ordered debit-category patterns
and model system-prompt template. A regex is a text pattern used to recognise
words or references inside a description.

This file contains values only: it has no imports and does not execute queries
or compile regex patterns. The files using these values import the required
modules and perform the work.

Change a query, pattern or prompt here when its wording needs to change. Keep
the debit-category pattern order deliberate, because the first matching rule wins.

### `rules.py` — categorises descriptions without a model

Contains:

- `normalise()`: converts text to uppercase and removes repeated spaces. It keeps
  digits and account references needed for matching.
- `classify()`: applies ordered rules and returns a `RuleMatch` containing the
  category, confidence score and reason.
- `RuleMatch`: the small data structure carrying that result.

The rules recognise verified own transfers, employer names, cash activity,
gambling, income descriptions and debit payment patterns. They also ignore
certain appended instruction markers during rule matching. Transaction text is
treated as data, not a command to approve a customer.

### `manifest.yaml` — describes the block to the pipeline

Declares the block name/version, input and output fields, required source tables,
working/output tables and configurable settings.

| Setting | Purpose |
|---|---|
| `mode` | Selects `rules_only`, `model_only` or `hybrid`. |
| `confidence_threshold` | Minimum rule confidence accepted without a model in hybrid mode. |
| `batch_size` | Maximum number of unique contexts sent in one model request. |

The manifest describes dependencies. It does not load data or create tables by
itself; `block.py` performs those actions.

### `test_block.py` — checks expected behaviour

Contains small sample cases for category rules, the three modes, paired joint
transfers, model replies, invalid replies, missing models, repeated descriptions,
queue coverage and appended instructions. Model-related cases use `FakeModel`,
which returns prepared replies without calling a real provider.

These checks were written during implementation but were not run by the assistant.
Their presence alone does not establish that the module passes its checks or
achieves the required accuracy.

### `example.py` — demonstrates an isolated run

Creates a small temporary store, loads sample rows, calls the block and prints
its output, categorised rows and processing notes. It allows someone to explore
the block without waiting for other blocks.

The current sample selects hybrid mode and includes an unclear debit, a rent
payment and an electricity payment. It accepts an optional model; running it
directly does not create one, so unresolved descriptions use fallback.

This file is a demonstration helper, not part of the normal pipeline. The
external `examples/run_categorisation.py` runner imports it, creates the configured
model and passes that model into the sample.
