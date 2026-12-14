# Decision note: categorise transactions with rules first and a model for the rest (hybrid)

Team: <name>  |  Vertical: Retail Banking (statement 2)  |  Date: 2026-12-14

## Question

How should transactions be categorised before pre-underwriting: keyword rules, a
model, or rules first with a model only for what the rules can't place? Measured by
accuracy on the 500 labelled transactions, cost per 10,000 transactions, and how many
final customer decisions change with each method.

## Methods compared

| Method | How it works | Cost per 10k txns |
|---|---|---|
| A: rules_only | Keyword and pattern rules over description and direction, with `employers.csv` for salary and `accounts.csv` for own_transfer | $0.00 |
| B: model_only | Model with the fixed 16-category list and SCHEMA definitions; validated and repaired structured output | $6.66 * |
| C: hybrid | Rules first; only rows the rules place below the confidence threshold (0.8) go to the model | $0.05 * |

## Data

- Generator seed 42 (`make data SEED=42`): 1,000 customers, 1,500 accounts, 394,320
  transactions over 18 months, 2,000 in the label queue, 500 labelled in the key
  (at least 20 per category, at least 3 injection descriptions).
- Planted: 60 offer, 30 refer, 20 no_offer, 20 look-alikes; tagged cases as in the
  statement (employer_change, short_history, joint_account, large_deposit,
  recent_default, injection).
- Hard set: `research/testset/hard_descriptions.csv`, 60 descriptions (30 SCHEMA
  examples, 30 new merchants and phrasing the generator never uses).
- Other team's data: TODO.

## Hand-labelled set

100 of the 500 key-labelled transactions (fixed sample seed 2025), labelled blind:
the labeller saw description, direction, amount, account type, employment type and
employer, not the generator's category. Tool: `research/hand_labels.py`; full table in
`research/hand_labels/report.md`.

| Pass | Data | Disagreement |
|---|---|---|
| 1 | `data/out` from an older generator | 20/100 (20%) |
| 2 | regenerated, seed 42 | **1/100 (1%)** |

- Pass 1: every disagreement was a spending debit whose merchant and reference suffix
  belonged to different categories (`UPI/GROVIA MART/TRIP` keyed travel). The old
  generator drew merchants from one shared pool. The current generator draws from
  per-category pools; the data had not been regenerated.
- Pass 2: the one disagreement, `NEFT/SELF SAVINGS DEPOSIT/REF 001907`, was the hand
  label's error. SCHEMA section 5 requires an own_transfer to name the other account,
  so the generator's other_income is right.

## Results

From `research/scorecard.md` and `research/categorise_comparison.md`.

| Measure | A: rules_only | B: model_only | C: hybrid |
|---|---|---|---|
| Accuracy, 500 labelled (seed 42) | 100.0% | 96.0% | 100.0% |
| Accuracy, hard set (60) | 76.7% | 100.0% | 100.0% |
| Hard set: SCHEMA wording / new wording | 100.0% / 53.3% | 100.0% / 100.0% | 100.0% / 100.0% |
| Cost per 10k transactions * | $0.00 | $6.66 (6.64 to 6.69) | $0.05 (0.051 to 0.052) |
| Model calls per run | 0 | 10 (500 labelled only) | 58 (full history) |
| Decisions changed vs rules (1,000 customers) | 0 | not run | 0 |
| Planted decisions right | 130/130 | not run | 130/130 |

Model: GPT-6.2-Sol on Azure, 3 repeats per model method; the spread is shown in
brackets and accuracy did not vary between repeats. model_only ran on the 500
labelled transactions only, because the full 394k-row history would need thousands of
calls; its cost is scaled to 10k. Hand-labelled accuracy for the model methods was not
run separately.

\* Costs use the adapter's placeholder price: `MODEL_PRICE_PER_MTOK` was not set.
The ratio between methods holds; the dollar figures are to be re-run at the real price.

## Decision

Hybrid is the default (`mode: hybrid, confidence_threshold: 0.8` in `usecase.yaml`).
It matches rules on our own data (100%, 0 decisions changed, 130/130 planted) and
lifts unseen wording from 53% to 100%, which is the risk on the judges' and the other
team's data, for about $0.05 per 10k transactions. model_only is ruled out: it is
less accurate on the labelled set (96%) and about 130 times the cost. We would drop to
rules_only if no model is available (hybrid falls back to rules), or if the other
team's data shows rules alone already clear 90% with margin.

## What failed

- **A stale data folder hid a generator bug and inflated our score.** The first
  hand-labelled pass disagreed with the key on 20%, and the rules still scored 100%
  against that key: they had learned the same suffix quirk the generator had. Now we
  regenerate before every eval.
- **The first model comparison was not a comparison.** It ran with no model provider,
  so model_only and hybrid fell back to rules (0 model calls, "14%" model_only accuracy
  from the fallback). Those rows were discarded and re-run with GPT-6.2-Sol.
- **model_only lost to rules on our own data** (96% vs 100%): rules exploit the
  structured prefixes and the account and employer lookups, which a model reading one
  description at a time does not have.

## Open questions

- How well do the rules hold on the other team's generator, where merchant names and
  wording differ?
- Is a model needed in categorisation at all, or only in the pre-underwriting agent
  (source of large credits, injection-laden descriptions)?
