# build_graph

Status: **implemented**. Owner: Anusha (P1; M1 backup).

Build a runtime relationship graph from binding raw tables.

## Inputs

No pipeline payload. Read the declared raw tables through `ctx.store`.

## Outputs

- `graph: GraphFile`

## Reads and writes

Reads: `raw.customers`, `raw.accounts`, `raw.employers`, `raw.bureau_loans`.

Writes: none.

## Implementation checklist

- [x] Create prefixed customer, account, employer, loan and lender node IDs (`customer:<id>`, `account:<id>`, `employer:<id>`, `loan:<customer_id>:<ordinal>`, `lender:<name>`).
- [x] Add `holds` edges for both primary and joint holders, plus `employed_by`, `has_loan` and `lent_by` relationships.
- [x] Assign stable zero-based loan ordinals per customer sorted by `(lender, product, end_date, monthly_payment)` and ensure every edge endpoint exists.
- [x] Return `GraphFile`; do not require `graph.json` or invent joint bureau-loan links or missing entities.

## Done when

- [x] Both holders find a shared account or mortgage; IDs and ordering are deterministic.
- [x] No city, labels or unagreed extra columns enter the graph.
