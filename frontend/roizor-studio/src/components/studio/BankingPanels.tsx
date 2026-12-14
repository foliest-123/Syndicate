import { useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { TextField } from "@/components/ui/text-field";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { bankingRequest, streamExplanation, type BankingRun, type CustomerDecision, type OfferApprovalResult, type OfferBatch, type OfferRevokeResult, type ReferralCheck, type ReviewOffer } from "@/lib/syndicate";
import { decisionReason } from "@/data/syndicate";
import type { ConfigValue, FlowNode } from "@/lib/flow";
import { useSession } from "@/lib/session";
import type { useSyndicate } from "@/lib/useSyndicate";

export type BankingOptions = { dataset: string };
/** The blocks that can call the configured model; each card has its own switch. */
const MODEL_BLOCKS = ["categorise_transactions", "pre_underwrite"];
export type BankingApi = ReturnType<typeof useSyndicate>;

export function BankingControls({ api, options, onOptions }: { api: BankingApi; options: BankingOptions; onOptions: (next: BankingOptions) => void }) {
  return <div className="syndicate__panel"><h2>Test run settings</h2><p>Runs the connected blocks on your canvas. Configure each block in its properties, including whether Categorise transactions and Pre-underwrite customers use the model.</p>
    <fieldset disabled={api.running || api.starting}><legend>Next test run</legend>
      <label>Dataset<select value={options.dataset} onChange={(e) => onOptions({ ...options, dataset: e.target.value })}>{api.workflow?.datasets.map((d) => <option key={d}>{d}</option>)}</select></label>
      {api.workflow && !api.workflow.datasets.length && <p>No generated datasets found under data/.</p>}
    </fieldset><p>Test run does not approve or send offers. After it completes, review the batch in Report to approve selected versions and write local outbox files.</p>
    <Button variant="secondary" size="sm" onClick={() => void api.refresh()}>Refresh connection</Button>
    {api.loading && <p role="status">Loading workflow…</p>}{api.error && <p role="alert">{api.error}</p>}{api.workflow?.warnings.map((w) => <p key={w}>{w}</p>)}
  </div>;
}

/** The model the backend uses; shown in each model-capable block's card. Credentials stay on the server. */
function ModelSettings({ api }: { api: BankingApi }) {
  const [editing, setEditing] = useState(false);
  const [provider, setProvider] = useState("");
  const [modelId, setModelId] = useState("");
  const [credentials, setCredentials] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState(false);
  const configuration = api.modelConfig;
  const selectedProvider = configuration?.providers.find((p) => p.id === provider);
  const currentProvider = configuration?.providers.find((p) => p.id === configuration.provider);
  const formVisible = !!configuration && (!configuration.configured || editing);
  useEffect(() => { void api.loadModel(); }, [api.loadModel]);
  useEffect(() => {
    if (!configuration) return;
    const initial = configuration.providers.find((p) => p.id === configuration.provider) ?? configuration.providers[0];
    setProvider(initial?.id ?? ""); setModelId(configuration.model_id || initial?.default_model || "");
    setCredentials({});
  }, [configuration]);
  const save = async () => {
    setSaved(false);
    const success = await api.saveModel({ provider, model_id: modelId, fields: credentials });
    if (success) { setCredentials({}); setEditing(false); setSaved(true); }
  };
  return <fieldset disabled={api.running || api.starting || api.modelSaving}>
<div className="banking-model-settings">
        {api.modelLoading && <p role="status">Loading model configuration…</p>}
        {api.modelError && <p role="alert">{api.modelError}</p>}
        {api.modelError && <Button variant="secondary" size="sm" onClick={() => void api.loadModel()}>Reload model settings</Button>}
        {!api.modelLoading && configuration?.configured && !editing && <>
          <Badge tone="success">Model configured</Badge>
          <TextField size="sm" label="Provider" value={currentProvider?.label ?? configuration.provider} readOnly />
          <TextField size="sm" label="Model / deployment" value={configuration.model_id} readOnly />
          {currentProvider?.fields.map((field) => <TextField key={field.key} size="sm" label={field.label} type={field.secret ? "password" : "text"} value={field.secret ? (field.configured ? "********" : "") : field.value ?? ""} readOnly />)}
          <p>{configuration.credential_note}</p>
          <Button variant="secondary" size="sm" onClick={() => { setEditing(true); setSaved(false); }}>Edit model settings</Button>
        </>}
        {!api.modelLoading && formVisible && <>
          <h3>{configuration?.configured ? "Update model configuration" : "Set up your model"}</h3>
          <Select size="sm" label="Provider" value={provider || null} options={configuration?.providers.map((p) => ({ value: p.id, label: p.label })) ?? []} onChange={(value) => { setProvider(value); setModelId(configuration?.providers.find((p) => p.id === value)?.default_model ?? ""); setCredentials({}); }} />
          <TextField size="sm" label="Model / deployment name" value={modelId} onChange={(e) => setModelId(e.target.value)} required />
          {selectedProvider?.fields.map((field) => <TextField key={field.key} size="sm" label={field.label} type={field.secret ? "password" : "text"} autoComplete={field.secret ? "new-password" : "off"} value={credentials[field.key] ?? (field.secret ? "" : field.value ?? "")} onChange={(e) => setCredentials((values) => ({ ...values, [field.key]: e.target.value }))} required={field.required && !field.configured} placeholder={field.secret && field.configured ? "Configured — leave blank to keep" : undefined} hint={field.secret && field.configured ? "The existing key is kept on the server and cannot be revealed here." : undefined} />)}
          {provider === "bedrock" && <p>Uses your AWS profile or default credential chain. Configure AWS credentials on the backend; an API key is not required.</p>}
          <p>Saved for this backend session only. No credentials are stored in browser storage or written to .env.</p>
          <Button size="sm" loading={api.modelSaving} disabled={!provider || !modelId.trim()} onClick={() => void save()}>Save model settings</Button>
          {configuration?.configured && <Button variant="ghost" size="sm" onClick={() => { setCredentials({}); setEditing(false); }}>Cancel</Button>}
        </>}
        {saved && <p role="status">Model settings saved for this backend session.</p>}
        {configuration && <p>{configuration.verification}</p>}
      </div>
  </fieldset>;
}

export function BankingStatus({ run }: { run: BankingRun | null }) {
  return run && <div className="syndicate__notice" role="status"><Badge tone={run.status === "failed" ? "danger" : run.status === "ok" ? "success" : "info"}>{run.status}</Badge> {run.dataset} · {new Date(run.started_at).toLocaleString()}{run.error && <p role="alert">{run.error}</p>}</div>;
}

export function BankingStepDetails({ api, node, onConfig }: { api: BankingApi; node: FlowNode; onConfig: (key: string, value: ConfigValue) => void }) {
  const stepId = node.id;
  const step = api.current?.steps.find((s) => s.id === stepId) ?? api.workflow?.steps.find((s) => s.id === stepId);
  const recorded = api.current?.steps.find((s) => s.id === stepId);
  const usesModel = node.config.use_model === "true";
  return <section className="syndicate__panel">
    {MODEL_BLOCKS.includes(node.type) && <div className="banking-model-settings">
      <h3>Model</h3>
      <label className="syndicate__check"><input type="checkbox" checked={usesModel} disabled={api.running || api.starting} onChange={(e) => onConfig("use_model", e.target.checked ? "true" : "false")} />Use the configured model</label>
      <p>{usesModel ? "This step calls the model in the next Test run." : node.type === "categorise_transactions" ? "Off: rules only. Model-only and hybrid modes need the model." : "Off: this step uses its offline policy method."}</p>
      {usesModel && <ModelSettings api={api} />}
    </div>}
    <h2>{step?.title ?? "Not run yet"}</h2>{step && <><p>{step.description}</p><p>Step: <code>{step.id}</code> · {recorded?.status ?? (step.configured ? "Ready" : "Disabled")}{recorded?.seconds != null && ` · ${recorded.seconds.toFixed(2)}s`}</p>{recorded?.error && <p role="alert">{recorded.error}</p>}<h3>Configured settings</h3><pre>{JSON.stringify(step.settings, null, 2)}</pre><h3>Output preview</h3><p>Up to 20 rows per list; full predictions remain in the results file.</p><pre>{JSON.stringify(api.current?.outputs[step.id] ?? "No output recorded yet.", null, 2)}</pre></>}</section>;
}

/** The model's short, plain-language reading of one stored decision, streamed as it is written. */
/** onBusy tells the table a request is in flight, so it can lock the customer buttons until it succeeds or fails. */
function CustomerSummary({ runId, customerId, onClose, onBusy }: { runId: string; customerId: string; onClose: () => void; onBusy: (busy: boolean) => void }) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(true);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setText(""); setError(null); setStreaming(true);
    streamExplanation(runId, customerId, setText, controller.signal)
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Unable to summarise this decision"); })
      .finally(() => { if (!controller.signal.aborted) setStreaming(false); });
    return () => controller.abort();
  }, [runId, customerId, attempt]);
  useEffect(() => { onBusy(streaming); }, [streaming, onBusy]);
  // Closing mid-stream cancels the request, which must unlock the table too
  useEffect(() => () => onBusy(false), [onBusy]);
  return <Card as="section" className="banking-customer-summary">
    <CardHeader title={`${customerId} · Summary`} description="Written by the model from the stored decision only. It does not change the decision." />
    <CardContent>
      {streaming && !text && <p role="status">Summarising…</p>}
      {text && <p style={{ whiteSpace: "pre-wrap" }} aria-live="polite">{text}</p>}
      {error && <p role="alert">{error}</p>}
      <div className="syndicate__actions">
        {!streaming && <Button variant="secondary" size="sm" onClick={() => setAttempt((n) => n + 1)}>Summarise again</Button>}
        <Button variant="ghost" size="sm" onClick={onClose}>Close</Button>
      </div>
    </CardContent>
  </Card>;
}

