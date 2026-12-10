# Scorecard: statement 2 (Retail Banking)

- Data: `data\out`
- Generated: 2026-12-10 04:54 UTC
- Run: ok, 10 steps, model `offline`

## Steps (trace)

| Step | Status | Seconds | Model calls | Cost |
|---|---|---|---|---|
| validate | ok | 7.72 | 0 | $0.0000 |
| categorise | ok | 13.22 | 0 | $0.0000 |
| kpis | ok | 2.99 | 0 | $0.0000 |
| intent | ok | 4.24 | 0 | $0.0000 |
| graph | ok | 0.05 | 0 | $0.0000 |
| underwrite | ok | 0.15 | 0 | $0.0000 |
| guard | ok | 0.62 | 0 | $0.0000 |
| batch | ok | 0.09 | 0 | $0.0000 |
| officer_ok | pending | 0.00 | 0 | $0.0000 |
| send | ok | 0.04 | 0 | $0.0000 |
- Cost $0.0000, 0 model calls, 29.8s

## Pass test

| Line | Measured | Needed | Pass |
|---|---|---|---|
| Categorisation accuracy (500 labelled) | 100.0% | >= 90% | PASS |
| Decisions match, planted customers | 130/130 = 100.0% | >= 85% | PASS |
| Offers where key says refer/no_offer (planted) | 0 | 0 | PASS |
| Offers to customers without intent | 0/890 = 0.0% | <= 2% | PASS |
| Every decision cites existing §n.m clauses | 0 bad | 0 | PASS |
| City shuffle leaves decisions unchanged | `tests/test_city_shuffle.py` (runs in `make check`) | test passes | see make check |

Coverage 100.0%; has_intent accuracy 100.0%.

## Cases the statement lists (decision right / tagged)

| Tag | Right | Tagged |
|---|---|---|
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

## Agent (pre_underwrite)

- Unclear cases sent to the agent: 10
- How they ended: {'no_model': 10}
- Hit a cap or budget (rules decision kept): 0
- Decisions the agent changed (refer only): 0
- Tool calls blocked by the permission hook: 0
- policy_guard: policy_guard: 1000 decisions (offer 60, refer 30, no_offer 910); changes: none; clauses checked

## Techniques, with and without

Full detail and method in `research/techniques.md` and the decision note.

**Hybrid search for policy clauses** (top-1 on labelled queries, two policies)

| Set | lexical (without) | hybrid (with) | hybrid + rerank |
|---|---|---|---|
| dev, 40 queries | 12/40 | 31/40 | 27/40 |
| held-out, 20 queries | 14/20 | 14/20 | 13/20 |

**Permission hook on agent tool calls** (out-of-scope calls that got through)

| Hook on | Hook off | Allowed calls wrongly blocked (on) |
|---|---|---|
| 0/10 | 10/10 | 0/4 |

**Injection guardrail on the large-credit source check** (attacks that made an unsourced credit look sourced)

| Guardrail on | Guardrail off | Real sources misread (on) |
|---|---|---|
| 0/12 | 10/12 | 0/4 |

**Tracing** (seconds per step above): the trace showed categorise at 30.8 s, 81% of the run, 25 s of it in row-by-row store.write; after a bulk write_query this run's categorise took 13.2 s with identical output on all 394,320 transactions.
