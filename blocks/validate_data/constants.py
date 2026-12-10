"""Validation schemas, SQL and regex strings; values only, with no imports."""

REQUIRED_COLUMNS = {
    "raw.customers": (
        "customer_id",
        "city",
        "employment_type",
        "employer_id",
        "months_with_bank",
    ),
    "raw.employers": ("employer_id", "name", "sector"),
    "raw.accounts": ("account_id", "customer_id", "type", "opened_on", "joint_with"),
    "raw.transactions": (
        "txn_id",
        "account_id",
        "date",
        "amount",
        "direction",
        "balance_after",
        "description",
    ),
    "raw.label_queue": ("txn_id",),
    "raw.bureau_summary": ("customer_id", "score_band", "defaults_24m"),
    "raw.bureau_loans": (
        "customer_id",
        "lender",
        "product",
        "monthly_payment",
        "end_date",
    ),
}
UNIQUE_KEYS = {
    "raw.customers": ("customer_id",),
    "raw.employers": ("employer_id",),
    "raw.accounts": ("account_id",),
    "raw.transactions": ("txn_id",),
    "raw.label_queue": ("txn_id",),
    "raw.bureau_summary": ("customer_id",),
    "raw.bureau_loans": ("customer_id", "lender", "product", "end_date"),
}
OPTIONAL_EMPTY_COLUMNS = {
    "raw.customers": ("employer_id",),
    "raw.accounts": ("joint_with",),
}
ENUM_VALUES: dict[str, dict[str, tuple[str, ...]]] = {
    "raw.customers": {"employment_type": ("salaried", "self_employed")},
    "raw.accounts": {"type": ("current", "savings", "mortgage", "personal_loan")},
    "raw.transactions": {"direction": ("credit", "debit")},
    "raw.bureau_summary": {"score_band": ("A", "B", "C", "D", "E")},
    "raw.bureau_loans": {
        "product": ("home_loan", "personal_loan", "auto_loan", "card")
    },
}
MONEY_COLUMNS = {
    "raw.transactions": (("amount", True), ("balance_after", False)),
    "raw.bureau_loans": (("monthly_payment", True),),
}
INTEGER_COLUMNS = {
    "raw.customers": ("months_with_bank",),
    "raw.bureau_summary": ("defaults_24m",),
}
DATE_COLUMNS = {
    "raw.accounts": ("opened_on",),
    "raw.transactions": ("date",),
    "raw.bureau_loans": ("end_date",),
}
PROHIBITED_COLUMNS = ("age", "gender", "sex", "religion", "caste", "ethnicity", "race")
FIXED_PARAMS = {
    "dti_max_pct": 45,
    "stress_rate_pct": 10.5,
    "tenor_years": 20,
    "salary_months": 12,
    "income_swing_pct": 30,
    "large_credit_multiple": 3,
    "large_credit_inr": 500000,
}
MINIMUM_ROWS = {"raw.customers": 1000, "raw.label_queue": 2000}
HISTORY_MONTHS = 18
DATE_PATTERN = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
CLAUSE_PATTERN = r"(?m)^\s*(§\d+\.\d+)\s+"
HEADING_PATTERN = r"(?m)^#{1,6}\s"
POLICY_TITLE = "# Home loan credit policy"
GROUPED_NUMBER_PATTERN = r"(?<=\d),(?=\d)"
INCLUSIVE_SWING_PATTERN = r"(?:at least|>=|≥|no less than)\s*30\s*%"

