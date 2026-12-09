# compute_kpis

Status: **stub, not implemented**. Owner: M1.

Build full joint-holder attribution and one KPI row per customer.

## Inputs

No pipeline payload. Read the declared raw/clean/KPI tables through `ctx.store`.

## Outputs

- `customer_count: int`

## Reads and writes

Reads: `clean.transactions`, `raw.customers`, `raw.accounts`, `raw.bureau_loans`, `raw.bureau_summary`, `store metadata`.

Writes: `clean.account_holders`, `kpi.customer`.

## Implementation checklist

- [ ] Build unique clean.account_holders links from primary and joint holders.
- [ ] Compute 6-month average income and active bureau obligations; do not double-count payment transactions.
- [ ] Compute salary coverage, self-employed swing, 13 savings snapshots, rent coverage, property count, loan-ending and bank-mortgage flags.
- [ ] Retain large-credit candidates and all credits needed for small-gift assessment with evidence IDs.

## Done when

- [ ] One KPI row per customer; joint accounts count in full for each holder.
- [ ] Calendar boundaries, zero income, employer changes and missing balance evidence have explicit handling.

## Development rules

Use the provided context APIs. Do not import another block. Keep local record shapes aligned with `docs/INTERFACES.md`. Replace the test placeholder with small fixtures covering normal, boundary, invalid-input and failure paths. Model checks use FakeModel. No tests or pipeline runs were performed when creating this scaffold.

`run()` intentionally raises `NotImplementedError`; it does not return empty or fabricated successful results. Manifest ports match the draft models, but business behaviour and integration remain to be implemented.
