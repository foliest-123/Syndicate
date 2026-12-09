# policy_guard

Status: **stub, not implemented**. Owner: M2, independent of underwriting.

Independently validate decisions and block unsafe offers.

## Inputs

- `decisions: list[DecisionRecord]`

## Outputs

- `decisions: list[DecisionRecord]`

## Reads and writes

Reads: `kpi.customer`, `clean.transactions`, `raw.accounts`, `raw.bureau_summary`, `raw.bureau_loans`, `supplied credit_policy.md`, `store metadata`.

Writes: none.

## Implementation checklist

- [ ] Independently recheck intent, bureau facts, salary coverage, DTI, maximum amount and referral rules.
- [ ] Validate all customer IDs, clause IDs and evidence references.
- [ ] Correct proven rejection conditions to no_offer and unresolved/referral conditions to refer; never upgrade to offer.
- [ ] Do not import or reuse the underwriting decision implementation.

## Done when

- [ ] Unsafe and no-intent offers are blocked; proven no_offer remains no_offer.
- [ ] Every customer decision has valid non-empty clauses and traceable evidence.

## Development rules

Use the provided context APIs. Do not import another block. Keep local record shapes aligned with `docs/INTERFACES.md`. Replace the test placeholder with small fixtures covering normal, boundary, invalid-input and failure paths. Model checks use FakeModel. No tests or pipeline runs were performed when creating this scaffold.

`run()` intentionally raises `NotImplementedError`; it does not return empty or fabricated successful results. Manifest ports match the draft models, but business behaviour and integration remain to be implemented.
