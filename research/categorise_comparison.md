# Research: how should transactions be categorised?

- Data: `out` (seed 42); model: NONE: model_only and hybrid fell back to rules, so their rows are not a valid comparison

| Method | Accuracy (500 labelled) | Cost per 10k txns | Model calls | Decisions changed vs rules | Planted right |
|---|---|---|---|---|---|
| rules_only | 100.0% | $0.0000 | 0 | 0 | 130/130 |
| model_only (500 labelled only) | 14.0% | $0.0000 | 0 | not run (full history exceeds the budget) | - |
| hybrid | 100.0% | $0.0000 | 0 | 0 | 130/130 |

## Hard set (60 descriptions: 30 SCHEMA examples, 30 new merchants and phrasing)

| Method | Accuracy | SCHEMA wording (30) | New wording (30) | Model calls | Cost |
|---|---|---|---|---|---|
| rules_only | 76.7% | 100.0% | 53.3% | 0 | $0.0000 |
| model_only | 15.0% | 13.3% | 16.7% | 0 | $0.0000 |
| hybrid | 76.7% | 100.0% | 53.3% | 0 | $0.0000 |
