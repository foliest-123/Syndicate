# Research: how should transactions be categorised?

- Data: `out` (seed 42); model: NONE (model methods fell back to rules; not a valid comparison)

| Method | Accuracy (500 labelled) | Cost per 10k txns | Model calls | Decisions changed vs rules | Planted right |
|---|---|---|---|---|---|
| rules_only | 100.0% | $0.0000 | 0 | 0 | 130/130 |
| model_only (500 labelled only) | 14.0% | $0.0000 | 0 | not measured (full run exceeds the model budget) | - |
| hybrid | 100.0% | $0.0000 | 0 | 0 | 130/130 |

## Hard set (research/testset/hard_descriptions.csv, 60 descriptions)

| Method | Accuracy | SCHEMA wording (30) | New merchants and phrasing (30) | Model calls | Cost |
|---|---|---|---|---|---|
| rules_only | 75.0% | 100.0% | 50.0% | 0 | $0.0000 |
| model_only | 15.0% | 13.3% | 16.7% | 0 | $0.0000 |
| hybrid | 75.0% | 100.0% | 50.0% | 0 | $0.0000 |
