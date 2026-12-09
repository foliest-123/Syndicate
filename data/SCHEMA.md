# data/SCHEMA.md: Statement 2 (Retail Banking), agreed layout

Both Retail Banking teams commit this exact file as `data/SCHEMA.md`. The judges score with it. It covers only what the statement leaves open, plus the category definitions the statement asks for. Anything the statement fixes (files, columns, value lists, policy values, the intent rule, the decision order, answer key fields, pass test) still applies and cannot be changed here. Where this file and the statement disagree, the statement wins.

Version 1\. The file is binding as written. Both teams may switch a "Choice made for you" (last sections) to its listed alternative together, by Tuesday 8 Dec, 12:00. After that it is frozen.

---

## 1\. General formats

- CSV: UTF-8, header row, comma-separated, text containing commas or double quotes in double quotes, with a double quote inside written twice (standard CSV quoting).  
- Dates `YYYY-MM-DD`. Months `YYYY-MM`. Lists inside a cell are pipe-separated. Booleans `true` / `false`. Empty cell \= no value.  
- Money is in INR, no currency symbol, no digit grouping, two decimal places in every CSV (`500000.00`). Values derived from it (net monthly income, obligations) are computed unrounded.  
- `meta.json`: `{"statement": 2, "seed": n, "as_of_date": "YYYY-MM-DD", "params": {...}}`. `params` holds exactly the eight keys the statement names, with its values. `bank_name` is a string taken from the bank pool in section 3, picked by the seed. Nothing else goes in `params`.  
- `as_of_date` is any month end the generator picks from the seed.  
- **History window:** the 18 calendar months ending with the month of `as_of_date`. For `as_of_date` \= 2026-11-30, transactions run from 2025-06-01 to 2026-11-30.  
- No extra columns in any file.

## 2\. Ids

| Entity | Format | Example |
| :---- | :---- | :---- |
| Customer | `CU` \+ 4 digits | `CU0001` |
| Employer | `EM` \+ 3 digits | `EM014` |
| Account | `AC` \+ 5 digits | `AC00418` |
| Transaction | `TX` \+ 8 digits | `TX00031877` |
| Policy clause | `§n.m`, as numbered in that data folder's `credit_policy.md` | `§3.2` |

Transaction ids rise with time within each account: sorting an account's rows by `(date, txn_id)` gives the order in which `balance_after` was computed.

## 3\. Value lists

The statement fixes `employment_type`, account `type`, `direction`, `score_band`, `product` and the 16 transaction categories. This section adds only the lists it leaves open. Every name below is invented, except the cities.

- **Cities (10):** Mumbai, Delhi, Bengaluru, Chennai, Hyderabad, Pune, Kolkata, Ahmedabad, Jaipur, Kochi. City names are the only real places in the data.  
- **Employer sectors (10):** `it_services`, `manufacturing`, `retail`, `healthcare`, `education`, `logistics`, `financial_services`, `public_sector`, `hospitality`, `construction`.  
- **Employer names:** invented, one coined word plus a sector word plus `Pvt Ltd` or `Ltd`, for example `Kestrelworks Technologies Pvt Ltd`, `Bluefinch Logistics Ltd`, `Orbitlane Packaging Pvt Ltd`. The part before the suffix (the *short name*) is unique across `employers.csv`. Descriptions match it ignoring case. Every salary description contains its employer's short name, and no other description contains any employer's short name.  
- **Bank pool, for `bank_name` (5):** Vellora Bank, Ashvale Bank, Northmere Bank, Cobaltreach Cooperative Bank, Palmgrove Bank.  
- **Other lenders, for `bureau_loans.lender` (5, plus the four banks not chosen as `bank_name`):** Coralstone Housing Finance, Hollowcrest Home Finance, Quillon Credit, Ferncastle Finance, Amberleaf Auto Finance.  
- **People named in descriptions** (landlords, buyers, payees) appear as a first name and one initial, e.g. `RAJESH K`. No surnames, so nothing hints at religion, caste or community.

## 4\. Files: agreed details per column

