# Decision note: categorise with rules first and the model only for what rules can't place (hybrid)

Team: Mortgage Mavericks | Statement 2, Retail Banking | Date: 15 Dec 2026

## Question

How should bank transactions be categorised into the 16 fixed categories: keyword rules, a
model, or rules first with a model only for what the rules can't place? The categories feed
every policy rule (income, rent, property payments, large credits, gifts), so we measured
accuracy, cost and how many final loan decisions change.

## Methods compared

| Method | How it works | Cost per 10k txns |
|---|---|---|
| rules_only | Ordered keyword rules on the description and direction, own-transfer check on both legs, employer names from `employers.csv`, injection text ignored | $0 |
| model_only | Every distinct description goes to the model (GPT-6.2-Sol) in batches of 50, with the 16 definitions, direction limits and validated JSON output repaired once | $6.78 |
| hybrid | Rules first; descriptions the rules place with confidence below 0.8 go to the model; if the model fails, the rule category stays | $0.49 |

## Data

- **Our data, seed 42:** 1,000 customers, 394,320 transactions, and 500 labelled transactions in the answer key (at least 20 per category, 3 with injected text). Checked on seeds 7 and 2026 too.
- **Hard set**, 60 descriptions in `research/testset/hard_descriptions.csv`:
  - the 30 SCHEMA §5 examples (both teams' agreed wording);
  - 30 written by hand with merchant names and phrasing our generator never uses, such as "SWIFTBASKET" or "TANDOOR TALES".

  It was written before measuring, and the rules were not tuned on it. It stands in for the other team's data, which we have not received yet.
- **Decision impact:** the whole use case run on customer slices covering every decision group (planted offers, referrals, no-offers, both look-alike groups, ordinary customers).

## Results

`research/categorise_comparison.md` and `research/decision_impact.md`. Model runs were repeated 3 times; the spread was 0–0.2 points.

| Measure | rules_only | model_only | hybrid |
|---|---|---|---|
| Accuracy, 500 labelled (our wording) | 100% | 99.8% | 100% |
| Accuracy, hard set | 76.7% | 98.3% | **100%** |
| …SCHEMA wording (30) | 100% | 100% | 100% |
| …new merchants and phrasing (30) | **53.3%** | 96.7% | **100%** |
| Cost per 10k transactions | $0 | $6.78 | $0.49 (500 labelled) to $0.85 (hard set mix) |
| Final decisions changed vs rules (slice) | – | 0 of 10 | 0 of 50 |
| If the model is unavailable | – | 6 of 10 decisions change | no change |

All costs are at the repo's placeholder price ($5 / $25 per million tokens) until cloud ops gives the real one.

## Decision

Use **hybrid**, the default in `usecase/usecase.yaml`:
- On wording the rules know, they already give 100%, and the model changes nothing.
- On unfamiliar wording, the case for the judges' data from the other team's generator, rules fall to 53%, and hybrid reaches 100% for a fraction of model_only's cost ($0.49 vs $6.78 per 10k).
- Hybrid also degrades safely: if the model fails, it keeps the rule answer, while model_only (with our fallback to "other") changed 6 of 10 decisions.

**Limit of this decision in a full run.** The figures above are from slices. On the full history, hybrid sends about 36,500 low-confidence contexts to the model; at the rate we saw (about $2 for 2,900 contexts) that is roughly $25 a run, an estimate, not a measurement. `make eval` caps categorisation at $1 (`max_cost_usd`), so most of those contexts keep their rule category, and on unfamiliar wording the shipped run behaves closer to rules_only than the slice numbers suggest. Next step: send only the label queue and the decision-driving rows (income, large credits, rent, property) to the model.

**When we would choose differently:**
- **rules_only:** if every data source used wording we have rules for, or if no model budget were available.
- **model_only:** never, on this evidence. It costs more, is no more accurate, and fails unsafely.

## What failed (and what we did)

1. **The generator mixed merchants across categories,** for example "CITYLUME ELECTRICITY/TRIP" as travel. That capped any categoriser at about 80% (rules: 81.8%). We gave each category its own merchant pool, so the description now matches its category, as SCHEMA §5 requires.
2. **Our first model test was unfair.** The labelled-only slice dropped the second leg of own transfers, so 19 "model errors" were own transfers nobody could detect (hybrid 96.2%, model_only 95.9%). We found it from the error list, kept each partner leg, and rules then went 481 → 500/500 on the slice, hybrid to 100% and model_only to 99.8%. model_only's one remaining miss is `ACH/EMI/HL9700/AMBERLEAF AUTO FINANCE`: the key says home loan, the model says auto loan, because our generator gives home loans to an auto lender.
3. **The run budget ran out before the agent.** In a full `make eval` with the model, categorisation used the whole $2 run cap after about 2,900 of 36,500 low-confidence contexts, so the underwriting agent got no budget (15 cases stopped at step 0; the rules' decisions stood, 130/130). Fixed: categorisation has its own cap (`max_cost_usd: 1.0` in `usecase.yaml`), and the next run spent $1.01 there and $0.99 in the agent.
4. **The model endpoint was intermittently unreachable** (connection refused). Our blocks fell back to rules as designed. The research scripts now mark any run with 0 model calls as INVALID instead of reporting fallback numbers as results.
5. **Hand-labelled set: 0/100 disagreements.** `research/hand_label_report.md`. First pass by our AI coding assistant, blind (it saw only the sheet, never the key); reviewed by Ajay, who changed no labels. A 0% rate is expected after fix 1: the descriptions are templates whose merchant now matches the category. Before that fix, the same check would have flagged rows like "CITYLUME ELECTRICITY/TRIP", which is how fix 1 was found. Uncertain rows are noted in the sheet: own transfers (the matching leg is not visible), an untraceable "NEFT/CR/UTR" credit and a gas company billed as "BROADBAND".

6. **The agent ran but none of its answers passed its own check.** Once it had budget (14 Dec, 4 runs), every answer was rejected, and each run showed a new cause, fixed in turn:
   - 12 of 15 cases hit the 8-step cap: the prompt had no plan and no step limit. Fixed with a 4-step plan in the prompt; all 15 then answered in 6-7 steps.
   - Every answer had an empty `assessments` list: the schema allowed it and the prompt never asked. Fixed with `min_length=1` and an explicit instruction.
   - Every quote read "[description unavailable]": `get_transactions` returned all six-month credits, and the agent loop cuts tool output at 3,000 characters, so the credit to judge fell past the cut. Fixed by putting candidates first.
   In every case the rules' decision stood, so the pass test held (130/130). Rejection reasons are now written to the run record. After these fixes (15 Dec, full `make eval`, $3 run cap): 15 of 15 cases answered in 4 steps, none capped or rejected, $0.52 in all ($0.035 a case, about 6 s). All 15 were planted offers with a named large-deposit source; the agent confirmed every source, matching the key (15/15). Limit: the agent only sees credits the rules already treat as sourced, so it has not yet had to overrule them; a test set of unclear or injected sources is next.
7. **Our data folder went stale.** A blind check on 14 Dec disagreed with the key on 20/100: `data/out` had been generated before the per-category merchant pools (fix 1), and our rules still scored 100% because they had learned the same suffix quirk. After regenerating, 1/100 (`research/stale_data_check/report.md`). We now regenerate before every eval.
8. **Human-only blind check: 26/30 agree (87%).** Vijay labelled 30 random rows of the hand-labelled set without seeing any labels (`research/human_blind_30.csv`). The four disagreements match the generator and the AI pass on both sides, so they are human judgement calls, not key errors: a "UPI/REFUND/ORDER" credit (human: dining_shopping, key: other_income), an "INV-…/VELMORA TRADERS" invoice credit (other_income vs business_income), an "EMI/HL…/HOME FINANCE" debit (loan_payment vs home_loan_payment) and "GROVIA MART/BILL" (utilities vs groceries). The home-loan case matters most for this use case: a person can miss the "HL" code, which our rules rely on. So the AI's 0/100 overstates how clear the labels are; 87% is a more honest figure for human agreement.

## Open questions

- Fix the generator's home loans at an auto-finance lender (`HL…/AMBERLEAF AUTO FINANCE`) rather than leaving it as a known key quirk.
- Accuracy on the other team's real data (the mentor's mid-point folder), not our proxy hard set.
- Whether the 0.8 confidence threshold is right: a lower threshold saves cost, and the hard set says we can't go much lower without losing new-wording accuracy.
- The real model price, which may change the cost columns but not the ranking.
