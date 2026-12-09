# send_offer

Status: **implemented**. Owner: Ajay.

Writes approved offers to `outbox/offer_<customer_id>.json`. The last step of the chain.

## How approval reaches it

`approval_gate` builds the batch (`approved=false`) → the runner's `officer_ok` step
asks the officer → `send_offer` runs only if the answer was yes. The manifest also sets
`needs_approval: true`, so the runner asks again if it is ever used without an approval
step in front. "No" stops the run before this step; a dry run plans the files only.

## What it sends, and what it skips

Sends a record only if all hold; otherwise skips it with the reason:

| Check | Skip reason |
|---|---|
| `decision` is `offer` | `not_an_offer` |
| `has_intent` is true | `no_intent` |
| positive `max_amount` and a `rate_band` | `invalid_terms` |
| has a `decision_version` (came from the approval batch) | `missing_version` |
| terms still hash to that `decision_version` (same recipe as `approval_gate`) | `stale_terms` |
| if `approved_version` is set, it equals `decision_version` | `stale_approval` |
| first record for this customer in the run | `duplicate` |
| an outbox was given | `no_outbox` |

A re-run writes the same file name, so a customer never gets two offers.

## Checked

`test_block.py`: 10 behaviour tests. Through the runner (`approval_gate` → approval →
`send_offer`): a dry run plans 2 files and writes none; a live run with "yes" writes 2;
"no" stops before this step.