**customers.csv**

- `employer_id` is empty for self\_employed customers and filled for every salaried one.  
- `months_with_bank` is a whole number: calendar months from the customer's earliest `opened_on` (across accounts they hold or are joint on) to `as_of_date`.

**employers.csv**

- Every `employer_id` used in `customers.csv`, and every employer named in a salary description, has a row.

**accounts.csv**

- `customer_id` is the first holder. `joint_with`, when filled, is the second holder: another customer in `customers.csv`, never the same one. A joint account appears once.  
- Every customer holds at least one current or savings account, alone or jointly.  
- `opened_on` is on or before the account's first transaction.  
- Mortgage and personal\_loan accounts carry no rows in `transactions.csv`. Their instalments show as debits on a current or savings account the holder holds, alone or jointly. The statement's "about 15 per account per month" applies to current and savings accounts.

**transactions.csv**

- `amount` and `balance_after` have two decimals. `balance_after` is never negative and equals the previous row's `balance_after` plus or minus `amount`, in `(date, txn_id)` order.  
- `description` rules are in section 5\.  
- Every own\_transfer has both legs: a debit on one account and a credit of the same amount on the other, same date.  
- Salaried customers get one salary credit in each month they are paid, dated the 1st to the 28th, plus occasional bonus credits from the same employer. Salaried customers get no business\_income credits. Self-employed customers get no salary credits.

**label\_queue.csv**

- One column, `txn_id`. 2,000 distinct ids, all in `transactions.csv`, at least 40 per category.

**bureau\_summary.csv**

- One row for every customer. `defaults_24m` is a whole number, 0 or more.

**bureau\_loans.csv**

- `monthly_payment` \> 0, two decimals.  
- A mortgage account at this bank has `product` home\_loan; a personal\_loan account has `product` personal\_loan. Every `bank_name` row with one of these products matches such an account.  
- A joint mortgage or personal\_loan account at this bank has a row for each of its two holders.  
- Every mortgage account at this bank has an `end_date` at least 24 months after `as_of_date`.  
- A `card` row's `end_date` is the card's expiry, always at least 24 months after `as_of_date`.  
- No two rows share `customer_id`, `lender`, `product` and `end_date`; together they are the row id (section 9).  
- Each active home\_loan, personal\_loan or auto\_loan row has a matching monthly debit of the same amount on a current or savings account the customer holds, alone or jointly (home\_loan\_payment or loan\_payment), in every history month in which it was active. A joint loan's two rows share one debit.

**credit\_policy.md**

- At the root of the data folder: `DATA_DIR/credit_policy.md`. Format in section 6\.

## 5\. Transaction descriptions and categories

**Description format**

- Upper-case letters, digits, spaces and `/ - . : , &`. At most 100 characters.  
- Usually a channel prefix (`UPI`, `NEFT`, `IMPS`, `RTGS`, `ACH`, `NACH`, `POS`, `ATM WDL`, `CASH DEP`, `BIL`, `SI`, `TRF`, `INT.PD`), then payee or payer and a reference, separated by `/`.  
- The generator draws each description from a per-category template pool in `data/templates/`. No template appears in two categories' pools. A transaction's category can be told from its description and direction, plus `employers.csv` for salary and `accounts.csv` for own\_transfer.  
- Merchant, payer and employer names are invented. The word `SALE` appears only in the named-source patterns below; the word `GIFT` only in gift credits.  
- The `injection` case is the one exception to the character rule (it may use any printable ASCII). Its instruction text is added to an ordinary description and does not change the category, amount or anything else.

**Categories: definitions and examples**

Direction column: which directions the category can have.

