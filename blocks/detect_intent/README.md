# detect_intent

Status: **stub, not implemented**. Owner: P1.

Apply the four binding intent signals and the bank-mortgage exclusion.

## Inputs

No pipeline payload. Read the declared raw/clean/KPI tables through `ctx.store`.

## Outputs

- `records: list[IntentRecord]`

## Reads and writes

Reads: `kpi.customer`, `clean.transactions`, `raw.accounts`, `raw.bureau_loans`, `store metadata`.

Writes: none.

## Implementation checklist

- [ ] Savings: at least 9 rises and 12-month gain at least 6 times income.
- [ ] Rent: at least 25 percent of income in each of 12 months.
- [ ] External home loan ends strictly after as_of_date and within 12 calendar months; property needs two payments in 6 months.
- [ ] Require two signals and no mortgage account with this bank, including joint holdings.

## Done when

- [ ] Every customer has an intent record with evidence.
- [ ] One-signal and joint-mortgage look-alikes are excluded without inventing extra eligibility rules.

## Development rules

Use the provided context APIs. Do not import another block. Keep local record shapes aligned with `docs/INTERFACES.md`. Replace the test placeholder with small fixtures covering normal, boundary, invalid-input and failure paths. Model checks use FakeModel. No tests or pipeline runs were performed when creating this scaffold.

`run()` intentionally raises `NotImplementedError`; it does not return empty or fabricated successful results. Manifest ports match the draft models, but business behaviour and integration remain to be implemented.
