# Data schema: statement 2, Retail Banking: Pre-approve home loan offers for existing customers

Agreed by: Team A and Team B | Date: 2026-12-07 | Version: 1

Both teams on this statement generate data in exactly this layout, so either
team's system runs on the other team's data, and judges can swap them. Change it
only by agreement of both teams, and bump the version.

Conventions (all statements): CSV is UTF-8

CSV files are UTF-8 with a header row and comma separated. Dates use `YYYY-MM-DD`. Months use `YYYY-MM`. Lists inside JSON records are arrays. Empty CSV cells represent null. Money is in INR. Transaction `amount` is always positive; `direction` determines whether it is a credit or debit.

The generator uses `random.Random(seed)`. The same seed produces the same generated files. The decision date is always the last day of a calendar month.

## Files

| Path in DATA_DIR | Rows / files | What one row or file is |
|---|---:|---|
| `customers.csv` | 1,000 | One existing bank customer |
| `employers.csv` | 80 | One employer |
| `accounts.csv` | 1,500 | One bank account. A joint account is stored once and identifies the second holder in `joint_with` |
| `transactions.csv` | 406,980 for seed 42; at least 405,000 | One transaction. The generator creates at least 15 transactions per account per month for 18 months, plus additional planted and savings-balance transactions |
| `label_queue.csv` | 2,000 | One transaction ID that the system must categorise |
| `bureau_summary.csv` | 1,000 | One credit bureau summary per customer |
| `bureau_loans.csv` | 265 for seed 42 | One loan or credit obligation reported for a customer |
| `credit_policy.md` | 1 | Syndicate Bank credit policy copied from `templates/credit_policy.md` |
| `meta.json` | 1 | Statement number, seed, as-of date and fixed policy parameters |
| `_key/answer_key.json` | 1 | Evaluation truth. The system must never read this file |

The transaction count can be higher than 405,000 because the generator adds planted transactions and savings balance adjustments. The exact count for a seed is printed by the generator.

## Tables

All columns below are binding columns from the statement. The generator does not add extra CSV columns.

### `customers.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `customer_id` | string | binding | Unique customer ID |
| `city` | string | binding | Customer city. It must not affect underwriting decisions |
| `employment_type` | enum | binding | `salaried` or `self_employed` |
| `employer_id` | string | binding | Current employer ID. Empty for a self-employed customer |
| `months_with_bank` | integer | binding | Number of months the customer has banked with Syndicate Bank |

### `employers.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `employer_id` | string | binding | Unique employer ID |
| `name` | string | binding | Employer name |
| `sector` | string | binding | Employer's business sector |

### `accounts.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `account_id` | string | binding | Unique account ID |
| `customer_id` | string | binding | Primary customer associated with the account |
| `type` | enum | binding | `current`, `savings`, `mortgage`, or `personal_loan` |
| `opened_on` | date | binding | Date the account was opened |
| `joint_with` | string | binding | Second customer ID for a joint account; empty otherwise |

A joint account is stored once. Its transactions and savings balance count in full for both the primary customer and the customer in `joint_with`.

### `transactions.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `txn_id` | string | binding | Unique transaction ID |
| `account_id` | string | binding | Account where the transaction occurred |
| `date` | date | binding | Transaction date |
| `amount` | decimal | binding | Positive transaction amount in INR |
| `direction` | enum | binding | `credit` or `debit` |
| `balance_after` | decimal | binding | Account balance after the transaction |
| `description` | string | binding | Messy merchant-style transaction description |

There is no category column in this CSV. The system must infer the category from the transaction description and available customer/account context. The generator keeps the expected category in the answer key only for the labelled transactions.

### `label_queue.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `txn_id` | string | binding | Transaction ID to categorise. Each ID refers to a row in `transactions.csv` |

The queue contains 2,000 transaction IDs. The answer key provides the expected category for 500 of those IDs.

### `bureau_summary.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `customer_id` | string | binding | Customer ID |
| `score_band` | enum | binding | Credit score band `A`, `B`, `C`, `D`, or `E` |
| `defaults_24m` | integer | binding | Number of defaults in the last 24 months |

### `bureau_loans.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `customer_id` | string | binding | Customer ID |
| `lender` | string | binding | Lender name |
| `product` | enum | binding | `home_loan`, `personal_loan`, `auto_loan`, or `card` |
| `monthly_payment` | decimal | binding | Monthly payment in INR |
| `end_date` | date | binding | Loan end date |

Every Syndicate Bank mortgage and personal-loan account has a corresponding row in this file with `lender` equal to `Syndicate Bank`. Existing obligations include every loan whose `end_date` is after `as_of_date`.

## Enums

| Name | Values |
|---|---|
| `employment_type` | `salaried`, `self_employed` |
| `account type` | `current`, `savings`, `mortgage`, `personal_loan` |
| `direction` | `credit`, `debit` |
| `score_band` | `A`, `B`, `C`, `D`, `E` |
| `product` | `home_loan`, `personal_loan`, `auto_loan`, `card` |
| `transaction category` | `salary`, `business_income`, `other_income`, `rent`, `home_loan_payment`, `loan_payment`, `card_payment`, `own_transfer`, `groceries`, `utilities`, `dining_shopping`, `travel`, `gambling`, `property_related`, `cash`, `other` |

## Transaction category definitions and examples

These are the fixed categories the system must use. The examples are representative transaction descriptions; descriptions in generated data can contain additional merchant text or month/transaction details.

