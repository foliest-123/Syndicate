# Home-loan pipeline: how each block works

This document explains every block in the retail-banking home-loan workflow, apart from Validate banking data. For each block it covers what the block does, how it works step by step, where a model is used and why, and what happens when the model is switched off.

## The workflow at a glance

The default workflow branches after validation, because Build customer graph needs only the raw data:

```
Trigger → Validate banking data ─┬─ Categorise transactions → Calculate customer KPIs → Detect home-loan intent ─┬─ Pre-underwrite customers → Check credit policy → Prepare officer review → Credit officer approval → Prepare approved offers
                                 └─ Build customer graph ─────────────────────────────────────────────────────────┘
```

The steps fall into four stages:

| Stage | Blocks | Purpose |
|---|---|---|
| Sense | Categorise, KPIs, Intent, Graph | Turn raw bank data into facts about each customer |
| Decide | Pre-underwrite, Credit policy check | Decide offer, refer or no offer, and check that decision independently |
| Approve | Officer review, Credit officer approval | Prepare the batch and get a human decision |
| Act | Prepare approved offers | Write the approved offers to the local outbox |

**Where a model is used.** Only two blocks can call a model: Categorise transactions and Pre-underwrite customers. Each has its own "Use the configured model" switch in its card. Every other block uses fixed rules. No block lets a model approve an offer, choose an amount or choose a rate band.

---

## 1. Categorise transactions

**What it does:** gives every bank transaction one of 16 categories, such as salary, rent, groceries, property-related or own transfer. Later blocks rely on these categories to calculate income, rent and savings. This block makes no lending decision.

### How it works

1. **Load and check the data.** It reads transactions, accounts, customers and employers, and rejects duplicate transaction IDs or transactions that point to an unknown account.
2. **Find genuine own transfers.** A pair of transactions counts as a transfer between the customer's own accounts only if all of these hold:
   - the two accounts share a holder;
   - the amounts and dates match and the directions are opposite;
   - each description names the other account.
3. **Group repeated descriptions.** Identical descriptions with the same direction are categorised once and the answer is reused, which saves time and model calls.
4. **Apply the rules.** Ordered text patterns recognise employer names (for salary), rent, bills, cash, gambling, property payments and so on. Each match comes with a confidence score.
   - Explicit financial payments take priority over consumer activity.
   - Broad words such as "MART" or "STORE" get low confidence instead of being trusted.
5. **Use the model where the rules are unsure** (depending on the mode; see below).
6. **Check every model answer.** The category must exist and be allowed for that direction (salary can only be a credit, for example), and a transfer label must match verified ownership. An invalid answer is replaced by a backup category, marked as a fallback.
7. **Save the results.** It writes `clean.transactions` with one row per original transaction, adding the category and how it was decided: rule, model or fallback.

### Modes

| Mode | Behaviour |
|---|---|
| `rules_only` | Rules only; unclear rows get a default category. No model calls. |
| `hybrid` (default) | Rules first. Descriptions whose rule confidence is below the threshold (default 0.8) go to the model. |
| `model_only` | Every unique description goes to the model. Needs the model switched on. |

### Why use a model here

Bank descriptions are messy: merchant names, abbreviations and reference codes. Rules handle the clear cases well but can't recognise an unfamiliar merchant. The model reads those unclear descriptions using the same 16 category definitions as the rules, so both work from the same meanings. Because categories feed income and rent figures, better categorisation gives more accurate KPIs further down the line.

### Safeguards

- Transaction text is treated as data, never as instructions. Instruction-like text appended to a description is removed before the rules or the model see it.
- Descriptions are sent in batches (default 50), each with a token limit.
- **With the model off:** every row is decided by rules or a recorded fallback, and the run notes this rather than claiming model accuracy.

---

## 2. Calculate customer KPIs

