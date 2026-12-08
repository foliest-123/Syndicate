# policy_guard

Status: **implemented**. Owner: Ajay. Independent of `pre_underwrite` (imports none of it).

Re-checks every decision against the credit policy from the raw data, and only ever
moves a decision down: `offer -> refer -> no_offer`. Its output is `results.json`
`customers`.

## Inputs and outputs

- In: `decisions: list[DecisionRecord]` (the shape in `pre_underwrite`).
- Out: `decisions` (one per row of `customers.csv`), `changes` (what moved and why),
  `policy_checked`, `summary`.

## What it reads, and what happens when something is missing

| Needs | If missing |
|---|---|
| `raw.customers`, `raw.accounts`, `raw.employers`, `raw.transactions`, `raw.bureau_summary`, `raw.bureau_loans` | run fails (bad data folder) |
| `clean.transactions` with `txn_id, category` (from `categorise_transactions`) | income, salary, rent, property and credit rules can't be checked: every offer becomes `refer`; proven no-offers (default, score D/E, bank mortgage) still apply |
| `meta.json` `as_of_date` and the 8 `params` | every offer becomes `refer` |
| credit policy: `documents:<policy_folder>` (default `policy/`) or a `clean.policy_clauses` table (`clause_id, text`) | `policy_checked=false`; cited clauses are kept as given and not verified |

**Known gap:** the data folder has `credit_policy.md` at the root, which
`contract/store.py` does not load, so today `policy_checked` is false. Waiting on the
mentor (starter fix, or SCHEMA C2: `DATA_DIR/policy/credit_policy.md`). When it lands,
set `policy_folder` or have a block write `clean.policy_clauses`; no code change.

## Rules it applies (statement wording, thresholds from `meta.json`)

1. **No intent** (fewer than 2 signals, or a mortgage at the Bank, joint included) → `no_offer`.
2. **No offer:** `defaults_24m > 0`, score D/E, a salaried customer missing salary in any of the last 12 months, max loan ≤ 0.
3. **Refer:** self-employed month **more than** 30% off NMI (exactly 30% is not), a credit over min(3×NMI, 5,00,000) without a named source (S1–S3 in SCHEMA §5), any `GIFT` credit, in the last 6 months.
4. **Offer terms:** rate band must match the score band; `max_amount` within `amount_tolerance_pct` (0.5%) of the guard's own maximum loan. Otherwise `refer`.
5. A fact it can't verify turns an offer into `refer`. Never upgrades.

Also: one record per customer (missing ones added, never as an offer; unknown ids
dropped; duplicates keep the more cautious one), clause refs cleaned to `§n.m` and
checked against the policy, `max_amount`/`rate_band` null unless `offer`.

Clauses for a changed decision are found by keywords in whichever policy the data
folder holds (each team numbers its own), e.g. the bureau rule is the clause with
"default" and "D or E".

## Checked

- `test_block.py`: 28 behaviour tests on hand-built customers, with a policy numbered differently from ours.
- On `make data` seed 42, with the true categories and every customer sent in as an offer, the guard matched the answer key for 1000/1000 customers (130/130 planted) and kept 0 wrong offers, in about 0.25 s.
