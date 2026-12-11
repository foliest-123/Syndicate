/* Banking executes the user's canvas; other business areas keep sample runs. */
import { useCallback, useEffect, useRef, useState } from "react";
import { BankingRequestError, bankingRequest, type BankingRun, type BankingWorkflow, type ModelConfiguration, type ModelSetup } from "./syndicate";
import type { Graph } from "./flow";

export function useSyndicate(enabled = true) {
  const [workflow, setWorkflow] = useState<BankingWorkflow | null>(null);
  const [runs, setRuns] = useState<BankingRun[]>([]);
  const [selectedId, selectRun] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [modelConfig, setModelConfig] = useState<ModelConfiguration | null>(null);
  const [modelLoading, setModelLoading] = useState(false);
  const [modelSaving, setModelSaving] = useState(false);
  const [modelError, setModelError] = useState<string | null>(null);
  const mounted = useRef(false);
  const submitting = useRef(false);
  const active = runs.find((r) => r.status === "running");
  const current = runs.find((r) => r.id === selectedId) ?? runs[0] ?? null;
  const loadModel = useCallback(async () => {
    setModelLoading(true); setModelError(null);
    try {
      const configuration = await bankingRequest<ModelConfiguration>("/model");
      if (mounted.current) setModelConfig(configuration);
    } catch (e) { if (mounted.current) setModelError(e instanceof Error ? e.message : "Unable to load model settings"); }
    finally { if (mounted.current) setModelLoading(false); }
  }, []);
  const saveModel = async (setup: ModelSetup) => {
    setModelSaving(true); setModelError(null);
    try {
      const configuration = await bankingRequest<ModelConfiguration>("/model", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(setup),
      });
      if (mounted.current) setModelConfig(configuration);
      return true;
    } catch (e) { if (mounted.current) setModelError(e instanceof Error ? e.message : "Unable to save model settings"); return false; }
    finally { if (mounted.current) setModelSaving(false); }
  };
  const refresh = useCallback(async () => {
    if (!enabled) return;
    setLoading(true);
    try {
      const [definition, history] = await Promise.all([
        bankingRequest<BankingWorkflow>("/workflow"), bankingRequest<BankingRun[]>("/runs"),
      ]);
      if (!mounted.current) return;
      setWorkflow(definition); setRuns(history); setError(null);
    } catch (e) { if (mounted.current) setError(e instanceof Error ? e.message : "Unable to load Syndicate"); }
    finally { if (mounted.current) setLoading(false); }
  }, [enabled]);
  useEffect(() => { mounted.current = true; void refresh(); return () => { mounted.current = false; }; }, [refresh]);
  useEffect(() => {
    if (!enabled || !active) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next = await bankingRequest<BankingRun>(`/runs/${active.id}`);
        if (cancelled) return;
        setRuns((rs) => rs.map((r) => r.id === next.id ? next : r));
        setError(null);
        if (next.status === "running") timer = setTimeout(poll, 1500);
      } catch (e) {
        if (!cancelled) {
          if (e instanceof BankingRequestError && e.status === 404) {
            // A restarted backend no longer knows the old in-memory run ID.
            // Remove the stale active run so it cannot keep Test run disabled.
            setRuns((rs) => rs.filter((r) => r.id !== active.id));
            selectRun((id) => id === active.id ? null : id);
            await refresh();
            return;
          }
          setError(e instanceof Error ? e.message : "Run status unavailable; reconnecting");
          timer = setTimeout(poll, 3000);
        }
      }
    };
    timer = setTimeout(poll, 750);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [active?.id, enabled, refresh]);
  const start = async (dataset: string, graph: Graph, useModel: boolean) => {
    if (submitting.current || active) return;
    submitting.current = true; setStarting(true); setError(null);
    try {
      const run = await bankingRequest<BankingRun>("/runs", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dataset, graph, use_model: useModel }),
      });
      if (!mounted.current) return;
      setRuns((rs) => [run, ...rs]); selectRun(run.id);
    } catch (e) { if (mounted.current) setError(e instanceof Error ? e.message : "Could not start run"); }
    finally { submitting.current = false; if (mounted.current) setStarting(false); }
  };
  return { workflow, runs, current, selectRun, error, loading, starting, running: !!active, refresh, start,
    modelConfig, modelLoading, modelSaving, modelError, loadModel, saveModel };
}