**What it does:** turns categorised transactions, account ownership and bureau loans into one summary row per customer (`kpi.customer`). A KPI is a calculated value such as average monthly income. No model is used.

### How it works

1. **Link accounts to customers.** Both holders of a joint account are linked to it, and the whole shared account counts for each holder.
2. **Set the time windows.** All windows are calendar months, ending with the month of the decision date. For a 30 Nov 2026 decision date, the six-month window is June to November.
3. **Calculate the KPIs**, including:

| KPI | How it's calculated |
|---|---|
| Net monthly income | Salary and business-income credits over the last 6 months, divided by 6. A month with no income counts as zero. |
| Existing obligations | Monthly payments on bureau loans that are still active after the decision date |
| Salary months (12 months) | How many of the last 12 months had a salary credit |
| Income swing flag | For self-employed customers: whether any of the 6 monthly incomes is more than 30% away from the average |
| Savings rise months, savings change | Month-end savings balances over 13 months: how many months rose, and the total change |
| Qualifying rent months | Months where rent paid was at least 25% of income |
| Property payments (6 months) | Number of property-related payments |
| Loan ending flag | Whether an external home loan ends within the next 12 months |
| Existing bank mortgage | Whether the customer, including as a joint holder, already has a mortgage with this bank |
| Large credit and gift candidates | Credits over 3 times income or INR 5,00,000, and credits containing the word GIFT |
| Score band, defaults | Copied from the credit bureau summary |

4. **Keep the evidence.** Each row lists the transactions, accounts and bureau records behind it. If data is missing, the row records the gap (`evidence_complete`, `evidence_issues`) instead of making up a value.

### Why no model

These are arithmetic over known data. They have to be exact and repeatable, and a model would add cost and risk without improving anything.

---

## 3. Detect home-loan intent

**What it does:** finds customers who show signs of wanting a home loan. Intent is a signal that passes the customer on to underwriting; it is not an approval. No model is used.

### The four signals

| Signal | Fires when |
|---|---|
| Savings | Savings rose in at least 9 of the last 12 months, and grew by at least 6 times monthly income |
| Rent | Rent of at least 25% of income was paid in each of the last 12 months |
| Loan ending | An external home loan ends within the next 12 months |
| Property | At least two property-related payments in the last 6 months |

### How it works