export function BankingRuns({ api, onStart }: { api: BankingApi; onStart?: () => void }) {
  const connection = <div className="syndicate__actions">
    <Button variant="secondary" size="sm" disabled={api.loading || api.starting} onClick={() => void api.refresh()}>Refresh connection</Button>
    {api.starting && <span role="status">Starting pipeline…</span>}
    {api.running && <span role="status">Pipeline is running. Large transaction datasets can take several minutes.</span>}
    {api.error && <p role="alert">{api.error}</p>}
  </div>;
  return <section className="syndicate__panel"><h2>Pipeline runs</h2>{connection}{onStart && <Button size="sm" disabled={api.running || api.starting} onClick={onStart}>Test run</Button>}<p>Latest 20 runs in this backend process.</p>{!api.runs.length && <p>No runs yet.</p>}{api.runs.map((r) => <div className="syndicate__actions" key={r.id}><Button variant={r.id === api.current?.id ? "primary" : "secondary"} size="sm" onClick={() => api.selectRun(r.id)}>{new Date(r.started_at).toLocaleString()}</Button><Badge>{r.status}</Badge><span>{r.dataset} · {r.mode}</span></div>)}<h3>Step results</h3>{api.current?.steps.map((s) => <p key={s.id}><strong>{s.title}</strong> · {s.status}{s.seconds != null && ` · ${s.seconds.toFixed(2)}s`}{s.error && <> · {s.error}</>}</p>)}<h3>Runner log</h3><pre>{api.current?.logs.join("\n") || "No runner output yet."}</pre></section>;
}

