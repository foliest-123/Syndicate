# approval_gate

Status: **stub, not implemented**. Owner: P2; M1 runner integration.

Prepare an officer review batch and explanation packs without granting approval.

## Inputs

- `decisions: list[DecisionRecord]`

## Outputs

- `offers: list[OfferRecord]`
- `explanation_packs: list[ExplanationPack]`

## Reads and writes

Reads: `kpi.customer`, `clean.transactions`, `guarded decision inputs`.

Writes: none.

## Implementation checklist

- [ ] Return guarded offers with a decision version and approved=false.
- [ ] Build a readable evidence pack for every referral.
- [ ] Let the explicit runner approval step request officer approval; preparing the batch grants no authority.
- [ ] Approval must bind exact terms/version. A reviewed referral is not a sendable offer.

## Done when

- [ ] Offer batch and all referral packs are available before the explicit approval step.
- [ ] Approval handoff to send_offer is defined; pending, denied and changed terms cannot send.

## Development rules

Use the provided context APIs. Do not import another block. Keep local record shapes aligned with `docs/INTERFACES.md`. Replace the test placeholder with small fixtures covering normal, boundary, invalid-input and failure paths. Model checks use FakeModel. No tests or pipeline runs were performed when creating this scaffold.

`run()` intentionally raises `NotImplementedError`; it does not return empty or fabricated successful results. Manifest ports match the draft models, but business behaviour and integration remain to be implemented.
