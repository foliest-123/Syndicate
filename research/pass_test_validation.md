# Banking pass-test validation

The implementation changes are written; no tests, builds, model requests or pipeline
runs were executed as part of this update. The existing scorecard is historical
and has not been regenerated. Its 79.2% categorisation figure is not a measurement
of the updated rules or hybrid workflow.

## What changed

- The CLI categorisation step selects hybrid mode at confidence 0.8. User-created
  UI workflows keep their own block settings.
- Specific activity wording is recognised more broadly. Generic MART, MARKET,
  AIR, STORE and similar cues, plus conflicting consumer descriptions, remain
  low-confidence and go to the configured model in hybrid mode.
- Explicit financial payment rules, verified own transfers, direction checks,
  model-response validation and existing budget caps remain in place.
- Rules and model observations discard recognised instruction-like suffixes;
  exported transaction evidence preserves the original description.
- Unavailable models and exhausted budgets produce visible fallbacks. A hybrid
  setting without model calls does not establish model-assisted accuracy.
- New scorecards separate judge measurements from contract/execution diagnostics.
  Judge thresholds and result payloads are unchanged. City invariance remains a
  separately executed repository test, not an automatically claimed evaluator pass.

## Checks for you to run

Run from the repository root. The focused tests use fixtures and FakeModel;
none calls a real provider. The city test includes validation, categorisation,
KPIs, intent, graph construction, pre-underwriting and policy guard. It uses its
own explicit temporary pipeline, so changing local CLI steps does not weaken it.

```powershell
uv run pytest blocks/categorise_transactions/test_block.py tests/test_banking_eval.py tests/test_banking_city_invariance.py
uv run ruff check blocks/categorise_transactions research tests/test_banking_eval.py tests/test_banking_city_invariance.py
uv run ruff format --check blocks/categorise_transactions research tests/test_banking_eval.py tests/test_banking_city_invariance.py
uv run mypy
```

For the Azure API compatibility adapter, a separate offline regression file is
available: `uv run pytest tests/test_usecase_model.py`. It checks that an empty,
zero-token Responses reply switches once to Chat Completions; nonempty or billed
Responses replies retain normal parsing/repair and usage accounting. The runner
and Studio share this adapter without modifying `contract/`.

The city test checks a true permutation of six distinct existing city values,
complete identical decision records, expected offer/referral/rejection outcomes,
and identical city-free model requests. It covers offline fallback and a
scripted hybrid model independently. No answer key is generated or loaded by it.

Scorer cases include 450 versus 449 correct labels; 111 versus 110 planted
matches; exactly 2% versus more than 2% false offers; a single unsafe planted
offer; missing records; +/-5% offer boundaries and exact rate bands; and malformed,
empty or nonexistent policy citations. Fixture-only scorer keys never enter inference.

## Measure development and held-out performance separately

After configuring `.env` with the provider, model and normal spending cap, run:

```powershell
uv run --env-file .env python -m research.eval --data-dir data/out --results-out research/development_results.json --out research/development_scorecard.md
```

This command uses real model access when configured and can incur cost. The UI's
session-only model settings are not shared with this separate CLI process.

For a separate seed, create a separate dataset folder rather than overwriting
`data/out`, then score it using separate output files:

```powershell
uv run python data/generate.py --seed 73 --out data/heldout_73
uv run --env-file .env python -m research.eval --data-dir data/heldout_73 --results-out research/heldout_73_results.json --out research/heldout_73_scorecard.md
```

Keep that dataset's labels out of rule/prompt development. A different local seed
is a regression check, not proof of generalisation to another team's dataset.
Only the evaluator may load its answer key, after inference has completed.

Success requires all judge criteria plus successful inference and valid output.
For 500 labels, at least 450 must match; for 130 planted customers, at least 111
must match. No unsafe planted offers are allowed. Every predicted customer must
have nonempty clauses from the supplied policy. Run the city test independently.
Report the measured accuracy, unsafe offers, no-intent offer rate, citation checks,
model-call count, spend and runtime, without claiming hidden-data success.
