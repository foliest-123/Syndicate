# build_graph

Status: implemented. Owner: Anusha (P1; M1 backup).
This documentation update reviewed the source only; no tests or pipeline runs were performed.

## Goal of the module

Build a deterministic knowledge graph describing customers, their accounts,
employers and bureau loans. Downstream blocks can inspect relationships without
reconstructing joins or guessing who holds a joint account.

## Implemented responsibilities

- Read the four declared raw tables and validate required identifiers and value conversions.
- Create customer, account, employer, loan and lender nodes with prefixed IDs.
- Connect both primary and joint account holders using role-labelled `holds` edges.
- Add employment, loan ownership and lender relationships from supplied records.
- Sort entities and loan rows so the same facts produce deterministic IDs and ordering.
- Report unresolved relationships through context notes/decisions and skip those
  edges rather than creating missing customers or employers.
- Construct `Graph(graph_file)` to check graph validity before returning the result.
- Make no model calls and write no tables or files.

## Files

| File | Behaviour |
| --- | --- |
| `block.py` | Defines the empty input/settings schemas and `graph` output. Loads raw tables, normalises strings, dates and amounts, creates sorted nodes and edges, reports unresolved references and validates the resulting graph. |
| `manifest.yaml` | Declares raw-table dependencies, the `GraphFile` output, no writes and no approval requirement. |
| `test_block.py` | Contains checks for relationships and joint holdings, deterministic loan ordinals, excluded extra columns, native date/Decimal values, unresolved references, missing tables and duplicate IDs. |

There is no separate constants or helper module in this block's current folder.

## Inputs and outputs

Input: `{}`. Read the following tables through `ctx.store`:

| Table | Columns read |
| --- | --- |
| `raw.customers` | `customer_id`, `employment_type`, `employer_id` |
| `raw.accounts` | `account_id`, `customer_id`, `type`, `opened_on`, `joint_with` |
| `raw.employers` | `employer_id`, `name`, `sector` |
| `raw.bureau_loans` | `customer_id`, `lender`, `product`, `monthly_payment`, `end_date` |

Output: `graph: GraphFile`, containing `nodes` and `edges`.
A node has `id`, `type` and `props`; an edge has `source`, `target`, `type` and `props`.

| Node type | ID format | Stored properties |
| --- | --- | --- |
| Customer | `customer:<customer_id>` | `customer_id`, `employment_type` |
| Account | `account:<account_id>` | `account_id`, `type`, `opened_on` |
| Employer | `employer:<employer_id>` | `employer_id`, `name`, `sector` |
| Loan | `loan:<customer_id>:<ordinal>` | `product`, `monthly_payment`, `end_date` |
| Lender | `lender:<name>` | `name` |

Loan ordinals start at zero for each customer after sorting by lender, product,
end date and monthly payment. Identical loan rows remain separate ordinal nodes.
Ordinals are deterministic for an unchanged dataset; adding or changing loan rows
can change them.

## Settings

None. Empty input and settings payloads reject unexpected fields.

## Graph relationships

| Relationship | Direction | Meaning |
| --- | --- | --- |
| `holds` | Customer → Account | `props.role` is `primary` or `joint`. |
| `employed_by` | Customer → Employer | Customer references the supplied employer ID. |
| `has_loan` | Customer → Loan | Bureau loan explicitly belongs to this customer. |
| `lent_by` | Loan → Lender | Lender named in the bureau-loan row. |

For example, a jointly held account creates these two edges:

```json
[
  {"source": "customer:CU0001", "target": "account:AC0001", "type": "holds", "props": {"role": "primary"}},
  {"source": "customer:CU0002", "target": "account:AC0001", "type": "holds", "props": {"role": "joint"}}
]
```

This is an edge excerpt; the complete `GraphFile` also contains the referenced nodes.

## Current integration considerations

- This block can run independently once its four raw tables are loaded. It does
  not require categorisation, customer KPIs or a pre-existing `graph.json` file.
- Pass its output to `pre_underwrite.graph` and, when desired,
  `approval_gate.graph`. Returning a graph does not itself persist a graph file.
- Unknown relationship targets are logged and their edges skipped. For example,
  a bureau loan with an unknown customer can retain its loan/lender nodes while
  omitting `has_loan`. Run `validate_data` first when such input must stop the pipeline.
- Duplicate node IDs or missing required tables fail. A joint holder equal to
  the primary holder is logged and does not create a duplicate `holds` edge.
- City and arbitrary extra columns are not copied. Joint account ownership does
  not imply joint bureau-loan ownership; no such links are invented.

## Checks to run yourself

These commands were not run during this documentation update.

```powershell
uv run pytest blocks/build_graph/test_block.py
uv run ruff check blocks/build_graph
uv run ruff format --check blocks/build_graph
uv run mypy blocks/build_graph
```
