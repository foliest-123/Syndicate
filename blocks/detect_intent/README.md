# detect_intent

Status: **implemented**. Owner: Anusha (P1; Anusha backup).

Apply the four binding intent signals and the bank-mortgage exclusion.

## Inputs

No pipeline payload. Read `kpi.customer`, `clean.transactions`, `raw.accounts`, `raw.bureau_loans` and `ctx.store.meta` through `ctx.store`.

## Outputs

- `records: list[IntentRecord]`

## Reads and writes

Reads: `kpi.customer` (with fallback calculation from `clean.transactions` + `raw.customers` if `kpi.customer` is absent), `clean.transactions`, `raw.accounts`, `raw.bureau_loans`, `store metadata`.

Writes: none.

## Implementation checklist

- [x] Savings: at least 9 rises in 12 months and 12-month gain at least 6 times NMI (with NMI > 0).
- [x] Rent: at least 25 percent of NMI in each of the 12 calendar months (with NMI > 0).
- [x] External home loan ends strictly after `as_of_date` and within 12 calendar months; property needs at least 2 `property_related` debits in the last 6 calendar months.
- [x] Require at least 2 signals and no mortgage account with this bank, including joint holdings (`joint_with`).

## Done when

- [x] Every customer has an `IntentRecord` with traceable evidence.
- [x] One-signal and joint-mortgage look-alikes are excluded without inventing extra eligibility rules.
