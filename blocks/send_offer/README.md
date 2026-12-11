# send_offer

Status: implemented. Owner: Ajay.
This documentation update reviewed the source only; no tests or pipeline runs were performed.

## Goal of the module

Write sendable home-loan offers to the local outbox after the runner's approval
gate. This is a local file-output step; it does not send emails, contact customers
or call a banking system.

## Implemented responsibilities

- Check decision type, intent, positive amount, rate band and decision version.
- Recompute the offer-terms version independently using the same recipe as `approval_gate`.
- Reject changed terms and mismatched approval versions with explicit skip reasons.
- Prevent multiple successful writes/plans for the same customer within one block run.
- Build one JSON offer letter per sendable customer, including evidence and metadata.
- Use `ctx.outbox.write()` so dry runs record planned writes without creating offer files.
- Return separate planned, written and skipped customer lists plus a summary.
- Make no model calls or direct external-service calls.

## Files

| File | Behaviour |
| --- | --- |
| `block.py` | Defines offer and skip schemas, the filename-prefix setting, the shared version recipe, sendability checks, letter contents, outbox calls and summary counts. Constants and helpers currently live in this file. |
| `manifest.yaml` | Declares the offer-batch input, output lists, outbox writes and `needs_approval=true` for runner enforcement. |
| `test_block.py` | Contains checks for planned/live writes, changed terms, stale approval versions, non-sendable records, duplicates, repeated filenames, missing outbox and matching version recipes. |

There is no separate constants or helper module in this block's current folder.

## Inputs and outputs

Input: `offers: list[OfferRecord]`, normally from `approval_gate.offers`.

Each record contains `customer_id`, `has_intent`, `max_amount`, `rate_band`,
`deciding_clauses` and `evidence`. `decision` defaults to `offer`;
`decision_version` must be populated for a record to be sendable. The schema also
accepts `approved` (default false), optional `approved_version` and `reviewer`.
Invalid schema values can fail input validation before per-record skip checks.

| Output | Behaviour |
| --- | --- |
| `planned_customer_ids` | Records for which the outbox planned a write, normally during a dry run. |
| `written_customer_ids` | Records actually written to the local outbox. |
| `skipped_customer_ids` | IDs from the skipped records. |
| `skipped` | Per-record `customer_id`, reason and explanatory detail. |
| `summary` | Written, planned and skipped counts, including counts by skip reason. |

For example, a valid versioned offer for `CU0001` passed directly to the block
with a dry-run outbox produces `planned_customer_ids=["CU0001"]` and no written
customer IDs. Through the runner, approval handling determines whether the block
is reached. Planned output is not evidence of officer approval.

## Settings

| Setting | Default | Behaviour |
| --- | --- | --- |
| `file_prefix` | `offer_` | Filename prefix, limited to letters, digits, underscores and hyphens. Output is `<file_prefix><customer_id>.json`. |

The filename is deterministic. A later write to the same customer path replaces
the existing local file; this is not a guarantee of exactly-once delivery to an
external system.

## Sendability checks

Checks run in this order; the first problem becomes the skip reason.

| Check | Skip reason |
| --- | --- |
| Decision must be `offer`. | `not_an_offer` |
| `has_intent` must be true. | `no_intent` |
| Amount must be positive and rate band present. | `invalid_terms` |
| A decision version must be supplied. | `missing_version` |
| Current terms must hash to the supplied decision version. | `stale_terms` |
| A supplied nonempty approval version must match the decision version. | `stale_approval` |
| No earlier successful plan/write for this customer in the same run. | `duplicate` |
| The context must supply an outbox. | `no_outbox` |

The version recipe hashes compact, key-sorted JSON of customer ID, integer amount,
integer rate band and sorted deciding clauses; the result is `v1-` plus the first
16 hexadecimal SHA-256 characters. It must stay consistent with `approval_gate`.

## Outbox file contents

Each letter includes `type="home_loan_pre_approved_offer"`, `customer_id`,
`lender`, `max_amount_inr`, `rate_band`, `tenor_years`, `as_of_date`,
`deciding_clauses`, `decision_version`, `reviewer` and evidence.
Lender/tenor/date come from store metadata. They may be null if optional metadata
is missing; this block does not independently validate the credit policy.

## Current integration considerations

- Place this step after the guarded batch and officer approval in the runner.
  The manifest's `needs_approval=true` lets the runner gate execution.
- The current block does **not** require `approved=true` and does not require
  `approved_version` or `reviewer` to be present. Approval enforcement belongs
  to the runner; calling `SendOffer.run()` directly bypasses that runner gate.
- The version hash detects changed terms; it is not a signed approval or proof
  of the reviewer's identity. A missing approval version is accepted by the block.
- Respect the outbox's dry-run configuration. This block classifies the write
  as planned when `outbox.write()` returns no path, otherwise as written.
- A dry-run or pending approval must not be described as an offer sent to a customer.
  Even a live outbox write only creates a local JSON file.

## Checks to run yourself

These commands were not run during this documentation update.

```powershell
uv run pytest blocks/send_offer/test_block.py
uv run ruff check blocks/send_offer
uv run ruff format --check blocks/send_offer
uv run mypy blocks/send_offer
```
