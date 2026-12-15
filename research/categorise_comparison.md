# Research: how should transactions be categorised?

Seed 42, model `azure:gpt-6.2-sol`, measured 14-15 Dec with `research/compare_categorise.py`
and `research/decision_impact.py`. Costs use the repo's placeholder price ($5 / $25 per
million input / output tokens); the real price is not set yet.

## 1. Accuracy on the 500 labelled transactions (answer key)

| Method | Accuracy | Cost per 10k txns | Model calls | Runs |
|---|---|---|---|---|
| rules_only | 100.0% | $0 | 0 | full pipeline, all 394,320 transactions |
| hybrid | **100.0%** (100.0-100.0) | **$0.49** | 1 | 3 valid repeats, identical |
| model_only | 99.8% (99.8-99.8) | $6.78 (6.76-6.80) | 10 | 3 valid repeats |

model_only's one miss: `ACH/EMI/HL9700/AMBERLEAF AUTO FINANCE`. The key says
home_loan_payment (the HL prefix); the model says loan_payment (an auto-finance lender).
Our generator gives home loans to any lender in its pool, so this is arguably a generator
quirk rather than a model error.

Test fault found and fixed: to stay in budget, the model methods run on a slice holding the
500 labelled rows. Own transfers count only when both legs are present, and the first version
of the slice dropped the second leg, so 19 errors (hybrid 96.2%, model_only 95.9%) were own
transfers no method could get right. The slice now keeps each partner leg (rules_only on the
slice: 481/500 before, 500/500 after); the numbers above are after the fix.

## 2. Hard set: wording our generator never writes (research/testset/hard_descriptions.csv)

60 descriptions: the 30 SCHEMA section 5 examples (the wording both teams agreed) and 30
hand-written ones with new merchant names and phrasing. Written before measuring; the rules
were not tuned on it.

| Method | Accuracy | SCHEMA wording (30) | New wording (30) | Model calls | Cost (60 txns) | Runs |
|---|---|---|---|---|---|---|
| rules_only | 76.7% | 100.0% | 53.3% | 0 | $0 | 1 (deterministic) |
| model_only | 98.3% | 100.0% | 96.7% | 2 | $0.045 | 3 repeats, identical |
| hybrid | **100.0%** | 100.0% | **100.0%** | 1 | $0.0135 | 3 repeats, identical |

## 3. How many final decisions change (whole use case, after policy_guard)

A full history run with a model method would send ~36,500 low-confidence contexts (hybrid)
or ~240,000 (model_only) to the model, far over a run budget, so the whole use case ran on
customer slices of the same data covering every decision group.

| Method | Customers | Model calls | Cost | Categorise time | Decisions changed vs rules | Offer amounts changed | Planted right |
|---|---|---|---|---|---|---|---|
| hybrid | 50 | 52 | $1.82 | 280 s | 0 | 0 | 50/50 (rules 50/50) |
| model_only | 10 | 73 | $2.58 | 415 s | 0 | 0 | 10/10 (rules 10/10) |

Full `make eval` with the model (hybrid, $2 run cap): 130/130 planted, 500/500 categories,
0 unsafe offers, 338 s, $2.03. The cap was used up after ~2,900 of ~36,500 contexts; the
rest kept their rule category.

## 4. Failure seen: model unavailable

When the model was unreachable, hybrid kept every rule category (no harm), while model_only
fell back to "other" for everything: on a 10-customer slice 6 of 10 decisions changed
(3 offers and 3 referrals became no_offer), and accuracy on the 500 dropped to 14%.
