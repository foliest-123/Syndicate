# validate_data

Validate the Statement 2 banking tables and metadata before downstream processing.
This block performs data-quality checks only; it does not infer transaction
categories or make credit decisions.

## Inputs

No pipeline payload. Read raw tables and metadata through the injected `ctx.store`.

## Outputs

- `valid: bool`: false when actual validation issues are found; warnings alone do
  not make the data invalid.
- `issues: list[str]`: actionable failures in available data.
- `warnings: list[str]`: checks unavailable through the supported Store API.

## Reads and writes

Reads the seven required `raw.*` tables and `ctx.store.meta`. The block is
read-only and makes no model calls.

## Checks

- Required tables and required columns, required values, identifiers, duplicates,
  enums, numeric values, and dates. `SCHEMA.md` documents no optional columns;
  unknown columns are retained and ignored. This follows the block request and
  differs from SCHEMA.md's general no-extra-columns rule.
- Customer, employer, account, bureau, transaction, and label-queue references.
- Account ownership coverage, joint holders, account opening dates, and
  `months_with_bank`.
- Transaction history window, per-account ID order and balance reconciliation,
  descriptions, salary consistency, and own-transfer pairs.
- Bureau summary coverage and bureau-loan keys, references, bank-account matches,
  joint holders, repayment history, and applicable end-date requirements.
- Required metadata keys and numeric types, bank pool, and month-end
  `as_of_date`. A policy parser, clause index, and search helper are covered by
  unit tests, but the block cannot invoke them on the required root-level policy
  because Store does not expose it. The block returns an issue and
  `valid=False` because policy validation is mandatory before inference.

## Limitations

- `Store.documents(folder)` only serves folders registered by `Store.load_dir()`;
  it does not register or expose Markdown files at the data-directory root. The
  required root `credit_policy.md` is therefore unavailable to this block.
- Because the policy is unavailable through Store, runtime metadata comparison
  and policy indexing/search cannot be completed. The helper functions operate
  only on text supplied to them; the block does not read policy files directly.
- The Store has no document search API. The local deterministic clause search
  helper is not framework-wide search and is not used at runtime without the
  source policy. Search helper tests use synthetic policy text.
- The Store reports mapped table names but does not retain original source paths
  or extensions. Required filenames cannot be independently verified after
  loading; `Store.load_dir()` maps root CSV and Parquet files by filename stem.
- Category quotas cannot be counted because raw transactions and the label queue
  do not contain authoritative category labels, and templates are not loaded into
  the Store.
- Two-decimal source formatting cannot be confirmed after numeric CSV inference
  removes the original text tokens.
- Employer changes cannot be attributed by date because the schema has no dated
  employment history.
- Repayment attribution cannot prove an exact loan match because bureau rows have
  no loan identifier or start date. The check uses available account, holder,
  month, product-like description, and payment evidence.
- Transactions on joint accounts cannot always be assigned to an individual
  holder; salary and business-income checks account for this ambiguity.

Warnings do not affect `valid`. The unavailable mandatory root policy is an
issue, so the block fails closed rather than claiming full validation.

## Verification

The policy parsing, comparison, and local clause-search helpers are tested with
synthetic policy text; tests cannot provide the real root document through the
current Store contract. In this workspace, `uv` is not installed/on PATH and WSL
returns `Wsl/E_ACCESSDENIED`; therefore pytest, Ruff, and mypy were not executed.
`make` is also unavailable. `git diff --check` passed with Git line-ending
conversion warnings.

The current runner records a block step as `ok` and continues regardless of a
returned `valid=False`. Enforcing a pipeline stop requires a runner change, which
is outside this block's permitted file boundary.
