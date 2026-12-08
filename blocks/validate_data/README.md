# validate_data

Status: **stub, not implemented**. Owner: P2.

Validate required banking data and policy metadata before inference.

## Inputs

No pipeline payload. Read the declared raw/clean/KPI tables through `ctx.store`.

## Outputs

- `valid: bool`
- `issues: list[str]`

## Reads and writes

Reads: `raw.customers`, `raw.employers`, `raw.accounts`, `raw.transactions`, `raw.label_queue`, `raw.bureau_summary`, `raw.bureau_loans`, `store metadata and supplied credit_policy.md`.

Writes: none.

## Implementation checklist

- [ ] Validate required columns, unique identifiers, references, positive amounts and allowed enums.
- [ ] Validate month-end as_of_date and the fixed policy/meta parameters; report errors explicitly.
- [ ] Resolve policy loading through the supported store integration; do not assume root documents are available through documents(folder).

## Done when

- [ ] Valid fixtures succeed; malformed binding input fails with useful errors.
- [ ] No business inference, raw-table modification or model calls.

## Development rules

Use the provided context APIs. Do not import another block. Keep local record shapes aligned with `docs/INTERFACES.md`. Replace the test placeholder with small fixtures covering normal, boundary, invalid-input and failure paths. Model checks use FakeModel. No tests or pipeline runs were performed when creating this scaffold.

`run()` intentionally raises `NotImplementedError`; it does not return empty or fabricated successful results. Manifest ports match the draft models, but business behaviour and integration remain to be implemented.