/** onApprovalChange re-reads the run so the canvas's approval step shows the new state. */
export function BankingReport({ run, onApprovalChange }: { run: BankingRun | null; onApprovalChange?: () => void }) {
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState("");
  const [customers, setCustomers] = useState<{ total: number; rows: CustomerDecision[] }>({ total: 0, rows: [] });
  const [customer, setCustomer] = useState<CustomerDecision | null>(null);
  const [summarising, setSummarising] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => { setOffset(0); setCustomer(null); }, [run?.id, filter]);
  useEffect(() => {
    setCustomers({ total: 0, rows: [] }); setError(null);
    if (!run || run.status === "running") { setLoading(false); return; }
    let cancelled = false;
    setLoading(true);
    void bankingRequest<{ total: number; rows: CustomerDecision[] }>(`/runs/${run.id}/customers?offset=${offset}&limit=25&decision=${encodeURIComponent(filter)}`)
      .then((data) => { if (!cancelled) setCustomers(data); })
      .catch((e: unknown) => { if (!cancelled) setError(e instanceof Error ? e.message : "Unable to load decisions"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [run?.id, run?.status, offset, filter]);
  return <section className="syndicate__panel"><h2>Banking results</h2>{!run?.summary ? <p>Run the workflow to see exported decisions.</p> : <>
    <div className="syndicate__metrics">{Object.entries({ Customers: run.summary.customers, "Labelled transactions": run.summary.labelled_transactions, "Model calls": run.summary.model_calls, "Cost (USD)": run.summary.cost_usd.toFixed(4), ...run.summary.decisions }).map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
    <p>{run.summary.complete ? "Complete prediction export" : "Partial prediction export"} · {run.summary.runtime_s?.toFixed(2) ?? "—"}s · {run.summary.model || "No model"}</p>
    <label>Decision filter<select value={filter} onChange={(e) => setFilter(e.target.value)}><option value="">All decisions</option>{Object.keys(run.summary.decisions).map((d) => <option key={d}>{d}</option>)}</select></label>
    {error && <p role="alert">{error}</p>}{loading && <p role="status">Loading decisions…</p>}
    <div className="syndicate__table"><table><thead><tr><th>Customer</th><th>Intent</th><th>Decision</th><th>Maximum amount (INR)</th><th>Pricing tier</th><th>Why</th></tr></thead><tbody>{customers.rows.map((row) => <tr key={row.customer_id}><td><Button variant="ghost" size="sm" disabled={summarising} loading={summarising && customer?.customer_id === row.customer_id} onClick={() => setCustomer(row)}>{row.customer_id}</Button></td><td>{row.has_intent ? "Yes" : "No"}</td><td>{row.decision}</td><td>{row.max_amount?.toLocaleString("en-IN") ?? "—"}</td><td>{rateTier(row.rate_band)}</td><td title={row.deciding_clauses.join(" ")}>{decisionReason(row)}</td></tr>)}</tbody></table></div>
    {!loading && !error && !customers.total && <p>No customer decisions exported for this selection.</p>}
    <div className="syndicate__actions"><Button variant="secondary" size="sm" disabled={!offset || loading} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous</Button><span>{customers.total ? `${offset + 1}–${Math.min(offset + 25, customers.total)} of ${customers.total}` : "0 results"}</span><Button variant="secondary" size="sm" disabled={offset + 25 >= customers.total || loading} onClick={() => setOffset(offset + 25)}>Next</Button></div>
    {customer && <CustomerSummary runId={run.id} customerId={customer.customer_id} onClose={() => setCustomer(null)} onBusy={setSummarising} />}
  </>}{run && <BankingOfferApproval key={run.id} run={run} onChange={onApprovalChange} />}{run && run.status !== "running" && <BankingReferrals key={`r-${run.id}`} run={run} />}</section>;
}


/** Rate bands follow the bureau score band (A→1, B→2, C→3); 1 is the best credit. */
const RATE_TIERS: Record<number, string> = { 1: "Prime", 2: "Standard", 3: "Elevated risk" };
export const rateTier = (band: number | null | undefined) => (band == null ? "—" : RATE_TIERS[band] ?? `Band ${band}`);

/** Officers see v1, v2…: the order in which this browser first saw each set of terms for a customer.
 *  The hash itself is still what approval sends and checks. */
const VERSIONS_KEY = "banking.offerVersions";
export function versionLabel(customerId: string, hash: string): string {
  let seen: Record<string, string[]> = {};
  try { seen = JSON.parse(localStorage.getItem(VERSIONS_KEY) ?? "{}"); } catch { /* start fresh */ }
  const list = seen[customerId] ?? [];
  if (!list.includes(hash)) {
    list.push(hash); seen[customerId] = list;
    try { localStorage.setItem(VERSIONS_KEY, JSON.stringify(seen)); } catch { /* storage full or blocked */ }
  }
  return `v${list.indexOf(hash) + 1}`;
}

/** Referred customers and the specific items the officer should check before deciding. */
function BankingReferrals({ run }: { run: BankingRun }) {
  const [data, setData] = useState<{ total: number; rows: ReferralCheck[] }>({ total: 0, rows: [] });
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    setLoading(true); setError(null);
    void bankingRequest<{ total: number; rows: ReferralCheck[] }>(`/runs/${run.id}/referrals?offset=${offset}&limit=10`)
      .then((next) => { if (!cancelled) setData(next); })
      .catch((e: unknown) => { if (!cancelled) setError(e instanceof Error ? e.message : "Unable to load referrals"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [run.id, offset]);
  if (!loading && !error && !data.total) return null;
  return <Card as="section" className="banking-referrals">
    <CardHeader title={`Referrals to check (${data.total})`} description="These customers need an officer's decision. Each item comes from the customer's own transactions." />
    <CardContent>
      {loading && <p role="status">Loading referrals…</p>}
      {error && <p role="alert">{error}</p>}
      <div className="syndicate__table"><table><thead><tr><th>Customer</th><th>Why referred</th><th>What to check</th></tr></thead><tbody>{data.rows.map((row) => <tr key={row.customer_id}>
        <td>{row.customer_id}</td>
        <td title={row.deciding_clauses.join(" ")}>{decisionReason({ decision: "refer", has_intent: true, deciding_clauses: row.deciding_clauses })}</td>
        <td><ul>{row.checks.map((check, i) => <li key={i}>{check}</li>)}</ul></td>
      </tr>)}</tbody></table></div>
      {data.total > 10 && <div className="syndicate__actions"><Button variant="secondary" size="sm" disabled={!offset || loading} onClick={() => setOffset(Math.max(0, offset - 10))}>Previous</Button><span>{`${offset + 1}–${Math.min(offset + 10, data.total)} of ${data.total}`}</span><Button variant="secondary" size="sm" disabled={offset + 10 >= data.total || loading} onClick={() => setOffset(offset + 10)}>Next</Button></div>}
    </CardContent>
  </Card>;
}

/** Existing cards and buttons provide review/confirmation; only the final action writes files. */
function BankingOfferApproval({ run, onChange }: { run: BankingRun; onChange?: () => void }) {
  const session = useSession();
  const [batch, setBatch] = useState<OfferBatch | null>(null);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Record<string, ReviewOffer>>({});
  const [detail, setDetail] = useState<ReviewOffer | null>(null);
  const [summarising, setSummarising] = useState(false);
  const [typedReviewer, setReviewer] = useState(session?.email ?? "");
  // Signed in through Entra ID: the reviewer is that account (the server enforces it too).
  const reviewer = session?.managed ? session.email : typedReviewer;
  const [reviewing, setReviewing] = useState(false);
  const [loading, setLoading] = useState(false);
  const [writing, setWriting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<OfferApprovalResult | null>(null);
  const [revoking, setRevoking] = useState<string | null>(null);
  const [revoked, setRevoked] = useState<string | null>(null);
  const submitting = useRef(false);
  const mounted = useRef(false);
  const requestId = useRef(0);
  const lastBatchVersion = useRef<string | null>(null);
  const selectedOffers = Object.values(selected);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; requestId.current += 1; }; }, []);
  const load = useCallback(async () => {
    if (run.status === "running") return;
    const currentRequest = ++requestId.current;
    setLoading(true);
    try {
      const next = await bankingRequest<OfferBatch>(`/runs/${run.id}/offers?offset=${offset}&limit=25`);
      if (!mounted.current || currentRequest !== requestId.current) return;
      if (lastBatchVersion.current && lastBatchVersion.current !== next.batch_version) { setSelected({}); setReviewing(false); }
      lastBatchVersion.current = next.batch_version;
      setBatch(next);
      setSelected((items) => Object.fromEntries(Object.entries(items).filter(([id]) =>
        next.can_approve && !next.rows.some((row) => row.customer_id === id && row.status === "written"))));
    } catch (e) {
      if (mounted.current && currentRequest === requestId.current) {
        setError(e instanceof Error ? e.message : "Unable to load the offer batch");
        setBatch(null); setReviewing(false);
      }
    } finally { if (mounted.current && currentRequest === requestId.current) setLoading(false); }
  }, [run.id, run.status, offset]);
  useEffect(() => { setError(null); void load(); }, [load]);
  const toggle = (offer: ReviewOffer) => {
    setReviewing(false); setReceipt(null);
    setSelected((items) => {
      const next = { ...items };
      if (next[offer.customer_id]) delete next[offer.customer_id];
      else next[offer.customer_id] = offer;
      return next;
    });
  };
  const approve = async () => {
    if (submitting.current || !batch?.can_approve || !batch.batch_version || !selectedOffers.length || !reviewer.trim()) return;
    submitting.current = true; setWriting(true); setError(null); setReceipt(null);
    try {
      const result = await bankingRequest<OfferApprovalResult>(`/runs/${run.id}/offers/approve`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ batch_version: batch.batch_version, reviewer: reviewer.trim(),
          offers: selectedOffers.map((offer) => ({ customer_id: offer.customer_id, decision_version: offer.decision_version })) }),
      });
      if (!mounted.current) return;
      setReceipt(result); setSelected({}); setReviewing(false);
    } catch (e) {
      if (mounted.current) setError(e instanceof Error ? e.message : "Approval or file writing failed");
    } finally {
      // Refresh even after an error: a partial write must remain visible and retryable.
      if (mounted.current) { await load(); setWriting(false); onChange?.(); }
      submitting.current = false;
    }
  };
  /** Removes the outbox file and returns the offer to pending; the reviewer's name goes in the audit receipt. */
  const revoke = async (offer: ReviewOffer) => {
    if (submitting.current || !reviewer.trim()) return;
    submitting.current = true; setRevoking(offer.customer_id); setError(null); setReceipt(null); setRevoked(null);
    try {
      await bankingRequest<OfferRevokeResult>(`/runs/${run.id}/offers/revoke`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reviewer: reviewer.trim(), customer_ids: [offer.customer_id] }),
      });
      if (mounted.current) setRevoked(`Approval removed for ${offer.customer_id} by ${reviewer.trim()}.`);
    } catch (e) {
      if (mounted.current) setError(e instanceof Error ? e.message : "Unable to remove the approval");
    } finally {
      if (mounted.current) { await load(); setRevoking(null); onChange?.(); }
      submitting.current = false;
    }
  };
  if (run.status === "running") return <p>Offer review becomes available when Test run finishes.</p>;
  return <Card as="section" className="banking-offer-review">
    <CardHeader title="Offer approval & outbox" description={`Review the stored batch from run ${run.id.slice(0, 8)}. Approval writes local JSON files; it does not contact customers.`} />
    <CardContent>
      <div className="syndicate__actions"><Button variant="secondary" size="sm" disabled={loading || writing} onClick={() => { setError(null); void load(); }}>Refresh offers</Button>{batch && <><Badge>{batch.pending} pending</Badge><Badge tone="success">{batch.written} approved</Badge></>}</div>
      {loading && <p role="status">Loading offer versions…</p>}
      {error && <p role="alert">{error}</p>}
      {batch?.reason && <p role="status">{batch.reason}</p>}
      {revoked && <p role="status">{revoked}</p>}
      {receipt && <div role="status"><p>{receipt.written_customer_ids.length} written · {receipt.already_written_customer_ids.length} already written · {receipt.failed.length} failed.</p>{receipt.receipt_path && <p>Approval receipt: <code>{receipt.receipt_path}</code></p>}{receipt.failed.map((failure) => <p key={failure.customer_id}>{failure.customer_id}: {failure.error}</p>)}</div>}
      {batch && <>
        <p>Lender: {batch.lender ?? "—"} · Tenor: {batch.tenor_years ?? "—"} years · Decision date: {batch.as_of_date ?? "—"}</p>
        <TextField label="Reviewer name or email" value={reviewer} maxLength={254} disabled={writing || !!revoking || !!session?.managed} onChange={(e) => setReviewer(e.target.value)} hint={session?.managed ? "Your signed-in account. Recorded with every approval and every removed approval." : "Recorded with every approval and every removed approval."} />
        <div className="syndicate__actions">
          <Button variant="secondary" size="sm" disabled={!batch.can_approve || loading || writing || !batch.rows.length} onClick={() => { setReviewing(false); setSelected((items) => ({ ...items, ...Object.fromEntries(batch.rows.filter((row) => row.status !== "written").map((row) => [row.customer_id, row])) })); }}>Select this page</Button>
          <Button variant="ghost" size="sm" disabled={writing || !selectedOffers.length} onClick={() => { setSelected({}); setReviewing(false); }}>Clear selection</Button>
          <span>{selectedOffers.length} selected across pages</span>
        </div>
        <div className="syndicate__table"><table><thead><tr><th>Select</th><th>Customer</th><th>Maximum (INR)</th><th>Pricing tier</th><th>Version</th><th>Status</th></tr></thead><tbody>{batch.rows.map((offer) => <tr key={offer.customer_id}>
          <td><Button size="sm" variant={selected[offer.customer_id] ? "primary" : "secondary"} aria-pressed={!!selected[offer.customer_id]} aria-label={`Select ${offer.customer_id} ${versionLabel(offer.customer_id, offer.decision_version)}`} disabled={!batch.can_approve || writing || loading || offer.status === "written"} onClick={() => toggle(offer)}>{selected[offer.customer_id] ? "Selected" : "Select"}</Button></td>
          <td><Button variant="ghost" size="sm" disabled={summarising} loading={summarising && detail?.customer_id === offer.customer_id} onClick={() => setDetail(offer)}>{offer.customer_id}</Button></td><td>{offer.max_amount?.toLocaleString("en-IN")}</td><td>{rateTier(offer.rate_band)}</td><td title={offer.decision_version}>{versionLabel(offer.customer_id, offer.decision_version)}</td>
          <td><Badge tone={offer.status === "written" ? "success" : offer.status === "write_failed" ? "danger" : "warning"}>{offer.status === "written" ? "Approved by" : offer.status === "write_failed" ? "Failed" : "Pending"}</Badge>{offer.status === "written" && offer.reviewer && <p> {offer.reviewer}</p>}{offer.status === "pending" && offer.revoked_by && <p>Approval removed by {offer.revoked_by}</p>}{(offer.status === "written" || offer.status === "write_failed") && <Button variant="ghost" size="sm" loading={revoking === offer.customer_id} disabled={!batch.can_approve || writing || loading || !!revoking || !reviewer.trim()} title={reviewer.trim() ? undefined : "Enter your name above first"} onClick={() => void revoke(offer)}>Remove approval</Button>}{offer.write_error && <p>{offer.write_error}</p>}</td>
        </tr>)}</tbody></table></div>
        {!batch.total && <p>No offers are available in this batch.</p>}
        <div className="syndicate__actions"><Button variant="secondary" size="sm" disabled={!offset || writing || loading} onClick={() => { setDetail(null); setOffset(Math.max(0, offset - 25)); }}>Previous</Button><span>{batch.total ? `${offset + 1}–${Math.min(offset + 25, batch.total)} of ${batch.total}` : "0 offers"}</span><Button variant="secondary" size="sm" disabled={offset + 25 >= batch.total || writing || loading} onClick={() => { setDetail(null); setOffset(offset + 25); }}>Next</Button></div>
        {detail && <CustomerSummary runId={run.id} customerId={detail.customer_id} onClose={() => setDetail(null)} onBusy={setSummarising} />}
        {!reviewing ? <Button disabled={!batch.can_approve || loading || writing || !selectedOffers.length} onClick={() => setReviewing(true)}>Review selected offers</Button> : <Card>
          <CardHeader title={`Approve ${selectedOffers.length} selected offers`} description="Confirm these exact terms and versions. Existing local files for these customers may be replaced. Unselected offers remain pending." />
          <CardContent><p>Reviewer: <strong>{reviewer.trim() || "enter your name above"}</strong></p>
            <div className="syndicate__table"><table><thead><tr><th>Customer</th><th>Maximum (INR)</th><th>Pricing tier</th><th>Why</th><th>Version</th></tr></thead><tbody>{selectedOffers.map((offer) => <tr key={offer.customer_id}><td>{offer.customer_id}</td><td>{offer.max_amount?.toLocaleString("en-IN")}</td><td>{rateTier(offer.rate_band)}</td><td title={offer.deciding_clauses.join(" ")}>{decisionReason(offer)}</td><td title={offer.decision_version}>{versionLabel(offer.customer_id, offer.decision_version)}</td></tr>)}</tbody></table></div>
            <p>These files are written immediately after approval. No manual approved flag changes or second pipeline run are needed.</p>
            <div className="syndicate__actions"><Button loading={writing} disabled={!batch.can_approve || loading || !reviewer.trim() || !selectedOffers.length} onClick={() => void approve()}>Approve selected offers and write to outbox</Button><Button variant="ghost" disabled={writing} onClick={() => setReviewing(false)}>Cancel</Button></div>
          </CardContent>
        </Card>}
      </>}
    </CardContent>
  </Card>;
}
