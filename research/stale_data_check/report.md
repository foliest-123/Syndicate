# Stale-data check: blind labels vs generator labels (14 Dec)

Not the official hand-labelled set (that is `research/hand_label_report.md`). This check, made
with an earlier `research/hand_labels.py` (commit 760a64e), found that `data/out` predated the
per-category merchant pools: 20/100 disagreements before regenerating, 1/100 after.

- Data: `data\out`; 100 of the 500 key-labelled transactions, sampled with seed 2025.
- Labeller saw description, direction, amount, account type, employment type and current employer name; not the generator's category.
- **Disagreement: 1/100 = 1.0%**

| Generator | Hand | Count |
|---|---|---:|
| other_income | own_transfer | 1 |

## Disagreements

| txn_id | Description | Generator | Hand |
|---|---|---|---|
| TX00275031 | `NEFT/SELF SAVINGS DEPOSIT/REF 001907` | other_income | own_transfer |

## Resolution

- **TX00275031** `NEFT/SELF SAVINGS DEPOSIT/REF 001907`: the generator is right. SCHEMA section 5
  says an own_transfer description names the other account; this one names none, so it is
  other_income. The hand label read "SELF" as a transfer. No generator change; the wording is
  a known trap and is kept in the hard set.

## First pass (stale data, fixed)

A first blind pass on a `data/out` built by an older generator disagreed on 20/100. Every
disagreement was a spending debit where the merchant and the reference suffix came from
different categories (`UPI/GROVIA MART/TRIP 47515` labelled travel; `UPI/ROADLY CABS/BROADBAND
DEC25` labelled utilities), because merchants were drawn from one shared pool and the category
followed the suffix. The generator already had per-category merchant pools
(`MERCHANTS_BY_CATEGORY`); the data had not been regenerated. After `make data SEED=42` the
rate fell to 1/100. Lesson: regenerate before every eval, and the 100% categorisation score on
the stale data was the rules learning the same suffix quirk.
