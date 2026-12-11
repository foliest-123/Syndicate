# policy_guard

Status: implemented. Owner: Ajay.
This documentation update reviewed the source only; no tests or pipeline runs were performed.

## Goal of the module

Independently re-check pre-underwriting decisions before they reach the credit
officer. The guard recomputes policy facts rather than trusting the upstream
result. It may keep or downgrade a decision, but never upgrade one.

## Implemented responsibilities

- Recompute intent signals, joint-account mortgage exclusion, income, obligations,
  stressed maximum loan, bureau checks, salary history, income swing and credit-source findings.
- Preserve the order of proven no-offer conditions before referral conditions.
- Downgrade offers with unverified facts or mismatched amount/rate terms.
- Remove unknown customer IDs and keep the more cautious duplicate decision.
- Attempt to fill missing customer decisions with `no_offer` or `refer`, never `offer`.
- Clean clause references and check them against readable supplied policy clauses.
- Clear amount and rate fields on non-offer decisions and attach explanatory evidence.
- Log outcomes and return change records. Make no model calls and write no tables or files.

## Files

| File | Behaviour |
| --- | --- |
| `block.py` | Contains local record/settings schemas, rule constants, source patterns, policy loading, metadata parsing, raw-fact collection, financial calculations and per-customer guard decisions. It does not import the `pre_underwrite` implementation. |
| `manifest.yaml` | Declares decision ports, required data, tolerance/policy-folder settings, no writes and no approval requirement. |
| `test_block.py` | Contains checks for rejection/referral rules, exact 30% swings, amount tolerance, no upgrades, coverage, duplicates, policy citations, missing facts, instruction-like descriptions and city independence. |

There is no separate constants or helper module in this block's current folder.

## Inputs and outputs

Input: `decisions: list[DecisionRecord]`, normally from `pre_underwrite`.
Each record contains `customer_id`, `has_intent`, `decision`, `max_amount`,
`rate_band`, `deciding_clauses` and `evidence`. Evidence contains `source`, `id` and `quote`.

| Output | Behaviour |
| --- | --- |
| `decisions` | Guarded customer decisions. The runner can export these as `results.customers`. The block itself does not write `results.json`. |
| `changes` | Records decisions changed, added or dropped, with `customer_id`, `from_decision`, `to_decision` and reasons. Null means a record was absent or dropped. |
| `policy_checked` | Whether policy clauses were readable for citation checks; not a blanket claim that every customer passed policy. |
| `summary` | Human-readable counts and guard changes. |

Reads `raw.customers`, `raw.accounts`, `raw.employers`, `raw.transactions`,
`raw.bureau_summary` and `raw.bureau_loans`. It uses `clean.transactions`
(`txn_id`, `category`) to interpret the original transactions, and reads
`as_of_date` plus the eight agreed policy parameters from store metadata.
Policy text comes from the configured document folder, with fallback to
`clean.policy_clauses` (`clause_id`, `text`). It does not depend on `kpi.customer`
for its independent recomputation.

Example: an upstream offer for `CU0001` with a proven bureau default becomes
`no_offer`. Its amount and rate become null; `changes` records
`from_decision="offer"`, `to_decision="no_offer"` and reason `bureau`, with
supporting bureau/policy evidence on the returned decision.

## Settings

| Setting | Default | Behaviour |
| --- | --- | --- |
| `amount_tolerance_pct` | `0.5` | Maximum allowed percentage difference between offered principal and the guard's recomputed principal. Accepted range: 0–5. This does not change the policy DTI threshold. |
| `policy_folder` | `policy` | Dataset document folder read through `ctx.store.documents()`. |

## Decision rules

1. Proven lack of intent, a bank mortgage, bureau defaults/score D or E,
   incomplete salaried history or a zero maximum loan can produce `no_offer`.
2. Self-employed income swings strictly greater than 30%, unsourced credits
   above the configured large-credit threshold, and gifts produce referral findings.
3. Unverified facts, invalid terms, amount differences beyond tolerance or a
   rate band inconsistent with the bureau band turn an offer into `refer`.
4. Existing `no_offer` decisions stay `no_offer`; referrals never become offers.

Named credit sources are checked with schema patterns. Instruction-like suffixes
are stripped before matching so appended instructions cannot supply a source.
Policy clauses are located with weighted keywords, not assumed clause numbers,
BM25 retrieval or a model.

## Current integration considerations

- Normally connect `pre_underwrite.decisions` to this block, then pass the
  guarded decisions to `approval_gate`.
- Missing raw dependencies can fail the run. Missing categorisation or unusable
  metadata prevents full verification and makes offers refer; independently
  proven no-offer conditions still take priority when facts are available.
- If policy text is unavailable, `policy_checked=false`; upstream clause IDs
  may be retained without verification. This flag alone does not force a downgrade.
- A missing upstream customer is left out if no supporting clause can be found.
  Therefore full customer coverage depends on readable policy and valid inputs;
  it is not guaranteed in every degraded-input case.
- `changes` is not a complete event log: duplicate handling and clause-only
  repairs may appear in context decisions without a separate change entry.
- Supply this dataset's policy under the configured document folder (normally
  `DATA_DIR/policy/credit_policy.md`) or as `clean.policy_clauses`.

## Checks to run yourself

These commands were not run during this documentation update. Existing test
files and earlier README reports are not new verification results.

```powershell
uv run pytest blocks/policy_guard/test_block.py
uv run ruff check blocks/policy_guard
uv run ruff format --check blocks/policy_guard
uv run mypy blocks/policy_guard
```
