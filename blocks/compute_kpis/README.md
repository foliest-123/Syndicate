# Customer KPI calculation

## Goal of the module

This block turns categorised transactions, account ownership and bureau loans
into one summary row per customer. A KPI is a calculated value, such as average
monthly income or the number of months with a salary credit.

`detect_intent` uses these values to find potential home-loan customers.
`pre_underwrite` uses them to assess affordability and check policy conditions.
This block does not decide intent, approve a loan or send an offer.

It reads `clean.transactions` from categorisation and the dataset's raw customer,
account, bureau-summary and bureau-loan tables. The existing store loader creates
the raw tables from CSVs. `as_of_date` and fixed policy parameters come from
`ctx.store.meta`, which is loaded from the dataset's `meta.json`.

No model, API key, graph or other block's Python implementation is used.

## What it produces

### `clean.account_holders`

One row per account/customer pair. Both holders of a joint account receive a
link to the same account; canonical transaction rows are not duplicated.

| account_id | customer_id |
|---|---|
| AC00001 | CU0001 |
| AC00001 | CU0002 |

When calculating KPIs, the whole shared account counts for each holder.
Bureau obligations come from the loan rows listed for that customer. The block
does not invent extra joint-loan links or count loan-payment transactions again.

### `kpi.customer`

One row for every raw customer, including customers with no transactions.
Important fields are:

| Field | Meaning |
|---|---|
| `customer_id`, `employment_type` | Customer identity and salaried/self-employed status. |
| `net_monthly_income` | Salary plus business-income credits over the last six calendar months, divided by six. Missing months contribute zero. |
| `existing_obligations` | Sum of bureau monthly payments whose end date is strictly after the decision date. |
| `salary_months_12` | Number of the last 12 months with a salary credit. Changing employers does not reset it. |
| `income_swing_flag` | For a self-employed customer, whether any of the six monthly incomes is more than 30% above/below the average. |
| `max_monthly_income_deviation_pct` | Largest percentage deviation from the six-month average. |
| `savings_balance_series_13m` | Thirteen month-end savings totals, needed for twelve monthly comparisons. |
| `savings_rise_months` | Number of those twelve comparisons where savings strictly increased. |
| `savings_delta_12m` | Latest savings total minus the total twelve months earlier. |
| `rent_months_ok_12` | Months where rent debits meet at least 25% of monthly income. |
| `rent_ratio_min` | Lowest monthly rent/income fraction: 0.25 means 25%. Null when income is zero. |
| `property_count_6m` | Number of property-related debit payments in the last six months. |
| `loan_ending_flag` | Whether an external home loan ends after the decision date and within the next twelve calendar months. |
| `has_bank_mortgage` | Whether the customer holds a mortgage account with this bank, including joint ownership. |
| `large_credit_candidates` | Recent non-own-transfer credits over 3 times income or INR 500000. Named sources are assessed later by underwriting. |
| `gift_candidates` | Recent credits containing the word GIFT, regardless of amount. |
| `score_band`, `defaults_24m` | Bureau facts, or null if the summary row is missing. |
| `monthly_income_series_6m`, `monthly_rent_series_12m` | Monthly totals supporting the calculations. |
| `loan_ending_candidates` | Bureau loan details supporting the loan-ending flag. |
| `evidence` | Original transaction, account, customer and bureau references supporting the KPIs. |
| `evidence_complete`, `evidence_issues` | Observable gaps such as missing bureau summary or bank-loan coverage. No good score is invented. |

Savings use the latest transaction ordered by `(date, txn_id)` on or before each
month end. Its balance is carried forward until another transaction arrives.
Under the agreed `data/SCHEMA.md`, an account with no earlier row contributes zero.

Calendar windows include the month of `as_of_date`. For 2026-11-30, the six-month
window is June through November. Exact-threshold checks are strict for income
swing and large credits, and inclusive for the rent threshold.

Calculations use Decimal without rounding money to whole rupees or paise.
Cross-products avoid dividing a repeating average when checking thresholds.
Numeric table columns use DOUBLE, so stored values have normal floating-point
representation limits. Monthly totals in JSON preserve decimal strings.

