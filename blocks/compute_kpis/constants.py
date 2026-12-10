"""Plain configuration values, SQL and patterns; no imports or executable logic."""

INCOME_MONTHS = 6
HISTORY_MONTHS = 12
SAVINGS_SNAPSHOTS = 13
RENT_MIN_PCT = 25
GIFT_PATTERN = r"\bGIFT\b"
FIXED_PARAMS = {
    "dti_max_pct": 45,
    "stress_rate_pct": 10.5,
    "tenor_years": 20,
    "salary_months": 12,
    "income_swing_pct": 30,
    "large_credit_multiple": 3,
    "large_credit_inr": 500000,
}

SELECT_CUSTOMERS = (
    "SELECT customer_id, employment_type FROM raw.customers ORDER BY customer_id"
)
SELECT_ACCOUNTS = (
    "SELECT account_id, customer_id, joint_with, type, opened_on "
    "FROM raw.accounts ORDER BY account_id"
)
SELECT_TRANSACTIONS = (
    "SELECT txn_id, account_id, date, amount, direction, balance_after, description, category "
    "FROM clean.transactions ORDER BY account_id, date, txn_id"
)
SELECT_BUREAU_SUMMARY = "SELECT customer_id, score_band, defaults_24m FROM raw.bureau_summary ORDER BY customer_id"
SELECT_BUREAU_LOANS = (
    "SELECT customer_id, lender, product, monthly_payment, end_date "
    "FROM raw.bureau_loans ORDER BY customer_id, lender, product, end_date"
)
BUILD_ACCOUNT_HOLDERS = (
    "SELECT account_id, customer_id FROM raw.accounts "
    "UNION SELECT account_id, joint_with AS customer_id FROM raw.accounts "
    "WHERE joint_with IS NOT NULL AND joint_with <> ''"
)
COUNT_CUSTOMER_KPIS = "SELECT COUNT(*) AS n FROM kpi.customer"

KPI_COLUMNS = (
    "customer_id",
    "employment_type",
    "net_monthly_income",
    "existing_obligations",
    "salary_months_12",
    "income_swing_flag",
    "max_monthly_income_deviation_pct",
    "savings_balance_series_13m",
    "savings_rise_months",
    "savings_delta_12m",
    "rent_months_ok_12",
    "rent_ratio_min",
    "property_count_6m",
    "loan_ending_flag",
    "has_bank_mortgage",
    "large_credit_candidates",
    "gift_candidates",
    "score_band",
    "defaults_24m",
    "monthly_income_series_6m",
    "monthly_rent_series_12m",
    "loan_ending_candidates",
    "evidence",
    "evidence_complete",
    "evidence_issues",
)
JSON_COLUMNS = (
    "savings_balance_series_13m",
    "large_credit_candidates",
    "gift_candidates",
    "monthly_income_series_6m",
    "monthly_rent_series_12m",
    "loan_ending_candidates",
    "evidence",
    "evidence_issues",
)
EMPTY_CUSTOMER_KPIS = (
    "SELECT CAST(NULL AS VARCHAR) AS customer_id, "
    "CAST(NULL AS VARCHAR) AS employment_type, "
    "CAST(NULL AS DOUBLE) AS net_monthly_income, "
    "CAST(NULL AS DOUBLE) AS existing_obligations, "
    "CAST(NULL AS BIGINT) AS salary_months_12, "
    "CAST(NULL AS BOOLEAN) AS income_swing_flag, "
    "CAST(NULL AS DOUBLE) AS max_monthly_income_deviation_pct, "
    "CAST(NULL AS JSON) AS savings_balance_series_13m, "
    "CAST(NULL AS BIGINT) AS savings_rise_months, "
    "CAST(NULL AS DOUBLE) AS savings_delta_12m, "
    "CAST(NULL AS BIGINT) AS rent_months_ok_12, "
    "CAST(NULL AS DOUBLE) AS rent_ratio_min, "
    "CAST(NULL AS BIGINT) AS property_count_6m, "
    "CAST(NULL AS BOOLEAN) AS loan_ending_flag, "
    "CAST(NULL AS BOOLEAN) AS has_bank_mortgage, "
    "CAST(NULL AS JSON) AS large_credit_candidates, "
    "CAST(NULL AS JSON) AS gift_candidates, "
    "CAST(NULL AS VARCHAR) AS score_band, "
    "CAST(NULL AS BIGINT) AS defaults_24m, "
    "CAST(NULL AS JSON) AS monthly_income_series_6m, "
    "CAST(NULL AS JSON) AS monthly_rent_series_12m, "
    "CAST(NULL AS JSON) AS loan_ending_candidates, "
    "CAST(NULL AS JSON) AS evidence, "
    "CAST(NULL AS BOOLEAN) AS evidence_complete, "
    "CAST(NULL AS JSON) AS evidence_issues WHERE FALSE"
)