# Each rule's clauses are checked together; numbering is never assumed.
POLICY_RULES = {
    "intent": (
        r"intent|prospect|two.*signals",
        (r"(?:at least\s+(?:two|2)|(?:two|2)\s+or more)",),
    ),
    "income": (
        r"average.*(?:salary|business)|net monthly income.*average",
        (r"\b6\s+(?:calendar\s+|full\s+)?months\b",),
    ),
    "obligations": (r"(?:existing|monthly).*obligations", (r"payments?",)),
    "affordability": (
        r"debt.to.income|stress rate|maximum loan.*formula",
        (r"\b45\s*%", r"\b10[.]5\s*%", r"\b20\s+years\b"),
    ),
    "salary": (
        r"salary.*(?:history|12)|salaried.*12",
        (r"\b12\s+(?:calendar\s+|full\s+)?months\b",),
    ),
    "swing": (
        r"self.employed.*(?:swing|differs|deviation|30)",
        (r"\b30\s*%", r"(?:more than|greater than|over|exceed\w*)\s*30\s*%"),
    ),
    "large_credit": (
        r"large credit|credit.*(?:3 times|500000)",
        (r"\b3\s+times\b", r"\b500000\b"),
    ),
    "gift": (r"\bgifts?\b", (r"always|whatever|regardless|any (?:size|amount)",)),
    "bureau": (r"default|score band.*\b[D-E]\b", (r"default", r"\bD\b", r"\bE\b")),
    "rate": (
        r"rate bands?",
        (r"\bA\b", r"\bB\b", r"\bC\b", r"\b1\b", r"\b2\b", r"\b3\b"),
    ),
    "order": (r"no.offer.*refer|referral.*offer", (r"no.offer.*refer",)),
}

SELECT_RAW_COLUMNS = "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'raw'"
COUNT_INVALID = "SELECT COUNT(*) AS n FROM {table} WHERE {predicate}"
COUNT_DUPLICATES = (
    "SELECT COUNT(*) AS n FROM (SELECT {columns} FROM {table} "
    "GROUP BY {columns} HAVING COUNT(*) > 1) duplicate_groups"
)
COUNT_ROWS = "SELECT COUNT(*) AS n FROM {table}"
MISSING_VALUE = '"{column}" IS NULL OR TRIM(CAST("{column}" AS VARCHAR)) = \'\''
INVALID_ENUM = (
    '"{column}" IS NOT NULL AND CAST("{column}" AS VARCHAR) NOT IN ({placeholders})'
)
INVALID_MONEY = (
    'TRY_CAST("{column}" AS DECIMAL(38, 10)) IS NULL '
    'OR TRY_CAST("{column}" AS DECIMAL(38, 10)) {operator} 0'
)
INVALID_INTEGER = (
    'TRY_CAST("{column}" AS DECIMAL(38, 10)) IS NULL '
    'OR TRY_CAST("{column}" AS DECIMAL(38, 10)) < 0 '
    'OR TRY_CAST("{column}" AS DECIMAL(38, 10)) % 1 <> 0'
)
INVALID_DATE = (
    'TRY_CAST("{column}" AS DATE) IS NULL '
    'OR NOT regexp_full_match(CAST("{column}" AS VARCHAR), ?)'
)