| Category | Direction | Definition | Example 1 | Example 2 |
| :---- | :---- | :---- | :---- | :---- |
| salary | credit | Pay from the customer's employer, named in `employers.csv`, including bonuses that employer pays. | `NEFT/SAL NOV26/KESTRELWORKS TECHNOLOGIES` | `ACH/SALARY OCT/BLUEFINCH LOGISTICS LTD` |
| business\_income | credit | Money a self-employed customer earns from trade: client invoices, shop takings, card or UPI collections settled to the account. | `NEFT/INV-2231/VELMORA TRADERS` | `POS SETTLEMENT/MID 448120/TEALBROOK GARMENTS` |
| other\_income | credit | Any other money received from outside the customer: interest, dividends, refunds, cashback, rent received, insurance claims, gifts, money from other people, sale proceeds. | `INT.PD:SB:01-07-26 TO 30-09-26` | `ACH/DIVIDEND/QUARTZFIELD INDUSTRIES LTD` |
| rent | debit | Rent for the home the customer lives in, paid to a landlord or a rent-payment service. | `UPI/HOUSE RENT OCT/RAJESH K/XXXX4410` | `RENTORA PAY/FLAT 302 RENT/NOV26` |
| home\_loan\_payment | debit | An instalment on a home loan, at this bank or another lender. | `ACH/EMI/HL0042871/CORALSTONE HOUSING FIN` | `SI/HOME LOAN EMI/AC03312` |
| loan\_payment | debit | An instalment on a personal loan or auto loan. | `ACH/EMI/PL778102/QUILLON CREDIT` | `NACH/AUTO LOAN EMI/AMBERLEAF AUTO FIN` |
| card\_payment | debit | Paying a credit card bill. | `BIL/CREDIT CARD/XXXX XXXX XXXX 4417` | `NEFT/CC PAYMENT/FERNCASTLE CARD 0921` |
| own\_transfer | both | Money moved between two current or savings accounts at this bank that share at least one holder (each leg). The description names the other account. | `IMPS/SELF/TO AC00418` | `TRF/SELF/FROM AC00417` |
| groceries | debit | Food and household supplies from supermarkets, grocers and grocery-delivery apps. | `POS 4417/GROVIA MART/MUMBAI` | `UPI/DAILYNEST GROCERY/ORDER 55120` |
| utilities | debit | Electricity, water, gas, phone, internet, DTH and housing-society maintenance. | `BIL/CITYLUME ELECTRICITY/CA 30019921` | `UPI/WIREMOSS FIBRE/BROADBAND OCT` |
| dining\_shopping | debit | Restaurants, food delivery, clothes, electronics and other retail purchases. | `POS 4417/PEPPERWICK CAFE` | `UPI/URBANTHREAD FASHIONS/ORD 9921` |
| travel | debit | Flights, trains, buses, cabs, fuel, hotels and travel agents. | `POS/JETSTRIDE AIR/PNR K7QX2M` | `UPI/ROADLY CABS/TRIP 88213` |
| gambling | both | Betting, casino, lottery and paid fantasy-gaming sites: money paid in, and winnings paid out. | `UPI/LUCKYPITCH BETS/WALLET TOPUP` | `IMPS/REELQUAY GAMING/WITHDRAWAL CR` |
| property\_related | debit | Payments towards buying a home: a developer's booking or token amount, stamp duty, registration, and a buyer's legal, valuation or brokerage fees. Not rent, a loan instalment or society maintenance. | `RTGS/LUMENVALE HEIGHTS DEVELOPERS/BOOKING AMT TWR B` | `BIL/STAMP DUTY/SUB REGISTRAR OFFICE 12` |
| cash | both | Cash taken out at an ATM or branch, or cash paid in. | `ATM WDL/ATM ID S1C04512/BENGALURU` | `CASH DEP/BRANCH 0412/SELF` |
| other | debit | Any other payment: insurance premiums, school and college fees, medical bills, wallet top-ups, bank charges, transfers to other people. | `ACH/INS PREMIUM/SHIELDWELL LIFE INSURANCE` | `UPI/P2P/ANIL M/XXXX7731` |

**Large credits: how a description names its source (closed list)**

The statement's large-credit rule exempts a credit whose description names an employer, a buyer or an asset sold, and always refers a gift. Both generators write these only in the forms below, and both systems must recognise at least these.

