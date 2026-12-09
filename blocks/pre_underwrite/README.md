# pre_underwrite

Status: **stub, not implemented**. Owner: M3 (proposed user role).

Pre-underwrite intent customers using exact policy and bounded evidence-gathering tools.

## Inputs

- `intent: list[IntentRecord]`
- `graph: GraphFile`

## Outputs

- `decisions: list[DecisionRecord]`

## Reads and writes

Reads: `kpi.customer`, `clean.transactions`, `raw.bureau_summary`, `raw.bureau_loans`, `supplied credit_policy.md`, `graph input and store metadata`.

Writes: none.

## Implementation checklist

- [ ] Read policy values from the supplied policy/metadata; calculate floored maximum principal at 10.5 percent over 20 years and 45 percent DTI.
- [ ] Enforce no_offer first, then refer, then offer. A proven rejection keeps precedence over agent uncertainty.
- [ ] Use bounded tools for KPIs, transactions, Graph(input.graph), policy search and calculations.
- [ ] Inspect unsourced large credits and gifts of any size; refer incomplete evidence. Confirm gift/own-transfer interpretation consistently with policy/reference.
- [ ] Emit every customer including no-intent no_offer with null amount/rate and an existing intent clause.
- [ ] Validate and repair structured output; self-check references; model failures cannot upgrade a case to offer.

## Done when

- [ ] All paths have existing policy citations and source evidence.
- [ ] Agent caps, failures and repairs are logged; no city or injection changes eligibility.

## Development rules

Use the provided context APIs. Do not import another block. Keep local record shapes aligned with `docs/INTERFACES.md`. Replace the test placeholder with small fixtures covering normal, boundary, invalid-input and failure paths. Model checks use FakeModel. No tests or pipeline runs were performed when creating this scaffold.

`run()` intentionally raises `NotImplementedError`; it does not return empty or fabricated successful results. Manifest ports match the draft models, but business behaviour and integration remain to be implemented.
