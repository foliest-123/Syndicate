# approval_gate

Status: implemented. Owner: Ajay.
This documentation update reviewed the source only; no tests or pipeline runs were performed.

## Goal of the module

Prepare the material a credit officer reviews: an offer batch and explanation
packs for referred customers. Despite its name, this block does not approve
anything. Human approval is a separate runner step.

## Implemented responsibilities

- Convert valid guarded offers into batch records with `approved=false`.
- Stamp every batched offer with a version of its exact decision terms.
- Build a referral pack containing policy text, evidence, flagged transactions,
  customer KPIs and supplied graph context where available.
- Identify missing review context in `open_issues` rather than inventing facts.
- Exclude duplicate customer records and offers without positive amounts or rate bands.
- Produce a readable batch summary. Make no model calls and write no tables or files.

## Files

| File | Behaviour |
| --- | --- |
| `block.py` | Defines decision, offer and explanation-pack schemas; versions offer terms; builds batches and packs; loads optional policy/KPIs; indexes graph context; and formats the officer summary. Constants and helpers currently live in this file. |
| `manifest.yaml` | Declares required decisions, optional graph, batch/pack outputs and settings. `needs_approval=false` because preparing review material is not granting approval. |
| `test_block.py` | Contains checks for unapproved batches, stable/change-sensitive versions, referral evidence, invalid terms, duplicates, optional context and absence of writes. |

There is no separate constants or helper module in this block's current folder.

## Inputs and outputs

Input fields:

1. `decisions: list[DecisionRecord]`, normally the guarded decisions from `policy_guard`.
2. `graph: GraphFile | None`, optional output from `build_graph`.

A decision contains `customer_id`, `has_intent`, `decision`, `max_amount`,
`rate_band`, `deciding_clauses` and evidence items with `source`, `id` and `quote`.

| Output | Behaviour |
| --- | --- |
| `offers` | Valid offer decisions with positive amount, rate band, `decision_version`, `approved=false`, and optional approval metadata initially null. |
| `explanation_packs` | One pack for each retained `refer` decision, with reason, clause references/text, flagged transactions, KPIs, graph context, evidence and open issues. |
| `excluded_customer_ids` | Duplicate customer IDs and offers lacking valid terms. |
| `summary` | Counts, total offered amount and a limited list of offers/referrals for review. |

`no_offer` decisions produce neither offers nor referral packs. The first record
for each customer is handled; subsequent records for that customer are excluded.

For example, three distinct guarded customers with decisions `offer`, `refer`
and `no_offer` produce one unapproved offer and one referral pack. The final
customer is omitted from both lists, without becoming an excluded invalid offer.

## Settings

| Setting | Default | Behaviour |
| --- | --- | --- |
| `policy_folder` | `policy` | Document folder used to load cited policy text. Falls back to `clean.policy_clauses` when no clauses are loaded. |
| `kpi_table` | `kpi.customer` | Optional customer KPI table. Must be an existing `clean.*` or `kpi.*` table with a valid table-name pattern and `customer_id`. |
| `show_rows` | `20` | Maximum offers and referrals listed separately in the summary. Zero hides detail rows; it does not truncate the output lists. |

## Offer versioning and officer review

`decision_version()` hashes compact, key-sorted JSON containing `customer_id`,
integer `max_amount`, integer `rate_band` and sorted `deciding_clauses`.
The version is `v1-` followed by the first 16 hexadecimal SHA-256 characters.
Changing those terms changes the version; reordering the same clauses does not.
Evidence, reviewer identity and approval flags are not included in the hash.

The intended flow is:

```text
policy_guard → approval_gate → runner officer approval → send_offer
```

The runner records approval separately. This block neither sets `approved=true`
nor updates records after an officer's response. `send_offer` independently
recomputes the terms version before writing a local offer file.

## Current integration considerations

- Connect the guarded decisions explicitly. Pass `build_graph.graph` as `graph`
  when referral packs should include relationship context; a graph existing
  elsewhere in the pipeline is not automatically this input.
- Optional policy, KPI or graph context can be absent. Packs identify missing
  information in `open_issues`, while batch preparation continues.
- Graph context includes direct customer links and useful additional account/
  loan relationships. It is a review aid, not a fresh eligibility decision.
- KPI values are converted to simple scalar values for the pack; complex values
  may be shown as strings rather than parsed nested objects.
- This block trusts the guarded decisions. It does not independently re-check
  intent, policy eligibility or officer approval.
- A changed-terms hash mismatch is `stale_terms` in `send_offer`. A supplied
  approval version that differs from the decision version is `stale_approval`.

## Checks to run yourself

These commands were not run during this documentation update.

```powershell
uv run pytest blocks/approval_gate/test_block.py
uv run ruff check blocks/approval_gate
uv run ruff format --check blocks/approval_gate
uv run mypy blocks/approval_gate
```
