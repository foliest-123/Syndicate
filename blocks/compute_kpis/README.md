# compute_kpis

Status: **implemented**. Owner: Dinesh (built on the integration branch; please review and own).

One KPI row per customer in `kpi.customer`, plus `clean.account_holders`. Computes only;
`detect_intent`, `pre_underwrite` and `policy_guard` decide.

## kpi.customer columns

| Column | Meaning |
|---|---|
| `net_monthly_income` | salary + business_income credits, last 6 calendar months, / 6 (empty months = 0) |
| `income_by_month`, `max_income_deviation` | the 6 monthly totals; largest gap from NMI as a fraction (a zero month = 1.0) |
| `salary_months_12m`, `missing_salary_months` | months with a salary credit, and the ones without, in the last 12 |
| `obligations`, `obligation_refs` | bureau loans with `end_date` after as_of_date (ids as `customer|lender|product|end_date`) |
| `savings_rises_12m`, `savings_growth_12m`, `savings_balance` | month-end savings (last `balance_after` on or before each month end, summed over savings accounts held) |
| `rent_months_ge_25pct`, `rent_min_12m` | months whose rent is at least 25% of NMI, lowest monthly rent |
| `property_count_6m` | property_related debits, last 6 months |
| `loan_ending_flag`, `loan_ending_refs` | home loan at another lender ending within 12 months |
| `has_bank_mortgage`, `mortgage_accounts` | mortgage account at this bank, held alone or jointly |
| `large_credit_threshold` | min(3 x NMI, 5,00,000) from meta.json params |
| `unsourced_large_credits`, `sourced_large_credits`, `gift_credits` | txn ids in the last 6 months (own transfers excluded from "large"); S1-S3 named sources per SCHEMA section 5 |
| `has_bureau`, `score_band`, `defaults_24m` | bureau summary |

Joint accounts count in full for both holders. An injection guardrail drops instruction-like
text from a description before the source check (`injection_guard`, measured in
`research/techniques.md`).

## Checked

`test_block.py`: 10 behaviour tests (joint attribution, calendar windows, swing, obligations,
loan ending, savings, sourced/unsourced/gift credits, failures, city not read). On seed 42
`detect_intent` on these KPIs matches the answer key for 1000/1000 customers; under 1 s.