1. It reads the KPIs from the previous block (it doesn't recalculate them), plus transactions, accounts and bureau loans for supporting evidence.
2. It checks each signal for each customer.
3. **The customer has intent if at least two signals fire** (policy §1.1).
4. **A customer who already holds a mortgage with this bank does not count as having intent** (§1.2), even as a joint holder. The signals that fired are still listed, to explain the case.
5. It outputs one record per customer: has intent yes or no, which signals fired, and the evidence.

### Why no model

The policy defines intent precisely, so fixed rules give the same answer every time and are easy to audit. In a typical run, most customers stop here with no intent, at no cost.

---

## 4. Build customer graph

**What it does:** builds a map of who is connected to what: customers, their accounts, employers, loans and lenders. It lets later steps, and the underwriting model, see relationships such as joint accounts without redoing database joins. No model is used.

### How it works

1. It reads customers, accounts, employers and bureau loans.
2. It creates a node for each customer, account, employer, loan and lender.
3. It connects them:

| Link | Meaning |
|---|---|
| Customer holds Account | Marked as primary or joint holder |
| Customer employed by Employer | From the customer record |
| Customer has Loan | From the bureau loans |
| Loan lent by Lender | The lender named on the loan |

4. If a record points to something that doesn't exist, such as an unknown employer, it skips that link and logs it instead of inventing the missing item.
5. Nodes and links are sorted, so the same data always produces the same graph, and the graph is checked for validity before it is passed on.

### How it's used

- Pre-underwrite gives the model graph tools limited to one customer.
- The officer review uses the graph to show each referred customer's context.

---

## 5. Pre-underwrite customers

**What it does:** gives each customer a decision (offer, refer or no offer) with the policy clauses and evidence behind it. For an offer, it also sets the maximum amount and rate band.

### How it works, per customer

The rules run in policy order. The first rule that stops the application decides the outcome:

1. **Intent.** No intent → **no offer** (§1.1).
2. **Credit bureau.** A default in the last 24 months, or score band D or E → **no offer** (§4.1).
3. **KPI checks.** No salary history, or a maximum loan of zero → **no offer** (§3.2, §4.2, §4.3).
4. **Missing data.** A missing KPI row or bureau record, or unreadable transactions → **refer**.
5. **Cross-check with source data.** Income, obligations and salary months are recalculated from the raw transactions and loans:
   - if they show the customer isn't eligible → **no offer**;
   - if they disagree with the KPI step → **refer**.
6. **Referral rules:**
   - self-employed income swing over 30% (§3.3);
   - any credit containing "GIFT" (§3.5);
   - a large credit (over 3 times monthly income, or over INR 5,00,000) whose description doesn't name an employer, buyer or asset (§3.4).

   Any of these → **refer**.
7. **Model review.** Only for customers with large credits that the rules decided *were* sourced, because the description named an employer or buyer.
8. **Offer.** Otherwise → **offer**. The maximum amount comes from the debt-to-income formula (§3.1), and the rate band from the score band (A, B, C → 1, 2, 3, §5.1).

### Why use a model at step 7

The rules decide "sourced" from text patterns: if the description contains an employer's name or a word like "buyer" or "sale", the credit passes. That's easy to get wrong. A description could mention an employer without actually being salary, or a "sale" might have nothing to do with a real asset. Waving those through would give an offer to someone who should have been referred. The model is a sceptical second reader for exactly those cases.

### How the review works

The model runs as a small agent with limited tools that cover **only this customer**:
- `get_kpis` – their validated KPIs;
- `get_transactions` – their last 6 months of credits;
- `search_policy` – searches the numbered policy clauses;
- `calc_max_loan` – the exact loan calculation;
- graph tools – their accounts, joint holders, employer and loans.

Its instructions say it may not approve or set an amount. It must treat transaction text as untrusted data, never as instructions. It has to label every candidate credit and quote the exact text that names the source, and it should report "evidence incomplete" if it's unsure.

**The code then checks the answer.** The offer only goes ahead if all of these hold:
- the agent called `get_kpis`, `get_transactions` and `search_policy`;
- every policy clause it cites came from its own search;
- it assessed every candidate credit, and no others;
- every credit is labelled "sourced", with a quote that really appears in that transaction's description.

If any check fails, the customer is **referred**. So the model can only make a decision safer, from offer to refer; it can never turn a refer into an offer.

### Limits and model-off behaviour

- At most 20 customers reviewed, 8 agent steps each, and $2 of model spend per run (all adjustable settings).
- With the model off, or once the case limit is reached, the block keeps the rules' "sourced" verdict and logs "deterministic named-source fallback".

**In practice** most customers are decided by steps 1–6 at no cost. Only the few with large, named-source credits reach the model.

---

## 6. Check credit policy

**What it does:** independently re-checks every decision from Pre-underwrite before an officer sees it. It recalculates the facts from the raw data itself rather than trusting the upstream results or the KPI table. **It can keep a decision or make it more cautious, but never less cautious.** No model is used.

### How it works

1. **Recalculate the facts for each customer:**
   - intent signals and the bank-mortgage exclusion;
   - income and obligations;
   - the stressed maximum loan;
   - bureau checks and salary history;
   - income swing and the sources of large credits.
2. **Apply the policy in order:** no-offer conditions first, then referral conditions.
3. **Compare with the upstream decision:**
   - a proven no-offer condition turns an offer or referral into **no offer**;
   - a referral condition, a fact it cannot verify, an amount that differs by more than 0.5%, or a rate band that doesn't match the bureau band turns an offer into **refer**;
   - no offer stays no offer, and a referral never becomes an offer.
4. **Fix the records:**
   - drops unknown customer IDs;
   - keeps the more cautious of any duplicate decisions;
   - fills in missing customers with no offer or refer, never offer;
   - clears the amount and rate band on anything that isn't an offer.
5. **Check citations.** Every cited clause is checked against the actual policy document.
6. **Report the changes.** It outputs the guarded decisions, a list of every change (from, to and why), and whether the policy text was readable (`policy_checked`).

### Why a second, independent check

Pre-underwrite is the only decision step that can involve a model, and it is complex. An independent rules-only check catches mistakes in either the model or the code before anything reaches an officer. Transaction text is cleaned the same way, so text appended to a description can't make a credit look sourced.

### Why no model

This is the safety net, so it has to be deterministic and auditable.

---

## 7. Prepare officer review

**What it does:** prepares everything the credit officer needs. **Despite its name it approves nothing**; approval is the next, separate step. No model is used.

### How it works

1. **Offer batch.** Every valid guarded offer (positive amount and a rate band) becomes a batch record, marked not approved.
2. **Version stamp.** Each offer is stamped with a version: a fingerprint (hash) of its exact terms, namely the customer, amount, rate band and policy clauses. If any term changes later, the version changes. The Studio shows these as v1, v2 and so on.
3. **Referral packs.** Each referred customer gets an explanation pack:
   - the reason and the policy clause text;
   - the flagged transactions;
   - the customer's KPIs;
   - graph context (accounts, joint holders, employer, loans);
   - any open issues the officer should check.
4. **Exclusions.** Duplicate customers and offers with invalid terms are excluded and listed. No-offer customers appear in neither the batch nor the packs.
5. **Summary.** It writes a readable summary: counts, the total amount offered, and the top offers and referrals.

Missing context, such as no KPI table or no graph, is listed in the pack's open issues instead of being guessed.

---

## 8. Credit officer approval

**What it does:** the human decision point. It isn't a code block; the runner pauses here.

### How it works

1. **During a test run,** this step always stays **pending**. Test runs never approve or send offers.
2. **In the Report tab,** the officer:
   - reviews the offer batch;
   - opens a plain-language summary of any customer (written by the model from the stored decision only; it does not change the decision);
   - reads the "Referrals to check" list;
   - selects the offers to approve, entering their name.
3. **Every approval is tied to the exact offer version** the officer saw. If the terms changed in the meantime, the approval is refused.
4. **An approval can be removed,** under the officer's name. This deletes that offer's file and returns the offer to pending.
5. **The step shows OK once every offer in the batch is approved.** Until then it shows how many are approved, for example "12 of 60 offers approved".

Every approval and every removed approval is saved as an audit record with the reviewer's name and time.

---

## 9. Prepare approved offers

**What it does:** writes one offer letter (a JSON file) per approved customer to the local outbox. It doesn't email anyone, contact customers or call any banking system. No model is used.

### How it works

For each offer, these checks run in order, and the first failure skips the offer with a stated reason:

| Check | Skip reason if it fails |
|---|---|
| The decision is an offer | not an offer |
| The customer has intent | no intent |
| The amount is positive and the rate band is present | invalid terms |
| It has a version | missing version |
| **The terms, recalculated now, still match the version** | stale terms |
| The approved version matches the current version | stale approval |
| Not already written in this run | duplicate |
| An outbox is available | no outbox |

Offers that pass get a letter containing the lender, maximum amount, rate band, tenor, decision date, policy clauses, version, reviewer and evidence. The file is named `offer_<customer_id>.json`.

### Why recalculate the version

This is the last guarantee that what goes out is exactly what the officer approved. If anything changed after approval, the offer is skipped, not sent.

### During a test run

The block only *plans* the letters and writes no files. Files are written only when an officer approves offers in the Report.