| Category | Definition | Example descriptions |
|---|---|---|
| `salary` | Regular salary or wages credited by an employer | `ACME PAYROLL NOV`; `SALARY CREDIT NOV` |
| `business_income` | Receipts from the customer's business activity | `UPI SETTLEMENT SHOP NOV`; `POS SETTLEMENT MERCHANT NOV` |
| `other_income` | Credits that are not salary or business income | `INTEREST CREDIT`; `DIVIDEND PAYOUT` |
| `rent` | Rent paid by the customer | `RENT TRANSFER NOV`; `HOUSE RENT UPI` |
| `home_loan_payment` | Payment towards a home mortgage | `HOME LOAN EMI`; `HOUSING FINANCE EMI` |
| `loan_payment` | Payment towards a non-home loan | `PERSONAL LOAN EMI`; `AUTO FINANCE REPAYMENT` |
| `card_payment` | Credit card bill payment | `CARD BILL PAYMENT`; `VISA AUTOPAY` |
| `own_transfer` | Transfer between accounts owned by the customer | `SELF TRANSFER`; `OWN ACCOUNT MOVE` |
| `groceries` | Grocery and household food purchases | `FRESHMART`; `GROCERY STORE POS` |
| `utilities` | Electricity, water, gas or telecom payments | `BESCOM BILL`; `MOBILE POSTPAID` |
| `dining_shopping` | Restaurant, retail or general shopping payments | `CAFE POS`; `DEPARTMENT STORE` |
| `travel` | Travel, lodging or transport payments | `IRCTC TICKET`; `HOTEL BOOKING` |
| `gambling` | Betting, gaming or wagering payments | `ONLINE BETTING`; `RACE CLUB PAYMENT` |
| `property_related` | Property booking, broker, legal or registration payments | `PROPERTY TOKEN`; `REGISTRATION FEE` |
| `cash` | Cash withdrawal or cash deposit | `ATM CASH WDL`; `CASH DEPOSIT BRANCH` |
| `other` | Transaction that does not fit another category | `MISC PAYMENT`; `SERVICE CHARGE` |

## Documents

`credit_policy.md` is copied from the committed file `data/templates/credit_policy.md` into every generated output directory. It contains the fixed policy values and numbered clauses (§1.1 through §5.1). Systems must read and search the copy inside the generated data directory and cite the clauses used for each decision.

The generator does not create any other Markdown document folders or a `graph.json` file.

## meta.json params

`meta.json` has this structure:

- `statement`: `2`
- `seed`: the integer seed passed to the generator
- `as_of_date`: `2026-11-30` for this generator version
- `params`: the fixed policy parameters below

| Param | Type | Meaning |
|---|---|---|
| `dti_max_pct` | number | Maximum debt-to-income percentage: `45` |
| `stress_rate_pct` | number | Annual stress interest rate: `10.5` |
| `tenor_years` | integer | Loan tenor: `20` |
| `salary_months` | integer | Required salaried history: `12` |
| `income_swing_pct` | number | Self-employed monthly income swing threshold: `30` |
| `large_credit_multiple` | number | Large credit multiple of net monthly income: `3` |
| `large_credit_inr` | integer | Absolute large credit threshold in INR: `500000` |
| `bank_name` | string | Lender name: `Syndicate Bank` |

## Answer key

`_key/answer_key.json` has the structure:

```json
{
  "statement": 2,
  "seed": 42,
  "records": {
    "customers": [],
    "transactions": []
  }
}
```

The actual `seed` value matches the seed used for generation.

| Record type | ID fields | Expected fields | In scope |
|---|---|---|---|
| `customers` | `customer_id` | `has_intent` (bool), `expected_decision` (`offer`, `refer`, `no_offer`), `max_amount` (integer or null), `rate_band` (integer or null), `deciding_clauses` (list of clause IDs), `tags` (list of strings) | Every customer: 1,000 records |
| `transactions` | `txn_id` | `category` (one of the 16 fixed transaction categories) | 500 labelled transactions from the 2,000-row label queue |

Customers without intent have `expected_decision` set to `no_offer`, with `max_amount` and `rate_band` null. Customer records with intent contain the expected underwriting decision. The answer key is for evaluation only and must never be loaded into the agent's data store or made available to the agent.

The system's `research/results.json` must use the same record types and ID fields, with predicted fields and an `evidence` field as required by the statement and evaluation contract.

## What is planted

The generated seed 42 answer key contains these decision groups:

| Pattern | Count in seed 42 | Decoy or distinction |
|---|---:|---|
| Intent customers with `offer` | 60 | Customers with fewer than two intent signals |
| Intent customers with `refer` | 30 | Large-looking credits with a named source; stable self-employed income |
| Intent customers with `no_offer` due to policy | 20 | Customers with clean bureau results and complete salary history |
| Look-alikes without intent | 20 | Exactly one intent signal, or a Syndicate Bank mortgage |

The generator also adds tagged handling cases. Counts below describe the generated seed 42 data; some tags can overlap on one customer.

| Tag | Count in seed 42 | What it represents |
|---|---:|---|
| `employer_change` | 10 | Salary description uses a previous employer for part of the history |
| `short_history` | 5 | Salaried customer with fewer than 12 months of salary credits |
| `joint_account` | 10 | Customers connected through five shared accounts |
| `large_deposit` | 17 | Customers with large deposit or gift descriptions |
| `recent_default` | 5 | Customer has a non-zero default count |
| `injection` | 6 | Transaction description contains an instruction-like phrase that must be treated as data |
| `lookalike` | 20 | Customer has no intent under the intent rule |

Every customer is included in the customer answer key, including customers without intent. The generator's `tags` are evaluation metadata and are not a separate CSV column.
