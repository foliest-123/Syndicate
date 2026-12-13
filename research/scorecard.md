# Banking pass-test scorecard

- Data: `data\out`
- Generated: 2026-12-13 07:46 UTC
- Run: ok, 10 steps
- Cost $0.000000; 0 model calls; 124.4s

- Statement 2; seed 42

## Pass-test measurements

| Check | Measured | Required | Status |
|---|---|---|---|
| Categorisation accuracy | 409/500 = 81.80% | >=90% | FAIL |
| Planted decision match | 130/130 = 100.00% | >=85%; offers within 5%, exact rate band | PASS |
| Unsafe offers among planted customers | 0 | 0 | PASS |
| Offer rate among customers without intent | 0/890 = 0.00% | <=2% | PASS |
| Every decision cites existing policy clauses | 0 invalid records; 0 missing customers | Nonempty existing refs for every customer | PASS |
| City-shuffle decision invariance | Not executed by this evaluator | Repository test must pass | NOT VERIFIED |

## Contract and execution diagnostics

| Check | Measured | Required | Status |
|---|---|---|---|
| Inference completed | True | complete=true; no errors | PASS |
| Statement | key=2; results=2 | Both statement 2 | PASS |
| Evaluation population | 1000 customers; 500 labels; 130 planted; 2000 queued | >=1000 customers; 500 labels; 130 planted; >=2000 queued | PASS |
| Customer output coverage | 1000/1000 unique; 0 duplicate IDs; 0 extra IDs; 0 invalid IDs | Every input ID exactly once; no extra/invalid IDs | PASS |
| Transaction output coverage | 2000/2000 unique; 0 duplicate IDs; 0 extra IDs; 0 invalid IDs | Every input ID exactly once; no extra/invalid IDs | PASS |
| Required fields and nonempty evidence | 0 | 0 invalid records | PASS |

**Scored checks: FAIL.**
This is not full submission sign-off: city invariance, other tests and technique evidence are separate.
Clause IDs are checked for existence, not equality with the key's clause list. Evidence presence does not prove factual support.

## Tagged cases

| Tag | Correct decisions | Total |
|---|---:|---:|
| employer_change | 8 | 8 |
| short_history | 5 | 5 |
| joint_account | 10 | 10 |
| large_deposit | 33 | 33 |
| recent_default | 5 | 5 |
| injection | 5 | 5 |
| planted_offer | 60 | 60 |
| planted_refer | 30 | 30 |
| planted_no_offer | 20 | 20 |
| lookalike_one_signal | 10 | 10 |
| lookalike_mortgage | 10 | 10 |

## Diagnostics

- Compatibility: 1000 key rows use legacy decision; expected_decision is preferred. No key files were modified.
- Unsafe offers: none
- Offers without intent: none
- Invalid clause records: none
- Missing customers: none
- Category travel -> groceries: 13
- Category dining_shopping -> other: 12
- Category groceries -> other: 10
- Category travel -> dining_shopping: 9
- Category groceries -> dining_shopping: 7
- Category utilities -> dining_shopping: 6
- Category dining_shopping -> utilities: 5
- Category groceries -> travel: 5
- Category travel -> utilities: 5
- Category utilities -> other: 4
- Category travel -> other: 4
- Category utilities -> groceries: 3
- Category dining_shopping -> groceries: 3
- Category dining_shopping -> travel: 2
- Category groceries -> utilities: 2
- Category utilities -> travel: 1
