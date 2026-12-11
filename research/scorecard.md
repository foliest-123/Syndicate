# Banking pass-test scorecard

- Data: `data\out`
- Generated: 2026-12-11 02:08 UTC
- Run: ok, 8 steps
- Cost $2.024150; 53 model calls; 648.0s

- Statement 2; seed 42

## Pass-test measurements

| Check | Measured | Required | Status |
|---|---|---|---|
| Categorisation accuracy | 402/500 = 80.40% | >=90% |   |
| Planted decision match | 115/130 = 88.46% | >=85%; offers within 5%, exact rate band | PASS |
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
| large_deposit | 18 | 33 |
| recent_default | 5 | 5 |
| injection | 5 | 5 |
| planted_offer | 45 | 60 |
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
- CU0011: expected offer / 4507302 / band 1; got refer / None / band None
- CU0012: expected offer / 4732667 / band 3; got refer / None / band None
- CU0013: expected offer / 4958032 / band 3; got refer / None / band None
- CU0014: expected offer / 3605841 / band 1; got refer / None / band None
- CU0015: expected offer / 3831206 / band 3; got refer / None / band None
- CU0016: expected offer / 8939482 / band 2; got refer / None / band None
- CU0017: expected offer / 9164848 / band 1; got refer / None / band None
- CU0018: expected offer / 9390213 / band 1; got refer / None / band None
- CU0019: expected offer / 9615578 / band 3; got refer / None / band None
- CU0020: expected offer / 9840943 / band 2; got refer / None / band None
- CU0021: expected offer / 3605841 / band 3; got refer / None / band None
- CU0022: expected offer / 3831206 / band 1; got refer / None / band None
- CU0023: expected offer / 4056572 / band 3; got refer / None / band None
- CU0024: expected offer / 4281937 / band 2; got refer / None / band None
- CU0025: expected offer / 4507302 / band 1; got refer / None / band None
- Category travel -> groceries: 13
- Category dining_shopping -> other: 12
- Category travel -> dining_shopping: 10
- Category groceries -> other: 10
- Category utilities -> dining_shopping: 7
- Category groceries -> dining_shopping: 7
- Category utilities -> other: 6
- Category dining_shopping -> utilities: 5
- Category groceries -> travel: 5
- Category travel -> utilities: 5
- Category utilities -> groceries: 4
- Category travel -> other: 4
- Category utilities -> travel: 3
- Category dining_shopping -> groceries: 3
- Category dining_shopping -> travel: 2
- Category groceries -> utilities: 2
