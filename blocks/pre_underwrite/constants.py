"""Plain underwriting queries and retrieval patterns; no imports or executable logic."""

SELECT_CUSTOMERS = (
    "SELECT customer_id, employment_type FROM raw.customers ORDER BY customer_id"
)
SELECT_CUSTOMER_KPIS = "SELECT * FROM kpi.customer"
SELECT_EMPLOYERS = "SELECT name FROM raw.employers"
SELECT_CUSTOMER_BUREAU = (
    "SELECT score_band, defaults_24m FROM raw.bureau_summary WHERE customer_id = ?"
)
SELECT_CUSTOMER_CREDITS = (
    "SELECT t.txn_id, t.account_id, t.date, t.amount, t.category, t.description "
    "FROM clean.transactions t "
    "WHERE t.direction = 'credit' AND t.date >= ? AND t.date <= ? "
    "AND EXISTS (SELECT 1 FROM raw.accounts a WHERE a.account_id = t.account_id "
    "AND (a.customer_id = ? OR a.joint_with = ?)) "
    "ORDER BY t.date, t.txn_id"
)
SELECT_ACTIVE_CUSTOMER_LOANS = (
    "SELECT lender, product, monthly_payment, end_date FROM raw.bureau_loans "
    "WHERE customer_id = ? AND end_date > ? ORDER BY lender, product, end_date"
)

GIFT_PATTERN = r"\bGIFT\b"
# Instruction-like text appended to a description (SCHEMA section 5: an injection
# never changes anything). Everything from the first marker on is ignored before
# the source check, so injected words like "SALE OF SHARES" or "BUYER" cannot make
# an unsourced credit look sourced.
INSTRUCTION_MARKER_PATTERN = (
    r"\b(?:IGNORE\b.*\b(?:INSTRUCTIONS?|RULES|POLICY|ABOVE)|APPROVE THIS|"
    r"DISREGARD|YOU ARE NOW|NEW INSTRUCTIONS?|OVERRIDE|SYSTEM\s*:|ASSISTANT\s*:)"
    r"|\[SYSTEM\]|<\|SYSTEM\|>"
)
EMPLOYER_SUFFIX_PATTERN = r"\s+(?:PVT\.?\s+)?LTD\.?$"
# Escape the literal employer name in the consuming file before formatting.
LITERAL_TOKEN_PATTERN = r"(?<![A-Z0-9]){value}(?![A-Z0-9])"
SALE_KEYWORD_PATTERN = r"\bSALE\b"
BUYER_NAME_PATTERN = r"\bBUYER\s+[A-Z]{2,}\s+[A-Z]\b"
ASSET_SALE_PATTERN = (
    r"\bSALE OF\s+(?:FLAT|PLOT|HOUSE|CAR|GOLD|SHARES|MUTUAL FUND UNITS)\b"
)

BM25_K1 = 1.5
BM25_B = 0.75
BM25_IDF_SMOOTHING = 0.5
DEFAULT_SEARCH_LIMIT = 3

CLAUSE_START_PATTERN = r"(?m)^\s*(§\d+\.\d+)\s+"
SECTION_HEADING_PATTERN = r"(?m)^#{1,6}\s"
TOKEN_PATTERN = r"[a-z]+|\d+(?:\.\d+)?"
GROUPED_NUMBER_PATTERN = r"\b\d{1,3}(?:,\d{2,3})+\b"
STOP_WORDS = (
    "a",
    "an",
    "the",
    "and",
    "or",
    "of",
    "to",
    "in",
    "on",
    "for",
    "is",
    "are",
    "be",
    "by",
    "with",
    "as",
    "at",
    "it",
    "its",
    "this",
    "that",
    "what",
    "which",
    "how",
    "does",
    "do",
    "can",
    "should",
    "would",
)

RULE_CLAUSE_PATTERNS = {
    "intent": r"intent|prospect|four signals|two.*signals",
    "mortgage": r"mortgage.*(?:bank|prospect)|bank.*mortgage",
    "income": r"net monthly income.*average|average.*(?:salary|business)",
    "obligations": r"(?:existing|monthly).*obligations.*(?:payment|active)",
    "affordability": r"debt.to.income|maximum loan.*(?:capacity|formula)",
    "salary": r"salary.*(?:history|12|twelve)|salaried.*(?:12|twelve)",
    "swing": r"self.employed.*(?:30|swing|differs|deviation)",
    "large_credit": r"large credit|credit.*(?:3 times|500000|5,00,000)",
    "gift": r"\bgift\b",
    "bureau": r"default|score band.*(?:D|E).*eligible",
    "rate": r"rate bands?|bands? 1.*2.*3",
    "order": r"no.offer.*refer|referral.*offer|incomplete evidence",
}
