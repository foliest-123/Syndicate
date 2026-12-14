# Research: how should transactions be categorised?

- Data: `out` (seed 42); model: configured

| Method | Accuracy (500 labelled) | Cost per 10k txns | Model calls | Decisions changed vs rules | Planted right |
|---|---|---|---|---|---|
| rules_only | 100.0% | $0.0000 | 0 | 0 | 130/130 |
| model_only (500 labelled only) | 96.0% (min 96.0%, max 96.0%) | $6.6598 (min 6.6381, max 6.6926) | 10 (min 10, max 10) | not run (full history exceeds the budget) | - |
| hybrid | 100.0% (min 100.0%, max 100.0%) | $0.0514 (min 0.0512, max 0.0515) | 58 (min 58, max 58) | 0 (min 0, max 0) | 130 (min 130, max 130)/130 |

## Hard set (60 descriptions: 30 SCHEMA examples, 30 new merchants and phrasing)

| Method | Accuracy | SCHEMA wording (30) | New wording (30) | Model calls | Cost |
|---|---|---|---|---|---|
| rules_only | 76.7% | 100.0% | 53.3% | 0 | $0.0000 |
| model_only | 100.0% (min 100.0%, max 100.0%) | 100.0% (min 100.0%, max 100.0%) | 100.0% (min 100.0%, max 100.0%) | 2 (min 2, max 2) | $0.0425 (min 0.0420, max 0.0428) |
| hybrid | 100.0% (min 100.0%, max 100.0%) | 100.0% (min 100.0%, max 100.0%) | 100.0% (min 100.0%, max 100.0%) | 1 (min 1, max 1) | $0.0146 (min 0.0135, max 0.0156) |