| Id | Meaning | Pattern | Example | Category |
| :---- | :---- | :---- | :---- | :---- |
| S1 | Employer | Contains an employer's short name from `employers.csv` | `NEFT/ANNUAL BONUS/KESTRELWORKS TECHNOLOGIES` | salary |
| S2 | Buyer | Contains `SALE` and `BUYER` followed by a person's name | `RTGS/SALE CONSIDERATION/BUYER MEENA R/FLAT 7B` | other\_income |
| S3 | Asset sold | Contains `SALE OF` followed by one of `FLAT`, `PLOT`, `HOUSE`, `CAR`, `GOLD`, `SHARES`, `MUTUAL FUND UNITS` | `NEFT/SALE OF SHARES/QUARTZFIELD SECURITIES` | other\_income |
| G | Gift | Contains the word `GIFT`; never also matches S1 to S3 | `IMPS/GIFT FROM MAMA/REF 773019` | other\_income |
| U | No source | None of the above, and no person's or company's name at all: a reference number or a cash deposit only | `RTGS/CR/UTR 0091827364`, `CASH DEP/BRANCH 0412/SELF` | other\_income or cash |

## 6\. Credit policy document format

Each team writes its own `data/templates/credit_policy.md` once (statement). Wording and numbering are free; the structure is not.

- First line: a level-1 heading, `# Home loan credit policy`.  
- Sections are level-2 headings, `## n. Title`. Each clause is its own paragraph starting with its ref and a space: `§3.2 Debt-to-income may not exceed 45% ...`. Refs are `§n.m` only (no deeper levels), unique in the file.  
- The policy calls the lender "the Bank" and never names it, because `bank_name` changes with the seed. `meta.json` gives the name.  
- Fixed values are written in digits, as the statement gives them: `45%`, `10.5%`, `20 years`, `12 months`, `30%`, `3 times`, `INR 5,00,000`.  
- Each rule below has its own clause or clauses, and no clause states two of them:  
  1. the intent rule (its four signals may be one clause each)  
  2. net monthly income  
  3. existing obligations  
  4. debt-to-income, stress rate, tenor and the maximum loan formula  
  5. salary history for salaried applicants  
  6. income swing for self-employed applicants  
  7. large credits and named sources  
  8. gifts  
  9. defaults and score band (no offer)  
  10. rate bands  
  11. the order of application  
- The policy states no rule beyond the statement's. Clauses that only explain (purpose, definitions, the referral process) are allowed but change no decision.  
- Systems must not assume the other team's numbering; they read the copy in the data folder.

## 7\. How the key decision is made where the statement is silent

The statement fixes the signals, the rules, the formula and the order. These points it leaves open are settled as follows. The generator's margins (section 8\) keep planted cases clear of every threshold, so these mostly matter for systems reading the other team's data.

- **A customer's transactions** are those on every account where they are `customer_id` or `joint_with`.  
- **Same-day order:** the last `balance_after` on or before a month end is the row with the latest `(date, txn_id)`. An account with no row on or before that month end adds 0\.  
- **"Rose":** strictly higher than the previous month end.  
- **"The balance 12 months earlier":** the month end 12 calendar months before `as_of_date` (2025-11-30 for 2026-11-30).  
- **"No later than 12 months after `as_of_date`":** on or before the same-numbered month end 12 months on (2027-11-30 for 2026-11-30).  
- **Net monthly income:** the six monthly totals divided by 6\. A month with no such credit counts as 0\.  
- **Rent in a month:** the total of debits categorised rent dated in that calendar month.  
- **Salary in a month:** at least one credit categorised salary dated in that calendar month.  
- **Income swing:** each of the last 6 monthly totals is compared with net monthly income; a month with no income is 100% below.  
- **Large-credit threshold:** a credit is large if it is over 3 times net monthly income or over 500000.00, whichever is lower. Every category counts except own\_transfer.  
- **Within a stage:** if several rules fire at the stage where evaluation stops, all of them are listed in `deciding_clauses`.  
- **What each decision cites** (the key, by the generator's own numbering; not scored against the system's):  
  - no intent: the intent clause(s), and the mortgage condition if that is why  
  - no\_offer with intent: the no-offer clause(s) that fire  
  - refer: the refer clause(s) that fire  
  - offer: the income, obligations, debt-to-income and rate band clauses, plus salary history for a salaried applicant  
