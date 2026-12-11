# Banking workflows in the Studio

Create a use case through the normal setup screen. Retail Banking is offered alongside the existing business areas; no banking workflow is created or selected automatically. There is no separate Syndicate page and no locked banking canvas.

## Start locally

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m usecase.studio_api
```

To load model configuration from `.env` when `uv` is available:

```powershell
uv run --env-file .env python -m usecase.studio_api
```

In another terminal:

```powershell
cd frontend/roizor-studio
npm install
npm run dev
```

Open http://127.0.0.1:5173. Keep both processes running. The API listens on 127.0.0.1:8000 and Vite proxies `/api/syndicate` to it. Local sign-in remains a prototype identity, not backend authentication. Restart the backend after changing its Python code.

## Build your workflow

1. Open `/new`, choose the use-case kind (Decision Intelligence suits the home-loan decision), then select **Retail Banking** as the business area.
2. Fill in the goal, decision and approver using the existing setup form. Continue to the Studio.
3. Select a subject area and choose **Show its blocks**. Banking subjects cover transactions; affordability; intent and relationships; and credit policy and approval. Their details show banking KPIs, field names and source tables.
4. Drag or add the blocks you need. To add blocks from another subject area, use the existing change-subject control. Previously added canvas nodes remain in place.
5. Connect the blocks from the Trigger using normal output connections. Move, rename, remove, disable or configure nodes through the original canvas and properties panel. Categorisation mode and confidence are configured on the categorise_transactions node.
6. Click **Test run** to open the run panel. Choose the existing generated dataset and whether to enable the backend-configured model. Click **Test run** again after changing those options, if necessary.
7. Select a node to edit it and inspect its recorded output below the properties. Open **Runs** for logs and **Report** for exported customer decisions and evidence.

A new banking draft starts with just the Trigger. No banking blocks are inserted automatically. Saved user-created workflows remain editable. The untouched automatic draft from the former fixed-page integration is ignored so the normal setup screen opens instead.

## Execution follows the canvas

The browser submits its graph, block settings, selected dataset and model option. The API validates the graph, orders connected steps, binds known banking input/output ports and writes a per-run `workflow.json`. The existing Python runner executes that specification. `usecase/usecase.yaml` remains available for CLI runs and is not used as a substitute for the canvas.

You may run a small workflow, such as Trigger → Validate data, without adding every block. For downstream blocks, required upstream producers must be added and connected by the user. Missing dependencies produce a clear request error; the API never inserts them.

For a complete home-loan workflow, the relevant blocks are validate_data, categorise_transactions, compute_kpis, detect_intent, build_graph, pre_underwrite, policy_guard and approval_gate, followed by an officer Approval step and optionally send_offer. Pre-underwriting needs both intent and graph producers upstream. This is guidance for composition, not an automatically loaded template.

Current execution supports one Trigger, implemented banking blocks, officer Approval steps and normal output connections in an acyclic graph. At most one instance of each implemented banking block is supported. Disabled steps are omitted; downstream blocks that depend on them must be adjusted. Unsupported sample-only blocks, failure branches, cycles, disconnected nodes and missing dependencies report errors instead of running another workflow. Trigger schedules are not activated by Test run.

Every Test run is an unattended dry run. Its recorded Approval step remains pending and its sender only previews files. After the run, a separate explicit action in Report can approve selected versions and write local outbox files. Model-only categorisation requires enabling model access.

## Approve selected offers and write to outbox

1. Connect `approval_gate` → an enabled officer **Approval** → `send_offer` on your canvas, with `policy_guard` upstream. The API requires the supplied policy to have been checked.
2. Complete **Test run**, then open **Report → Offer approval & outbox**. Restart the backend after installing this change and complete a new Test run to create its stored approval batch.
3. Select individual offers or **Select this page**. Selection is retained across pages. Click a customer to inspect policy clauses and evidence.
4. Click **Review selected offers**. Check the amounts, rate bands and exact decision versions, then enter the reviewer name or email.
5. Click **Approve selected offers and write to outbox**. Only the selected offers are written to the repository's `outbox/` folder. The result shows written files and any failures.

There is no need to edit `approved=true/false` or run the pipeline again. This action records `approved=true`, the matching `approved_version`, reviewer, approval time, run ID and batch version in each written file. Files already written by a live CLI run need no manual flag changes either. A Test run alone does not create offer files.

The browser submits customer IDs and decision versions, never replacement terms. The backend uses its full stored batch, verifies its fingerprint and asks the real `send_offer` block to recompute each selected decision version before writing anything. The batch fingerprint also binds the evidence, dataset metadata and sender settings. Failed, incomplete, active and superseded runs cannot be approved. A newer successful guarded run supersedes earlier batches.

Approval receipts are saved under `runs/studio/<run-id>/approvals/`; the immutable source snapshot is `approval_batch.json` beside that folder. Each file is replaced atomically. A batch can partially succeed when individual file writes fail: refresh, select the failed rows and review them again to retry. Repeating a successful request leaves matching, already-written files untouched; a changed or missing previously written file requires a new batch. A newly approved batch may replace an older file for that customer, as stated in the confirmation.

Approval is separate from the historical dry-run step statuses in Runs. It does not call a model, rerun underwriting or deliver messages to customers. Reviewer identity uses the existing local prototype session and an editable name/email field; it is self-declared, not verified officer authentication. Backend restart clears in-memory run/review state, so create a new Test run before approving again; existing files and receipts remain on disk.

The UI uses the existing Card, Button, Badge and TextField components. `GET /api/syndicate/runs/<id>/offers` returns the review batch, and `POST /api/syndicate/runs/<id>/offers/approve` accepts only `batch_version`, `reviewer` and an `offers` list containing `customer_id`/`decision_version` pairs.

## Configure a model in the existing UI

Select **Enable configured model** in Test run settings. The UI checks the local backend:

- If a provider and its required settings already exist, the existing form fields show the provider/model and mask API keys. Existing keys are never sent back to the browser. **Edit model settings** allows an update; leaving a configured key blank preserves it.
- If configuration is missing, choose a provider, enter a model/deployment name and fill in the required fields. OpenAI and Anthropic use an API key; Azure also needs its HTTPS endpoint; Foundry also needs its resource name. Bedrock uses the backend AWS profile/default credential chain instead of an API key.
- Select **Save model settings**. Values entered through the UI remain in backend process memory for this server session. They are not written to `.env` or browser storage. Entered credential fields are cleared after saving, cancelling or disabling the checkbox.
- Saved settings are checked for presence and format, not authenticated by a model request. Model calls occur during Test run only. Provider SDK dependencies and valid credentials are still required.

The bridge also loads supported plain `KEY=value` settings from the repository's `.env` at startup. Existing process environment values take precedence. Restarting the backend discards UI-entered overrides and reloads that environment/`.env` configuration. Model changes are blocked while a pipeline run is active. Disabling the checkbox keeps configuration but runs without a model.

This uses the existing Select, TextField and Button components inside Test run settings; it adds no new model-configuration page or UI component.

## Results

Each run writes `runs/studio/<run-id>/workflow.json` and `results.json`, plus the normal runner audit and spend records. Predictions include customer decisions when pre-underwriting or policy guard runs, and labelled transactions when categorisation runs. A validation-only workflow has no customer predictions. Output previews are bounded; full exported predictions remain on disk.

Runs show actual status, timings, logs and failures. Report shows actual exported totals and evidence, not accuracy scores. The API never reads the evaluation key. Run history is retained in memory for the latest 20 runs and resets when the backend restarts.

## Integration files

| File | Behaviour |
| --- | --- |
| `usecase/studio_api.py` | Validates and compiles the user's canvas, executes it using the existing runner, and serves real reports. |
| `usecase/studio_approval.py` | Freezes guarded offer batches, validates exact-version selections, previews the real sender, then records approval receipts and atomically writes selected local offer files. |
| `usecase/studio_model.py` | Reads supported environment settings, returns credential presence without secrets, validates session configuration and redacts configured credentials from API responses. |
| `usecase/model.py` | Runner model factory; switches an Azure deployment to Chat Completions when Responses returns empty zero-token output. Reuses the shared validation, repair, timeout and budget behavior. |
| `src/data/taxonomy.ts` | Adds optional banking business and subject areas to the original catalogue. |
| `src/data/syndicate.ts` | Banking block definitions, editable categorisation settings and KPI descriptions. |
| `src/pages/Studio/index.tsx` | Original editable Studio, with banking Test run, Report and Runs connected to the backend. |
| `src/components/studio/BankingPanels.tsx` | Run settings, logs, predictions, evidence, output previews and selected-offer review/approval within the Studio. |
| `src/lib/useSyndicate.ts` | Submits the user's graph and polls real status. |
| `src/lib/syndicate.ts` | API payload types and request handling. |
| `vite.config.ts` | Local development API proxy. |

Non-banking sample use cases continue using the original simulated runs. No changes to `contract/` are required.
