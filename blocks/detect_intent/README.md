# detect_intent

Status: implemented. Owner: Anusha (P1; Anusha backup).
This documentation update reviewed the source only; no tests or pipeline runs were performed.

## Goal of the module

Find customers showing home-loan intent. Intent means at least two of the four
signals below, with no existing mortgage account at this bank. It is a signal
for pre-underwriting, not an approval or an offer.

## Implemented responsibilities

- Read the month-end decision date from store metadata and build calendar-month windows.
- Attribute accounts and transactions to both primary and joint holders.
- Apply the savings, rent, external-loan-ending and property-payment signals.
- Exclude customers holding a mortgage account at this bank, including joint holders.
- Consume the canonical KPI fields from `compute_kpis`; do not recalculate missing KPIs.
- Return customer records in sorted customer-ID order, with fired signals and evidence.
- Log decisions through the block context. Make no model calls and write no tables or files.

## Files

| File | Behaviour |
| --- | --- |
| `block.py` | Defines input, output and evidence schemas; checks metadata and table availability; loads customer facts; evaluates intent and records evidence. It also contains the signal thresholds, conversion helpers and KPI-based signal evaluation. |
| `manifest.yaml` | Declares the empty input payload, `records` output, data dependencies and empty settings. |
| `test_block.py` | Contains checks for positive intent, one-signal look-alikes, joint mortgages, date and zero-income boundaries, required KPI dependencies and invalid inputs. |

There is no separate constants or helper module in this block's current folder.

## Inputs and outputs

Input: `{}`. The runner must load the dataset into `ctx.store` first.

| Source | How it is used |
| --- | --- |
| `kpi.customer` | Required canonical customer metrics produced by `compute_kpis`. |
| `clean.transactions` | Rent/property debit evidence; reads `txn_id`, `account_id`, `date`, `description`, `category` and filters `direction`. |
| `raw.accounts` | Primary/joint ownership, savings accounts and bank-mortgage exclusion. |
| `raw.bureau_loans` | Customer loans, lenders, products and end dates. |
| Store metadata | `as_of_date`, which must be a month end, and `params.bank_name` when bureau-loan rows exist. |

The block requires `kpi.customer`, `clean.transactions`, `raw.accounts` and `raw.bureau_loans`. Run `compute_kpis` first. Missing required tables fail explicitly.

Output: `records: list[IntentRecord]`. Each record contains `customer_id`,
`has_intent`, `signals_fired` and `evidence`. Each evidence item contains
`source`, `id` and `quote`. Customer coverage comes from `kpi.customer`; its producer must include every raw customer.

Example output shape, with illustrative evidence:

```json
{
  "records": [{
    "customer_id": "CU0001",
    "has_intent": true,
    "signals_fired": ["savings", "property"],
    "evidence": [{"source": "customers.csv", "id": "CU0001", "quote": "Illustrative supporting customer facts"}]
  }]
}
```

## Settings

None. Signal thresholds are defined in `block.py`, not supplied as runtime settings.

## Intent rules

| Signal | Behaviour |
| --- | --- |
| Savings | With positive NMI, at least nine monthly balance rises and a 12-month savings gain of at least six times net monthly income. |
| Rent | With positive NMI, rent of at least 25% of NMI in each of the last 12 calendar months, using `rent_months_ok_12` from the KPI producer. |
| Loan ending | An external `home_loan` ends strictly after `as_of_date` and on or before the month end 12 calendar months later. A recognised true loan-ending KPI flag also fires this signal. |
| Property | At least two `property_related` debit transactions in the last six calendar months. |

At least two signals must fire. A bank mortgage overrides those signals and
sets `has_intent=false`; fired signals may still be listed to explain the case.

## Current integration considerations

- Normally run after `categorise_transactions` and `compute_kpis`, then pass
  `records` to `pre_underwrite.intent`.
- `build_graph` is a separate producer; intent detection does not need its output.
- Missing dates, non-month-end metadata or missing required tables fail explicitly.
- This block is not the dataset-validation gate. Run `validate_data` upstream
  instead of relying on conversion defaults to detect every malformed value.
- Required KPI columns: `customer_id`, `net_monthly_income`, `savings_rise_months`, `savings_delta_12m`, `rent_months_ok_12`, `property_count_6m`, `loan_ending_flag` and `has_bank_mortgage`. These names match `compute_kpis`. No legacy aliases or transaction-based KPI fallback are used.

## Checks to run yourself

These commands were not run during this documentation update.

```powershell
uv run pytest blocks/detect_intent/test_block.py
uv run ruff check blocks/detect_intent
uv run ruff format --check blocks/detect_intent
uv run mypy blocks/detect_intent
```