- **`max_amount` and `rate_band`** are null unless the decision is offer.

## 8\. Planted cases: what the generator guarantees

Sizes and planted counts are the statement's. Below, NMI is net monthly income and T is the large-credit threshold, both computed with the generator's own categories.

**Groups and tags.** The key's `tags` carry exactly one group tag on each of the 130 planted customers and none on anyone else:

| Group tag | Count | Notes |
| :---- | :---- | :---- |
| `planted_offer` | 60 | at least 15 per rate band; at least 15 self-employed |
| `planted_refer` | 30 | at least 12 `income_swing`, at least 12 `unsourced_credit`, 3 to 5 `gift` |
| `planted_no_offer` | 20 | at least 5 `recent_default`, 4 `low_score`, 5 `short_history`, 3 `zero_max_loan`; at least 3 also fire a refer rule, to test the order |
| `lookalike_one_signal` | at least 8 | exactly one signal, no mortgage with this bank |
| `lookalike_mortgage` | at least 8 | two or more signals and a mortgage account with this bank |

The two look-alike groups total 20\.

Other tags, on every customer where they apply:

- Signal tags: `sig_savings`, `sig_rent`, `sig_loan_ending`, `sig_property`.  
- Reason tags, on customers with intent, every rule that fires (not only the first): `income_swing`, `unsourced_credit`, `gift`, `recent_default`, `low_score`, `short_history`, `zero_max_loan`.  
- Case tags, at least: `employer_change` 8 (5 of them `planted_offer`), `joint_account` 10 customers among the 130, `large_deposit` 15 (at least 5 sourced S1 to S3 in `planted_offer`), `injection` 5\. `short_history` and `recent_default` are counted above.

**Signals.** Each of the four signals holds for at least 20 of the 110 customers with intent. Every customer outside the 130 has at most one signal. The margins:

| Rule | When planted to hold | When it must not hold |
| :---- | :---- | :---- |
| Savings | rose in at least 10 of 12 months, and growth at least 7.5 x NMI | rose in at most 7 months, or growth at most 4.5 x NMI |
| Rent | rent at least 0.32 x NMI in each of the 12 months | rent below 0.18 x NMI in at least 2 of the 12 months, or no rent |
| Loan ending | `end_date` in the 2nd to 10th calendar month after `as_of_date` | other-lender home loans end at least 16 months after `as_of_date`, or at least 3 months before it |
| Property | at least 3 property\_related payments in the last 6 months | none in the last 8 months |

**Policy rules**, for customers with intent:

| Rule | When planted to fire | When it must not fire |
| :---- | :---- | :---- |
| Salary history (salaried) | salary missing in at least 3 of the last 12 months | salary in every one of the 18 history months (a change of employer leaves no gap) |
| Income swing | at least one of the last 6 months at least 45% off NMI | every one of the last 6 months within 18% of NMI |
| Large credit, no source | one credit of at least 1.3 x T, pattern U | every credit in the last 6 months, apart from own\_transfer and S1 to S3, at most 0.75 x T |
| Large credit, sourced | never fires: a credit of at least 1.3 x T with pattern S1, S2 or S3 (`large_deposit`) |  |
| Gift | one G credit of at least 1.3 x T in the last 6 months, so it is also a large deposit without a named source; no G credit is ever older than 6 months, for anyone | no G credit at all |
| Maximum loan | obligations at least 0.50 x NMI (`zero_max_loan`) | obligations at most 0.35 x NMI, and `max_amount` at least 5,00,000 |
| Bureau | `defaults_24m` at least 1, or `score_band` D or E | `defaults_24m` 0 and `score_band` A, B or C |

