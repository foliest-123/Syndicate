# send_offer

Status: **stub, not implemented**. Owner: P2; M1 backup.

Plan or write only unchanged explicitly approved home-loan offers.

## Inputs

- `offers: list[OfferRecord]`

## Outputs

- `planned_customer_ids: list[str]`
- `written_customer_ids: list[str]`
- `skipped_customer_ids: list[str]`

## Reads and writes

Reads: `approved offer inputs and verified officer approval context`.

Writes: `outbox/offer_<customer_id>.json`.

## Implementation checklist

- [ ] Require offer status, positive amount, valid rate band and matching explicit approval version.
- [ ] Use ctx.outbox.write; do not send external messages or bypass approval.
- [ ] In dry run, distinguish planned_file_write from a persisted file; Outbox.write returns None.
- [ ] Define repeat-run deduplication; record skipped records and reasons.

## Done when

- [ ] Only approved unchanged offers create outbox events.
- [ ] Pending, denied, stale and referral records cause no write attempt.

## Development rules

Use the provided context APIs. Do not import another block. Keep local record shapes aligned with `docs/INTERFACES.md`. Replace the test placeholder with small fixtures covering normal, boundary, invalid-input and failure paths. Model checks use FakeModel. No tests or pipeline runs were performed when creating this scaffold.

`run()` intentionally raises `NotImplementedError`; it does not return empty or fabricated successful results. Manifest ports match the draft models, but business behaviour and integration remain to be implemented.
