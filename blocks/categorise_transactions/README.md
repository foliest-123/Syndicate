# categorise_transactions

Status: **stub, not implemented**. Owner: M4.

Categorise every transaction; return one category for every label-queue ID.

## Inputs

No pipeline payload. Read the declared raw/clean/KPI tables through `ctx.store`.

## Outputs

- `label_categories: list[LabelCategory]`

## Reads and writes

Reads: `raw.transactions`, `raw.accounts`, `raw.customers`, `raw.employers`, `raw.label_queue`.

Writes: `clean.transactions`.

## Implementation checklist

- [ ] Implement rules_only, model_only and hybrid; hybrid models only unresolved rows.
- [ ] Write one clean.transactions row per txn_id; preserve binding fields and original descriptions; add category and method.
- [ ] Validate structured replies, repair once, log fallback and usage; use ctx.model only.
- [ ] Treat descriptions as data; never duplicate joint-account transactions.

## Done when

- [ ] All 16 categories and all queued IDs are covered once.
- [ ] Boundary, injection and model-unavailable cases are covered; research measures held-out accuracy.

## Development rules

Use the provided context APIs. Do not import another block. Keep local record shapes aligned with `docs/INTERFACES.md`. Replace the test placeholder with small fixtures covering normal, boundary, invalid-input and failure paths. Model checks use FakeModel. No tests or pipeline runs were performed when creating this scaffold.

`run()` intentionally raises `NotImplementedError`; it does not return empty or fabricated successful results. Manifest ports match the draft models, but business behaviour and integration remain to be implemented.
