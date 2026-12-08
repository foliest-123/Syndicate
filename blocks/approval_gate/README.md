# approval_gate

Status: **implemented**. Owner: Ajay.

Prepares the credit officer's batch. It approves nothing and writes nothing.

## Inputs and outputs

- In: `decisions` (from `policy_guard`), optional `graph` (from `build_graph`).
- Out:
  - `offers`: every `offer` with a positive amount and a rate band, `approved=false`, `decision_version` set.
  - `explanation_packs`: one per `refer`: reason, clause text, flagged transactions, KPIs (from `kpi.customer` once it exists), graph context, open issues.
  - `excluded_customer_ids`: offers without valid terms, or duplicates.
  - `summary`: the batch as the officer sees it before the approval step.

## How approval works (for `send_offer`)

1. `approval_gate` builds the batch (`approved=false`).
2. The runner's `officer_ok` approval step asks the officer (`--approve ask`). No means the run stops; a dry run leaves it pending.
3. `send_offer` sends only `decision="offer"` records whose terms still hash to their `decision_version`. A mismatch means the terms changed after the officer saw them: skip as `stale_approval`.

`decision_version` recipe (copy it into `send_offer`; blocks can't import each other):

```python
terms = {
    "customer_id": cid,
    "max_amount": int(amount),
    "rate_band": int(band),
    "deciding_clauses": sorted(clauses),
}
text = json.dumps(terms, sort_keys=True, separators=(",", ":"))
version = "v1-" + hashlib.sha256(text.encode()).hexdigest()[:16]
```

## Missing inputs

No policy readable → packs show clause ids only, with an open issue. No `kpi.customer`
or no graph → packs say so in `open_issues`. Nothing fails.

## Checked

`test_block.py`: 8 behaviour tests (unapproved batch, version binding, packs, exclusions,
KPIs and graph context, no writes). On seed 42 after `policy_guard`: 60 offers whose
total equals the answer key's, 30 referral packs, in about 0.02 s.