# All names below are fixed application values, never input-derived identifiers.
RELATIONSHIP_CHECKS = (
    (
        "raw.accounts",
        "raw.customers",
        "Unknown primary account holder",
        "SELECT COUNT(*) AS n FROM raw.accounts a LEFT JOIN raw.customers c ON a.customer_id=c.customer_id WHERE c.customer_id IS NULL",
    ),
    (
        "raw.accounts",
        "raw.customers",
        "Unknown joint account holder",
        "SELECT COUNT(*) AS n FROM raw.accounts a LEFT JOIN raw.customers c ON a.joint_with=c.customer_id WHERE a.joint_with IS NOT NULL AND a.joint_with<>'' AND c.customer_id IS NULL",
    ),
    (
        "raw.accounts",
        "raw.accounts",
        "Joint holder equals primary holder",
        "SELECT COUNT(*) AS n FROM raw.accounts WHERE joint_with=customer_id",
    ),
    (
        "raw.transactions",
        "raw.accounts",
        "Transaction references an unknown account",
        "SELECT COUNT(*) AS n FROM raw.transactions t LEFT JOIN raw.accounts a ON t.account_id=a.account_id WHERE a.account_id IS NULL",
    ),
    (
        "raw.label_queue",
        "raw.transactions",
        "Queue references an unknown transaction",
        "SELECT COUNT(*) AS n FROM raw.label_queue q LEFT JOIN raw.transactions t ON q.txn_id=t.txn_id WHERE t.txn_id IS NULL",
    ),
    (
        "raw.bureau_summary",
        "raw.customers",
        "Bureau summary references an unknown customer",
        "SELECT COUNT(*) AS n FROM raw.bureau_summary b LEFT JOIN raw.customers c ON b.customer_id=c.customer_id WHERE c.customer_id IS NULL",
    ),
    (
        "raw.customers",
        "raw.bureau_summary",
        "Customer is missing a bureau summary",
        "SELECT COUNT(*) AS n FROM raw.customers c LEFT JOIN raw.bureau_summary b ON c.customer_id=b.customer_id WHERE b.customer_id IS NULL",
    ),
    (
        "raw.bureau_loans",
        "raw.customers",
        "Bureau loan references an unknown customer",
        "SELECT COUNT(*) AS n FROM raw.bureau_loans b LEFT JOIN raw.customers c ON b.customer_id=c.customer_id WHERE c.customer_id IS NULL",
    ),
    (
        "raw.customers",
        "raw.employers",
        "Missing or unknown current employer",
        "SELECT COUNT(*) AS n FROM raw.customers c LEFT JOIN raw.employers e ON c.employer_id=e.employer_id WHERE c.employer_id IS NOT NULL AND c.employer_id<>'' AND e.employer_id IS NULL OR c.employment_type='salaried' AND (c.employer_id IS NULL OR c.employer_id='')",
    ),
    (
        "raw.customers",
        "raw.accounts",
        "Customer has no current or savings account",
        "SELECT COUNT(*) AS n FROM raw.customers c WHERE NOT EXISTS (SELECT 1 FROM raw.accounts a WHERE a.type IN ('current','savings') AND (a.customer_id=c.customer_id OR a.joint_with=c.customer_id))",
    ),
)
ACCOUNT_AFTER_DECISION = (
    "SELECT COUNT(*) AS n FROM raw.accounts WHERE TRY_CAST(opened_on AS DATE) > ?"
)
TRANSACTION_OUTSIDE_HISTORY = "SELECT COUNT(*) AS n FROM raw.transactions WHERE TRY_CAST(date AS DATE) < ? OR TRY_CAST(date AS DATE) > ?"
TRANSACTION_BEFORE_OPENING = (
    "SELECT COUNT(*) AS n FROM raw.transactions t JOIN raw.accounts a ON t.account_id=a.account_id "
    "WHERE TRY_CAST(t.date AS DATE) < TRY_CAST(a.opened_on AS DATE)"
)
INVALID_BALANCE_CONTINUITY = (
    "WITH history AS (SELECT account_id, direction, "
    "TRY_CAST(amount AS DECIMAL(38, 2)) amount, TRY_CAST(balance_after AS DECIMAL(38, 2)) balance, "
    "LAG(TRY_CAST(balance_after AS DECIMAL(38, 2))) OVER "
    "(PARTITION BY account_id ORDER BY TRY_CAST(date AS DATE), txn_id) previous_balance "
    "FROM raw.transactions) SELECT COUNT(*) AS n FROM history WHERE "
    "previous_balance IS NOT NULL AND balance <> previous_balance + "
    "CASE WHEN direction='credit' THEN amount ELSE -amount END"
)
BANK_LOAN_COVERAGE = (
    "WITH holders AS (SELECT account_id, customer_id, type FROM raw.accounts "
    "UNION SELECT account_id, joint_with, type FROM raw.accounts WHERE joint_with IS NOT NULL AND joint_with<>''), "
    "expected AS (SELECT customer_id, CASE WHEN type='mortgage' THEN 'home_loan' ELSE 'personal_loan' END product, "
    "COUNT(*) n FROM holders WHERE type IN ('mortgage','personal_loan') GROUP BY customer_id, product), "
    "actual AS (SELECT customer_id, product, COUNT(*) n FROM raw.bureau_loans "
    "WHERE lender=? AND product IN ('home_loan','personal_loan') GROUP BY customer_id, product) "
    "SELECT COUNT(*) AS n FROM expected e FULL OUTER JOIN actual a "
    "ON e.customer_id=a.customer_id AND e.product=a.product WHERE COALESCE(e.n,0)<>COALESCE(a.n,0)"
)
