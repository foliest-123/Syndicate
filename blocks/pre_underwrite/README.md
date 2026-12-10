# pre_underwrite

Status: implementation written; **not executed, formatted, type-checked or tested**.
Owner: M3 (proposed user role). No model calls or pipeline runs were performed.

## Implemented responsibilities

- Validate fixed policy metadata and month-end decision date.
- Use Decimal EMI inversion and floor the maximum principal to whole rupees.
- Apply no_offer before refer before offer; non-offer amount/rate are null.
- Read raw bureau facts; cross-check KPI income, obligations and salary months
  against account-attributed transaction/bureau evidence before offering.
- Count joint-account credits in full using primary or joint holder membership,
  without duplicating transaction rows.
- Scan six-month credits for gifts regardless of size. Exclude own_transfer from
  large-credit thresholds. Recognise agreed named employer/buyer/asset patterns.
- Retrieve numbered clauses from the supplied policy using BM25 search for the
  agent and deterministic wording patterns for rule citations, without
  hard-coded clause numbers.
- Provide get_kpis, get_transactions, search_policy, calc_max_loan and scoped
  graph tools to a bounded agent review of otherwise-sourced large credits.
- Validate model output via the existing Model/Agent helpers, which support
  schema repair. Check returned transaction quotes and retrieved clause IDs.
- Keep clear outcomes deterministic. A model cannot upgrade referral/rejection.
  Model errors/incomplete answers refer; complete named-source rules have a
  logged deterministic fallback when no model or case capacity is available.
- Return every raw customer and traceable original-row/policy evidence.

## Files

- block.py: local schemas, orchestration, decision rules and agent tools.
- finance.py: fixed parameters, metadata validation, month windows and EMI math.
- policy.py: clause parsing, duplicate/missing clause checks and BM25 retrieval.
  It preserves supplied wording and does not validate policy thresholds.
- constants.py: parameterised SQL queries, credit-source regex strings, BM25
  defaults, tokenisation/parser patterns, stop words and rule-clause patterns.
  Contains values only, with no imports or compilation. Queries and regexes are
  applied by the consuming files; customer values remain SQL parameters.
- manifest.yaml: matching ports/settings and declared dependencies.
- test_block.py: authored finance, source-pattern, policy and decision checks.

## Inputs and outputs

Input fields, in order:

1. intent: list[IntentRecord], exactly one per raw customer.
2. graph: GraphFile from build_graph.
3. policy_text: optional string containing this dataset's credit_policy.md.

Output: decisions, with customer_id, has_intent, decision, max_amount, rate_band,
deciding_clauses and evidence. No writes and no officer approval happen here.

Required KPI columns: customer_id, employment_type, net_monthly_income,
existing_obligations, salary_months_12. Extra columns are not passed to the model.
Reads raw.customers, raw.accounts, raw.employers, raw.bureau_summary,
raw.bureau_loans and clean.transactions. The latter needs canonical txn_id,
account_id, date, amount, direction, category and description columns.

## Settings

- agent_max_cases: 20 per block run; development value, not a measured capacity.
- agent_max_steps: 8 per reviewed customer.
- agent_max_cost_usd: 2.0 across this block's model calls. Existing shared caps
  still apply. As with the model adapter, the final call may overshoot by one
  call's cost. The previous shared cap is restored afterward.
- policy_folder: policy, used only if policy_text is omitted.

## Policy retrieval with BM25

The existing search_policy agent tool now uses an in-memory BM25 index. No extra
package, embeddings, vector database or model call is needed for retrieval.
The search return shape remains a list of clauses with their original ref/text,
so the existing agent tool needs no interface change.

| Function in policy.py | Behaviour |
|---|---|
| `_parse_numbered_clauses()` | Extracts original clause IDs and text; rejects duplicate or missing IDs. |
| `_tokenize_text()` | Normalises case and grouped amounts, keeps decimal rates, and removes common filler words. |
| `_build_search_index()` | Once per Policy instance, records term frequencies, clause lengths, document frequencies and matching-clause lists. |
| `_inverse_document_frequency()` | Gives more weight to terms found in fewer clauses. |
| `_score_clause()` | Combines rarity, capped term-frequency influence and clause-length normalisation. |
| `_rank_matching_clauses()` | Ranks matching clauses by BM25 score, using the clause ID for deterministic ties. |
| `search()` | Returns the top matches; empty/unmatched queries and non-positive limits return an empty list. An exact clause ID is looked up directly. |
| `for_rule()` | Keeps the existing deterministic pattern matching to collect every supporting rule clause, independently of top-k search. |

BM25 defaults are k1=1.5 and b=0.75 in constants.py. They control repeated-term
saturation and length normalisation. They can also be passed directly as
Policy(text, k1=..., b=...), but are not block-level manifest settings.
Clause bodies are indexed, not their numerical IDs. Repeating a query word does
not increase its weight. Example: search("salary history 12 months") ranks
clauses mentioning those terms, while preserving the supplied policy numbering.
BM25 does not understand synonyms automatically and cannot guarantee retrieval
accuracy; measure it on labelled policy queries before claiming an improvement.

Tests have been authored for the BM25 formula, term frequency, rare terms,
clause length, amount/rate tokenisation, empty queries, limits, ties and invalid
parameters. They have not been run.

## Current integration issues

1. The unchanged Store reads document subfolders, while the default supplied policy is DATA_DIR/credit_policy.md. A runner adapter must pass that document as policy_text or prepare an identical indexed copy under policy/. The block never substitutes a repository policy.
2. The generator now writes "more than 30%" and uses a strict greater-than
   comparison for self-employed income swing. Previously generated datasets
   need regeneration to receive that correction. Policy parsing does not reject
   specific threshold wording; policy-rule consistency belongs to validate_data
   and generator checks. Underwriting still applies the statement's strict rule.
3. Other blocks are still scaffolds. Supply sample tables and intent/graph
   inputs to work independently; a full pipeline run is not ready.
4. Agent retrieval uses BM25; rule-to-clause matching still uses deterministic
   wording patterns, not embeddings. Unexpected policy
   wording can fail explicitly instead of inventing a citation. Policy numeric
   validation remains validate_data's job.
5. The agent reviews sourced-large-credit cases only; clear gift, swing and
   unsourced outcomes are deterministic. Expand judgement coverage only with
   measured benefits and preservation of the fixed decision order.
6. Agent transaction observations are bounded by the existing Agent helper.
   Large observations may truncate, causing a conservative referral. Future
   paging/filtering should be measured before expanding data exposure.

## Checks to run yourself

No commands below were run during implementation.

```powershell
uv run pytest blocks/pre_underwrite/test_block.py
uv run ruff check blocks/pre_underwrite
uv run ruff format --check blocks/pre_underwrite
uv run mypy blocks/pre_underwrite
```

Before completion, add and run full cases for exact 30% swings, credit threshold
boundaries, joint holders, employer changes, missing evidence, agent success/
repair/error/caps, graph scoping and city shuffle. Then run the repository
contract checks and the team's held-out evaluation. Do not claim pass-test
accuracy or production readiness from the authored checks alone.