Nested lists are stored in JSON columns. `ctx.store.query()` returns those
columns as JSON text; consumers can use `json.loads(row["evidence"])`, for example.
Scalar fields such as income, counts and flags are returned as numbers/booleans.

These tables live in the shared runtime database, not in new CSV files. The block
returns `ComputeKpisOutput(customer_count=...)` so the runner can report coverage.

### Small example

If each of the last six months has INR 80000 of income and active bureau payments
total INR 10000 per month, the row has:

```text
net_monthly_income = 80000
existing_obligations = 10000
```

A second holder of the same account receives its full income too, but their
obligations are calculated from their own bureau loan rows.

## File names and their behaviour

### `block.py` — coordinates the calculation

`run()` calls small functions whose names show the processing order:

| Function | What it does |
|---|---|
| `get_dataset_metadata()` | Reads the decision date and bank name; rejects missing/conflicting fixed parameters or a date that is not a month end. |
| `load_input_tables()` | Loads and validates only required columns. It does not read city or protected attributes. |
| `validate_input_rows()` | Checks duplicate IDs, holder/customer links, bureau references and transaction dates. |
| `create_account_holder_bridge()` | Creates the primary/joint account-holder table using the SQL constant. |
| `calculate_customer_kpis()` | Groups records once by account/customer and calculates one row per customer. |
| `calculate_one_customer()` | Calls the separate income, rent, savings, loan, property and credit-candidate calculations. |
| `find_evidence_gaps()` | Marks missing bureau summaries, missing deposit accounts and observable missing bank-loan coverage. |
| `save_customer_kpis()` | Creates an explicitly typed table, serialises list fields as JSON and saves the rows. An empty run resets the output instead of leaving old rows. |
| `validate_output_coverage()` | Checks that the stored row count matches the unique processed customers. |

The block records customer counts and evidence-gap counts. It does not convert
an evidence gap into an offer/referral decision; later blocks own that decision.
Consumers must honour `evidence_complete` and inspect `evidence_issues`.

### `calculations.py` — contains the financial calculations

| Function | What it does |
|---|---|
| `month_start()`, `calendar_months()`, `month_end()` | Build calendar windows consistently across year/month boundaries. |
| `calculate_income_metrics()` | Calculates six-month income, salary coverage and self-employed income swing. |
| `calculate_rent_metrics()` | Builds twelve monthly rent totals and counts months meeting the threshold. |
| `calculate_savings_metrics()` | Finds thirteen month-end totals and calculates savings rises and growth. |
| `calculate_loan_metrics()` | Sums active obligations, finds external loans ending soon and checks bank mortgage ownership. |
| `collect_credit_candidates()` | Collects large credits and gifts without deciding whether a named source is sufficient. |
| `count_property_payments()` | Counts recent property-related debits. |
| `collect_source_evidence()` | Builds deduplicated references to the original source rows. |

Small result containers such as `IncomeMetrics` keep related values together.
These functions do not open a database or call a model.

### `models.py` — defines expected data shapes

Defines validated customer, account, transaction, bureau and KPI records.
It also defines the smaller monthly-value, credit-candidate and evidence records.
Invalid categories, negative amounts and malformed required values are rejected.

Models are local to this block. It does not import categorisation or underwriting
models; the team must keep the agreed interfaces aligned.

### `constants.py` — stores values only

Contains SQL statements, fixed metadata expectations, calendar window sizes,
column ordering and the gift regex string. There are no imports or calculations.
The files using these values import the required modules themselves.

`KPI_COLUMNS` matches the explicit output schema. This matters because the
current store writes rows by column position.

### `manifest.yaml` — describes the block to the runner

Declares source tables, output field `customer_count`, the two table writes and
that no approval is needed. There are no configurable policy overrides; fixed
values must match the dataset metadata and the problem statement.

### `test_block.py` — describes expected behaviour with sample cases

Contains authored checks for joint holders, employer changes, active-loan date
boundaries, strict credit/income thresholds, small gifts, own-transfer exclusion,
savings tie-breaking/carry-forward, zero income, metadata and city-shuffle
invariance. These checks have not been run by the assistant.

Implementation is unverified until the user runs the checks and integration.
Accuracy, runtime and downstream pass-test compliance are not claimed.
