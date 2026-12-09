# build_graph

Status: **stub, not implemented**. Owner: P1; M1 backup.

Build a runtime relationship graph from binding raw tables.

## Inputs

No pipeline payload. Read the declared raw/clean/KPI tables through `ctx.store`.

## Outputs

- `graph: GraphFile`

## Reads and writes

Reads: `raw.customers`, `raw.accounts`, `raw.employers`, `raw.bureau_loans`.

Writes: none.

## Implementation checklist

- [ ] Create prefixed customer, account, employer, loan and lender node IDs.
- [ ] Add holds edges for both holders and employed_by, has_loan and lent_by relationships.
- [ ] Assign stable loan ordinals and ensure every endpoint exists.
- [ ] Return GraphFile; do not require graph.json or invent joint bureau-loan links.

## Done when

- [ ] Both holders find a shared account or mortgage; IDs and ordering are deterministic.
- [ ] No city, labels or unagreed extra columns enter the graph.

## Development rules

Use the provided context APIs. Do not import another block. Keep local record shapes aligned with `docs/INTERFACES.md`. Replace the test placeholder with small fixtures covering normal, boundary, invalid-input and failure paths. Model checks use FakeModel. No tests or pipeline runs were performed when creating this scaffold.

`run()` intentionally raises `NotImplementedError`; it does not return empty or fabricated successful results. Manifest ports match the draft models, but business behaviour and integration remain to be implemented.