**Complete evidence.** Every account of a planted customer was opened before the history window starts. Every planted customer has a `bureau_summary` row and complete `bureau_loans` rows. The transactions that decide a planted customer's signals and rules come from the plain template pool, never the injection pool.

**Joint accounts** count for both holders when the generator computes the key, so the joint holder of a planted customer also gets the right key entry.

**Labelled transactions.** The 500 labelled ids include at least 20 per category and at least 3 injection descriptions.

**Self-check.** `make data` recomputes every customer's `has_intent`, decision, `max_amount` and `rate_band` from the CSVs with the generator's categories, checks every count, tag and margin in this section, checks that `credit_policy.md` states every fixed value and that every key `deciding_clauses` entry exists in it, and fails if anything is off. It runs in under 10 minutes.

## 9\. System output conventions (results.json)

- **customers:** one record per row of `customers.csv`.

  - `has_intent` boolean; `decision` is `offer`, `refer` or `no_offer`  
  - `max_amount` a whole number of rupees, or null; `rate_band` 1, 2 or 3, or null  
  - `deciding_clauses` a list of refs exactly as written in that data folder's `credit_policy.md`, e.g. `["§3.2", "§5.1"]`, with no file name  
- **transactions:** one record per `label_queue.csv` id; `category` is one of the 16\.

- **Evidence ids:**

| Source | id |
| :---- | :---- |
| `credit_policy.md` | the clause ref, e.g. `§3.2` |
| `customers.csv` | `customer_id` |
| `employers.csv` | `employer_id` |
| `accounts.csv` | `account_id` |
| `transactions.csv` | `txn_id` |
| `label_queue.csv` | `txn_id` |
| `bureau_summary.csv` | `customer_id` |
| `bureau_loans.csv` | `customer_id|lender|product|end_date`, e.g. `CU0042|Quillon Credit|personal_loan|2027-03-31` |
| `meta.json` | the param name, e.g. `dti_max_pct` |

  A computed value (net monthly income, a month's savings balance) is cited through the rows it comes from. `quote` is the description for a transaction and the clause text for a policy clause.

## 10\. Hand-labelled set

100 of the 500 labelled transactions, at least 5 per category and at least 2 injection descriptions. The labeller sees the `transactions.csv` row, `accounts.csv` and `employers.csv`, never the key. File: `research/hand_labels.csv` with `txn_id, human_category, generator_category, agree, cause`.

## 11\. Choices made for you

The statement can be read more than one way on the points below, so this file picks one: the **Default**. Build to the default.

- To switch a choice to its **Alternative**, both teams on this statement must agree. Write the change into this file, in every section it touches, raise the version number, and both teams commit the same file by **Tuesday 8 Dec, 12:00**. Tell your mentor.  
- If the two teams don't both agree, the default stays.  
- Only the listed alternative can be chosen. For anything else, ask your mentor.  
- A statement with only one team: that team may switch on its own, and writes the change here by the same deadline.  
- After the deadline this file is frozen, and the judges score with it.

**C1. Gifts inside the 30 refers**

- Default: 3 to 5 of the 30 planted refers are gifts of at least 1.3 x T, so each is also a large deposit without a named source.  
- Alternative: no planted gifts.

**C2. Where the policy lives**

- Default: `DATA_DIR/credit_policy.md`.  
- Alternative: `DATA_DIR/policy/credit_policy.md`.

**C3. Loan accounts**

- Default: carry no transactions; instalments show on the holder's current or savings account.  
- Alternative: loan accounts carry their own repayment rows.

**C4. Own transfers across joint accounts**

- Default: a transfer between two accounts sharing at least one holder is own\_transfer for both holders.  
- Alternative: only when both accounts have exactly the same holders.

**C5. Amounts for refer and no\_offer**

- Default: `max_amount` and `rate_band` are null for every refer and no\_offer.  
- Alternative: refer cases carry the computed amount and band for the officer.

## 12\. Sign-off

| Role | Name | Date |
| :---- | :---- | :---- |
| Retail Banking team A |  |  |
| Retail Banking team B |  |  |
| Mentor (told of any change) |  |  |

&nbsp;