/* Real run payloads and local model setup. Existing secrets are never returned. */
export type ModelProviderField = { key: string; label: string; secret: boolean; required: boolean; configured: boolean; value?: string };
export type ModelProvider = { id: string; label: string; default_model: string; fields: ModelProviderField[] };
export type ModelConfiguration = { configured: boolean; provider: string; model_id: string; providers: ModelProvider[]; missing_fields: string[]; storage: string; verification: string; credential_note: string };
export type ModelSetup = { provider: string; model_id: string; fields: Record<string, string> };
export type BankingStep = {
  id: string; block: string | null; title: string; stage: "Sense" | "Decide" | "Approve" | "Act";
  description: string; settings: Record<string, unknown>; configured: boolean;
};
export type BankingWorkflow = { name: string; steps: BankingStep[]; datasets: string[]; warnings: string[]; dry_run: true };
export type BankingStepRun = BankingStep & {
  status: "queued" | "ok" | "failed" | "denied" | "pending" | "skipped" | "disabled";
  seconds: number | null; error?: string | null; model_calls?: number; cost_usd?: number;
};
export type BankingRun = {
  id: string; status: "running" | "ok" | "failed"; started_at: string; finished_at?: string;
  dataset: string; mode: string; use_model: boolean; dry_run: true;
  steps: BankingStepRun[]; logs: string[]; error: string | null; warnings: string[];
  outputs: Record<string, unknown>;
  summary: null | { customers: number; labelled_transactions: number; decisions: Record<string, number>;
    cost_usd: number; model_calls: number; model: string; runtime_s: number | null; complete: boolean; results_path: string | null };
};
export type CustomerDecision = {
  customer_id: string; has_intent: boolean; decision: string; max_amount: number | null;
  rate_band: number | null; deciding_clauses: string[]; evidence: { source: string; id: string; quote?: string | null }[];
};
export type CategorisationMode = "rules_only" | "hybrid" | "model_only";
export type ReviewOffer = CustomerDecision & {
  decision_version: string; status: "pending" | "written" | "approved_pending_write" | "write_failed";
  approved: boolean; approved_version: string | null;
  reviewer: string | null; approved_at: string | null; outbox_path: string | null; write_error: string | null;
  revoked_by: string | null; revoked_at: string | null;
};
export type OfferBatch = {
  run_id: string; batch_version: string | null; can_approve: boolean; reason: string;
  total: number; written: number; pending: number; rows: ReviewOffer[];
  lender: string | null; tenor_years: number | null; as_of_date: string | null; audit_path: string;
};
export type OfferApprovalResult = {
  written_customer_ids: string[]; already_written_customer_ids: string[];
  failed: { customer_id: string; error: string }[]; receipt_path: string | null;
};

export type OfferRevokeResult = { revoked_customer_ids: string[]; receipt_path: string };

/** Streams the model's plain-language summary of one stored decision; resolves when the model finishes. */
export async function streamExplanation(runId: string, customerId: string, onText: (text: string) => void, signal: AbortSignal): Promise<void> {
  let response: Response;
  try { response = await fetch(`/api/syndicate/runs/${runId}/customers/${encodeURIComponent(customerId)}/explain`, { signal }); }
  catch (e) { if (signal.aborted) throw e; throw new Error("Cannot reach the local Syndicate API. Start the Python bridge, then retry."); }
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => ({})) as { error?: string };
    throw new BankingRequestError(body.error ?? `Summary request failed (${response.status})`, response.status);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let text = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    text += decoder.decode(value, { stream: true });
    onText(text);
  }
  text += decoder.decode();
  onText(text);
}

export class BankingRequestError extends Error {
  constructor(message: string, readonly status: number) { super(message); this.name = "BankingRequestError"; }
}

export async function bankingRequest<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try { response = await fetch(`/api/syndicate${path}`, init); }
  catch { throw new Error("Cannot reach the local Syndicate API. Start the Python bridge, then retry."); }
  let body: T & { error?: string };
  try { body = await response.json(); }
  catch { throw new Error("The local Syndicate API is unavailable. Start the Python bridge, then retry."); }
  if (!response.ok) throw new BankingRequestError(body.error ?? `Pipeline request failed (${response.status})`, response.status);
  return body;
}
export type ReferralCheck = { customer_id: string; deciding_clauses: string[]; checks: string[] };
