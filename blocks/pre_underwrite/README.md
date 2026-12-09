# pre_underwrite

Status: **implemented**. Owner: Vijay (built on the integration branch; please review and own).

A decision for every customer, in the policy's order, citing the policy in the data folder.

## How it decides

1. **Rules** (from `kpi.customer` and `meta.json` params) decide every customer:
   no intent → `no_offer`; bureau default or score D/E, a salaried month without salary, or a
   maximum loan ≤ 0 → `no_offer`; a self-employed month **more than** 30% off NMI, an unsourced
   large credit, or a gift → `refer`; otherwise `offer` with `floor((0.45 × NMI − obligations) /
   EMI factor)` at 10.5% over 240 months, and band A→1, B→2, C→3. Every rule that fires at the
   stopping stage is cited. A missing bureau row is referred, never guessed.
2. **Citations**: each rule's clause is found with `policy_search.py` (hybrid search, chosen by
   measurement in `research/techniques.md`), so the other team's numbering works.
3. **Agent, only for unclear cases**: instruction-like text in a description, a swing or credit
   within 20% of its threshold, or a joint account. Capped by `agent_max_cases`, `agent_max_steps`
   and `agent_max_cost_usd`. Tools: `get_kpis`, `get_transactions`, `graph_neighbors`,
   `search_policy`, `calc_max_loan`, behind `ToolGuard` (a permission hook that keeps every call on
   the case's own customer and graph neighbourhood). It answers `confirm` or `refer` with clauses
   and txn ids; a self-check rejects clauses not in the policy and txns not the customer's. It can
   never produce an offer. On a cap, budget or model error the rules' decision stands and the
   reason goes into `reviews`.

## Checked

`test_block.py`: 25 tests on a policy numbered differently from ours (rules, order, boundaries,
citations, agent confirm/refer/self-check, permission hook, model error, step and case caps).
On seeds 42, 7 and 2026 the full use case matches the key for 130/130 planted customers.
