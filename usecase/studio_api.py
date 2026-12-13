"""Local Studio bridge for the user-authored banking dry-run workflows.

    uv run --env-file .env python -m usecase.studio_api

Test runs never read the evaluation key or approve/write offers. A separate
explicit, version-bound approval action can write selected local offer files.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import json
import re
import threading
import uuid
from collections import Counter
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from contract.manifest import load_manifest
from contract.scoring import load_results
from usecase.model import make_model
from usecase.run import ROOT, UseCase, run_usecase
from usecase.studio_approval import (
    ApprovalConflict,
    approve_and_write,
    atomic_write,
    freeze_batch,
    list_offers,
    revoke_approval,
)
from usecase.studio_explain import stream_explanation
from usecase.studio_model import (
    load_local_environment,
    model_configuration,
    redact_secrets,
    save_model_configuration,
)
from usecase.studio_referrals import referral_checks

OUTPUT = ROOT / "runs" / "studio"
LOCK = threading.RLock()
JOBS: dict[str, dict[str, Any]] = {}
STAGES = {
    "validate_data": "Sense",
    "categorise_transactions": "Sense",
    "compute_kpis": "Sense",
    "detect_intent": "Sense",
    "build_graph": "Sense",
    "pre_underwrite": "Decide",
    "policy_guard": "Decide",
    "approval_gate": "Approve",
    "send_offer": "Act",
}
TITLES = {
    "validate_data": "Validate banking data",
    "categorise_transactions": "Categorise transactions",
    "compute_kpis": "Calculate customer KPIs",
    "detect_intent": "Detect home-loan intent",
    "build_graph": "Build customer graph",
    "pre_underwrite": "Pre-underwrite customers",
    "policy_guard": "Check credit policy",
    "approval_gate": "Prepare officer review",
    "send_offer": "Prepare approved offers",
}
# Blocks that can call the configured model; each one's card has its own switch.
MODEL_BLOCKS = ("categorise_transactions", "pre_underwrite")
STEP_LINE = re.compile(
    r"^\[(\d+)/(\d+)\]\s+(\S+)\s+\S+\s+(ok|failed|denied|pending|skipped)(?:\s+([0-9.]+)s)?"
)
ORIGINS = {
    f"http://{host}:{port}"
    for host in ("localhost", "127.0.0.1")
    for port in (5173, 8000)
}


def workflow() -> dict[str, Any]:
    """Describe available blocks and datasets, without choosing a workflow."""
    return {
        "name": "Banking block catalogue",
        "steps": [],
        "warnings": [],
        "datasets": list(datasets()),
        "dry_run": True,
    }


def compile_canvas(graph: object) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compile only user-added connected blocks into a runner specification."""
    if (
        not isinstance(graph, dict)
        or not isinstance(graph.get("nodes"), list)
        or not isinstance(graph.get("edges"), list)
    ):
        raise ValueError("Test run requires the canvas nodes and edges")
    if not 1 <= len(graph["nodes"]) <= 100 or len(graph["edges"]) > 300:
        raise ValueError(
            "Use between 1 and 100 canvas nodes and at most 300 connections"
        )
    nodes: dict[str, dict[str, Any]] = {}
    for node in graph["nodes"]:
        if (
            not isinstance(node, dict)
            or not isinstance(node.get("id"), str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", node["id"])
        ):
            raise ValueError("Invalid canvas node ID")
        if node["id"] in nodes:
            raise ValueError("Duplicate canvas node ID")
        nodes[node["id"]] = node
    parents: dict[str, set[str]] = {key: set() for key in nodes}
    children: dict[str, set[str]] = {key: set() for key in nodes}
    for edge in graph["edges"]:
        if (
            not isinstance(edge, dict)
            or edge.get("from") not in nodes
            or edge.get("to") not in nodes
        ):
            raise ValueError("A canvas connection references a missing step")
        if edge.get("port", "out") != "out":
            raise ValueError(
                "Failure branches are not supported by the banking runner yet; use normal output connections"
            )
        source, target = edge["from"], edge["to"]
        parents[target].add(source)
        children[source].add(target)
    roots = [key for key in nodes if not parents[key]]
    if len(roots) != 1 or nodes[roots[0]].get("type") != "trigger":
        raise ValueError("Start with one Trigger and connect every step to it")
    ordered: list[str] = []
    pending = {key: set(value) for key, value in parents.items()}
    queue = list(roots)
    while queue:
        current = queue.pop(0)
        ordered.append(current)
        for target in sorted(children[current]):
            pending[target].discard(current)
            if not pending[target]:
                queue.append(target)
    if len(ordered) != len(nodes):
        raise ValueError("The canvas contains a cycle or disconnected steps")
    ancestors: dict[str, set[str]] = {}
    blocks: dict[str, str] = {}
    steps: list[dict[str, Any]] = []
    display: list[dict[str, Any]] = []
    dependencies = {
        "compute_kpis": ("categorise_transactions",),
        "detect_intent": ("categorise_transactions", "compute_kpis"),
        "pre_underwrite": (
            "categorise_transactions",
            "compute_kpis",
            "detect_intent",
            "build_graph",
        ),
        "policy_guard": ("pre_underwrite",),
        "approval_gate": ("policy_guard",),
        "send_offer": ("approval_gate",),
    }
    bindings = {
        "pre_underwrite": {
            "intent": ("detect_intent", "records"),
            "graph": ("build_graph", "graph"),
        },
        "policy_guard": {"decisions": ("pre_underwrite", "decisions")},
        "approval_gate": {"decisions": ("policy_guard", "decisions")},
        "send_offer": {"offers": ("approval_gate", "offers")},
    }
    for key in ordered:
        node = nodes[key]
        ancestors[key] = set(parents[key])
        for parent in parents[key]:
            ancestors[key].update(ancestors[parent])
        kind = node.get("type")
        if node.get("off"):
            if key == roots[0]:
                raise ValueError("Enable the Trigger before starting a Test run")
            continue
        if kind == "trigger":
            continue  # A manual Test run starts the flow; no schedule is executed.
        if kind in ("approval", "banking_approval"):
            step: dict[str, Any] = {
                "id": key,
                "type": "approval",
                "message": "Credit officer approval of the connected offers (dry run)",
            }
            steps.append(step)
            display.append(
                {
                    "id": key,
                    "block": None,
                    "title": str(node.get("title") or "Officer approval"),
                    "stage": "Approve",
                    "description": step["message"],
                    "settings": {},
                    "configured": True,
                }
            )
            continue
        if not isinstance(kind, str) or kind not in STAGES:
            raise ValueError(
                f"Unsupported execution block: {kind}. Add implemented banking blocks from the library"
            )
        if kind in blocks:
            raise ValueError(f"Only one {kind} block is supported in a banking run")
        for needed in dependencies.get(kind, ()):
            if needed not in blocks or blocks[needed] not in ancestors[key]:
                raise ValueError(
                    f'"{node.get("title") or TITLES[kind]}" needs an upstream connected "{TITLES[needed]}" block; add, enable and connect it'
                )
        if kind == "send_offer" and not any(
            nodes[parent].get("type") in ("approval", "banking_approval")
            and not nodes[parent].get("off")
            and blocks["approval_gate"] in ancestors[parent]
            for parent in ancestors[key]
        ):
            review_title = (
                nodes[blocks["approval_gate"]].get("title") or TITLES["approval_gate"]
            )
            sender_title = node.get("title") or TITLES["send_offer"]
            raise ValueError(
                f'Connect "{review_title}" → "Credit officer approval" → "{sender_title}". '
                'Add the "Credit officer approval" block if missing and make sure it is enabled.'
            )
        manifest = load_manifest(ROOT / "blocks" / kind / "manifest.yaml")
        config = node.get("config", {})
        if not isinstance(config, dict):
            raise ValueError(f"Unsupported settings for {kind}")
        config = dict(config)
        wants_model = config.pop("use_model", None) in (True, "true")
        if wants_model and kind not in MODEL_BLOCKS:
            raise ValueError(f"{TITLES[kind]} cannot use a model")
        if set(config) - set(manifest.settings):
            raise ValueError(f"Unsupported settings for {kind}")
        settings = {
            name: value
            for name, value in config.items()
            if value is not None and value != ""
        }
        for name, value in list(settings.items()):
            if type(manifest.settings[name].default) is bool and value in (
                "true",
                "false",
            ):
                settings[name] = value == "true"
        if kind == "validate_data" and settings.get("fail_on_error", True) is not True:
            raise ValueError("Validation must fail on invalid data in a pipeline run")
        step = {
            "id": key,
            "block": kind,
            "settings": settings,
            "use_model": wants_model,
            "inputs": {
                port: f"${blocks[upstream]}.{field}"
                for port, (upstream, field) in bindings.get(kind, {}).items()
            },
        }
        steps.append(step)
        blocks[kind] = key
        display.append(
            {
                "id": key,
                "block": kind,
                "title": str(node.get("title") or TITLES[kind]),
                "stage": STAGES[kind],
                "description": manifest.description,
                "settings": settings,
                "configured": True,
                "use_model": wants_model,
            }
        )
    if not blocks:
        raise ValueError("Add at least one implemented banking block after the Trigger")
    results = {}
    for kind in ("policy_guard", "pre_underwrite"):
        if kind in blocks:
            results["customers"] = f"${blocks[kind]}.decisions"
            break
    if "categorise_transactions" in blocks:
        results["transactions"] = (
            f"${blocks['categorise_transactions']}.label_categories"
        )
    spec = {
        "name": "studio-banking",
        "statement": 2,
        "blocks_dir": "blocks",
        "graph": None,
        "steps": steps,
        "results": results,
    }
    return spec, display


def datasets() -> dict[str, Path]:
    base = (ROOT / "data").resolve()
    found = {}
    for path in sorted(base.iterdir()):
        if path.name.startswith((".", "_")) or path.name == "templates":
            continue
        resolved = path.resolve()
        if resolved.is_relative_to(base) and (resolved / "meta.json").is_file():
            found[f"data/{path.name}"] = resolved
    return found


def brief(value: Any) -> Any:
    """Bound step previews; full exported predictions remain in the run artefact."""
    if isinstance(value, list):
        return [brief(item) for item in value[:20]]
    if isinstance(value, dict):
        return {str(key): brief(item) for key, item in list(value.items())[:40]}
    return value[:4000] if isinstance(value, str) else value


def snapshot(job: dict[str, Any]) -> dict[str, Any]:
    view = copy.deepcopy(
        {
            key: value
            for key, value in job.items()
            if key != "records" and not key.startswith("_")
        }
    )
    # The officer approves in the Report after the run, so the approval step follows the offers' approval state
    offers = (job.get("_approval_batch") or {}).get("source", {}).get("offers", [])
    if offers:
        states = job.get("_offer_states", {})
        approved = [
            states[o["customer_id"]]
            for o in offers
            if states.get(o["customer_id"], {}).get("status") == "written"
        ]
        reviewers = sorted(
            {state["reviewer"] for state in approved if state.get("reviewer")}
        )
        for step in view["steps"]:
            if (
                step.get("block") is None
                and step.get("stage") == "Approve"
                and step.get("status") in ("pending", "ok")
            ):
                if len(approved) == len(offers):
                    step.update(
                        status="ok",
                        error=None,
                        approval=f"All {len(offers)} offers approved by {', '.join(reviewers)}",
                    )
                else:
                    step.update(
                        status="pending",
                        approval=f"{len(approved)} of {len(offers)} offers approved",
                    )
    return view


def approval_context(job: dict[str, Any]) -> dict[str, bool]:
    newer = any(
        other["started_at"] > job["started_at"]
        and other["status"] == "ok"
        and any(
            step.get("block") == "policy_guard" and step.get("status") == "ok"
            for step in other["steps"]
        )
        for other in JOBS.values()
    )
    return {
        "latest": not newer,
        "busy": any(other["status"] == "running" for other in JOBS.values()),
    }


def start_run(payload: dict[str, Any]) -> dict[str, Any]:
    if set(payload) - {"dataset", "graph", "use_model"}:
        raise ValueError("Unsupported run options")
    available = datasets()
    dataset = payload.get("dataset")
    spec, display = compile_canvas(payload.get("graph"))
    categoriser = next(
        (s for s in spec["steps"] if s.get("block") == "categorise_transactions"), None
    )
    mode = (
        categoriser["settings"].get("mode", "rules_only")
        if categoriser
        else "rules_only"
    )
    # The model is enabled per block on the canvas; "use_model" is accepted from older clients and ignored.
    use_model = any(step.get("use_model") for step in spec["steps"])
    if not isinstance(dataset, str) or dataset not in available:
        raise ValueError("Choose a discovered dataset under data/")
    if (
        mode not in ("rules_only", "hybrid", "model_only")
        or type(use_model) is not bool
    ):
        raise ValueError("Invalid categorisation mode or model option")
    if mode == "model_only" and not (categoriser and categoriser.get("use_model")):
        raise ValueError(
            'Model-only categorisation needs "Use the configured model" switched on in the Categorise transactions card'
        )
    UseCase.model_validate(spec)
    with LOCK:
        if use_model and not model_configuration()["configured"]:
            raise ValueError(
                "Configure the model in the Categorise or Pre-underwrite card before enabling it"
            )
        if any(job["status"] == "running" for job in JOBS.values()):
            raise RuntimeError("Another pipeline run is active; wait for it to finish")
        run_id = uuid.uuid4().hex
        job: dict[str, Any] = {
            "id": run_id,
            "status": "running",
            "started_at": datetime.now(UTC).isoformat(),
            "dataset": dataset,
            "mode": mode,
            "use_model": use_model,
            "dry_run": True,
            "steps": [
                {
                    **step,
                    "status": "queued" if step["configured"] else "disabled",
                    "seconds": None,
                }
                for step in display
            ],
            "logs": [],
            "error": None,
            "summary": None,
            "outputs": {},
            "warnings": [],
            "records": {},
        }
        JOBS[run_id] = job
        # Keep at most twenty completed/in-progress reports in this local process.
        for old_id in list(JOBS)[:-20]:
            del JOBS[old_id]
        response = snapshot(job)
        threading.Thread(
            target=execute_run, args=(run_id, available[dataset], spec), daemon=True
        ).start()
        return response


def execute_run(run_id: str, data_dir: Path, spec: dict[str, Any]) -> None:
    job = JOBS[run_id]
    destination = OUTPUT / run_id / "results.json"

    def log(line: str) -> None:
        with LOCK:
            job["logs"] = [*job["logs"], redact_secrets(str(line))][-300:]
            match = STEP_LINE.match(str(line))
            if match:
                for step in job["steps"]:
                    if step["id"] == match.group(3):
                        step["status"] = match.group(4)
                        step["seconds"] = float(match.group(5)) if match.group(5) else 0

    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        metadata_bytes = (data_dir / "meta.json").read_bytes()
        metadata = json.loads(metadata_bytes)
        model = make_model() if job["use_model"] else None
        if job["use_model"] and model is None:
            raise ValueError(
                "No model configured. Start this API with --env-file .env and set MODEL_PROVIDER."
            )
        specification = destination.parent / "workflow.json"
        specification.write_text(json.dumps(spec, indent=2), encoding="utf-8")
        run = run_usecase(
            specification,
            data_dir=data_dir,
            dry_run=True,
            unattended=True,
            approve="ask",
            model=model,
            log=log,
            results_out=destination,
        )
        result = load_results(destination) if destination.exists() else None
        with LOCK:
            by_id = {step.step_id: step for step in run.record.steps}
            for step in job["steps"]:
                recorded = by_id.get(step["id"])
                if recorded:
                    step.update(
                        status=recorded.status,
                        seconds=recorded.seconds,
                        error=redact_secrets(recorded.error),
                    )
                    if recorded.record:
                        step.update(
                            model_calls=len(recorded.record.model_calls),
                            cost_usd=recorded.record.cost_usd,
                        )
                elif step["configured"]:
                    step.update(
                        status="skipped", error="Pipeline stopped before this step"
                    )
            job["outputs"] = {
                key: redact_secrets(brief(value.model_dump(mode="json")))
                for key, value in run.outputs.items()
            }
            job["records"] = (
                {
                    key: [row.model_dump(mode="json") for row in rows]
                    for key, rows in result.records.items()
                }
                if result
                else {}
            )
            decision_counts = Counter(
                row.get("decision", "unknown")
                for row in job["records"].get("customers", [])
            )
            job["summary"] = {
                "customers": len(job["records"].get("customers", [])),
                "labelled_transactions": len(job["records"].get("transactions", [])),
                "decisions": dict(decision_counts),
                "cost_usd": run.record.total_cost_usd,
                "model_calls": run.record.total_model_calls,
                "model": run.record.model,
                "runtime_s": result.runtime_s if result else None,
                "complete": result.complete if result else False,
                "results_path": str(destination.relative_to(ROOT))
                if destination.exists()
                else None,
            }
            job["status"] = (
                "ok"
                if run.record.status == "ok" and result and result.complete
                else "failed"
            )
            job["error"] = redact_secrets(
                run.record.error
                or (
                    "; ".join(result.errors)
                    if result
                    else "No prediction export was written"
                )
                or None
            )
            if job["status"] == "ok":
                try:
                    if (data_dir / "meta.json").read_bytes() != metadata_bytes:
                        raise ApprovalConflict(
                            "Dataset metadata changed during inference; run again before approving"
                        )
                    frozen = freeze_batch(spec, run.outputs, metadata)
                    if frozen:
                        atomic_write(
                            destination.parent / "approval_batch.json",
                            json.dumps(frozen, indent=2, ensure_ascii=False) + "\n",
                        )
                        job["_approval_batch"] = frozen
                        job["_offer_states"] = {}
                except (ValueError, OSError) as error:
                    job["warnings"].append(
                        f"Offer approval unavailable: {redact_secrets(str(error))}"
                    )
    except Exception as error:
        with LOCK:
            job["status"] = "failed"
            job["error"] = redact_secrets(f"{type(error).__name__}: {error}")
            for step in job["steps"]:
                if step["status"] == "queued":
                    step.update(
                        status="skipped",
                        error="Run aborted before a completion record was available",
                    )
    finally:
        with LOCK:
            job["finished_at"] = datetime.now(UTC).isoformat()


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status: int, value: object) -> None:
        body = json.dumps(redact_secrets(value), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed_request(self) -> bool:
        host = urlsplit("http://" + self.headers.get("Host", "")).hostname
        origin = self.headers.get("Origin")
        return host in ("localhost", "127.0.0.1") and (
            origin is None or origin in ORIGINS
        )

    def do_GET(self) -> None:
        if not self.allowed_request():
            self.send_json(403, {"error": "Local Studio requests only"})
            return
        path = urlsplit(self.path)
        parts = path.path.rstrip("/").split("/")
        if (
            len(parts) == 6
            and parts[1:4] == ["api", "syndicate", "runs"]
            and parts[5] == "referrals"
        ):
            self.referrals(parts[4], parse_qs(path.query))
            return
        if (
            len(parts) == 8
            and parts[1:4] == ["api", "syndicate", "runs"]
            and parts[5] == "customers"
            and parts[7] == "explain"
        ):
            self.explain(parts[4], parts[6])
            return
        try:
            if path.path == "/api/syndicate/model":
                with LOCK:
                    self.send_json(200, model_configuration())
                return
            if path.path == "/api/syndicate/workflow":
                self.send_json(200, workflow())
                return
            if parts == ["", "api", "syndicate", "runs"]:
                with LOCK:
                    self.send_json(
                        200, [snapshot(job) for job in reversed(list(JOBS.values()))]
                    )
                return
            if len(parts) >= 5 and parts[1:4] == ["api", "syndicate", "runs"]:
                with LOCK:
                    job = JOBS.get(parts[4])
                    if job is None:
                        self.send_json(
                            404,
                            {
                                "error": "Run not found; the local API may have restarted"
                            },
                        )
                        return
                    if len(parts) == 5:
                        self.send_json(200, snapshot(job))
                        return
                    if len(parts) == 6 and parts[5] == "offers":
                        query = parse_qs(path.query)
                        offset = max(0, int(query.get("offset", ["0"])[0]))
                        limit = min(100, max(1, int(query.get("limit", ["25"])[0])))
                        self.send_json(
                            200,
                            list_offers(
                                job, offset=offset, limit=limit, **approval_context(job)
                            ),
                        )
                        return
                    if len(parts) == 6 and parts[5] == "customers":
                        query = parse_qs(path.query)
                        offset = max(0, int(query.get("offset", ["0"])[0]))
                        limit = min(100, max(1, int(query.get("limit", ["25"])[0])))
                        decision = query.get("decision", [""])[0]
                        rows = job["records"].get("customers", [])
                        rows = [
                            row
                            for row in rows
                            if not decision or row.get("decision") == decision
                        ]
                        self.send_json(
                            200,
                            {"total": len(rows), "rows": rows[offset : offset + limit]},
                        )
                        return
            self.send_json(404, {"error": "Unknown endpoint"})
        except (ValueError, OSError) as error:
            self.send_json(400, {"error": str(error)})
        except Exception as error:
            self.send_json(500, {"error": f"{type(error).__name__}: {error}"})

    def referrals(self, run_id: str, query: dict[str, list[str]]) -> None:
        """Referred customers with the specific items the officer should check, built once per run."""
        try:
            offset = max(0, int(query.get("offset", ["0"])[0]))
            limit = min(100, max(1, int(query.get("limit", ["25"])[0])))
        except ValueError:
            self.send_json(400, {"error": "Invalid offset or limit"})
            return
        with LOCK:
            job = JOBS.get(run_id)
            cached = job.get("_referrals") if job else None
            records = (
                copy.deepcopy(job["records"].get("customers", []))
                if job and cached is None
                else None
            )
            dataset = job["dataset"] if job else None
        if job is None:
            self.send_json(
                404, {"error": "Run not found; the local API may have restarted"}
            )
            return
        if cached is None:
            data_dir = datasets().get(dataset or "")
            try:
                cached = referral_checks(records or [], data_dir) if data_dir else []
            except (OSError, ValueError) as error:
                self.send_json(
                    500, {"error": f"Could not read the run's transactions: {error}"}
                )
                return
            with LOCK:
                job["_referrals"] = cached
        self.send_json(
            200, {"total": len(cached), "rows": cached[offset : offset + limit]}
        )

    def explain(self, run_id: str, customer_id: str) -> None:
        """Stream the approver-facing explanation of one stored customer decision as plain text."""
        with LOCK:
            job = JOBS.get(run_id)
            record = next(
                (
                    copy.deepcopy(row)
                    for row in (job or {}).get("records", {}).get("customers", [])
                    if row.get("customer_id") == customer_id
                ),
                None,
            )
        if job is None:
            self.send_json(
                404, {"error": "Run not found; the local API may have restarted"}
            )
            return
        if record is None:
            self.send_json(404, {"error": f"No decision for {customer_id} in this run"})
            return
        try:
            model = make_model()
        except Exception as error:
            self.send_json(
                409,
                {
                    "error": redact_secrets(
                        f"The configured model could not start: {error}"
                    )
                },
            )
            return
        if model is None:
            self.send_json(
                409,
                {
                    "error": "Configure a model (in the Categorise or Pre-underwrite card) to get a plain-language summary"
                },
            )
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            for piece in stream_explanation(model, record):
                self.wfile.write(redact_secrets(piece).encode("utf-8"))
                self.wfile.flush()
        except ConnectionError:
            return  # The approver closed the summary (aborted, reset or broken pipe); nothing left to send to.
        except Exception as error:
            with contextlib.suppress(ConnectionError):
                self.wfile.write(
                    redact_secrets(
                        f"\n\n[The summary stopped: {type(error).__name__}: {error}]"
                    ).encode("utf-8")
                )

    def do_POST(self) -> None:
        if not self.allowed_request():
            self.send_json(403, {"error": "Local Studio requests only"})
            return
        parts = self.path.rstrip("/").split("/")
        offer_action = (
            parts[6]
            if len(parts) == 7
            and parts[1:4] == ["api", "syndicate", "runs"]
            and parts[5] == "offers"
            and parts[6] in ("approve", "revoke")
            else None
        )
        approval_route = offer_action is not None
        if (
            self.path not in ("/api/syndicate/runs", "/api/syndicate/model")
            and not approval_route
        ):
            self.send_json(404, {"error": "Unknown endpoint"})
            return
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Use application/json")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 262144:
                raise ValueError("Invalid request body size")
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object")
            if approval_route:
                with LOCK:
                    job = JOBS.get(parts[4])
                    if job is None:
                        self.send_json(
                            404,
                            {
                                "error": "Run not found; run and review the workflow in this server session"
                            },
                        )
                        return
                    action = (
                        approve_and_write
                        if offer_action == "approve"
                        else revoke_approval
                    )
                    result = action(job, payload, **approval_context(job))
                    self.send_json(200, result)
                return
            if self.path == "/api/syndicate/model":
                with LOCK:
                    if any(job["status"] == "running" for job in JOBS.values()):
                        raise RuntimeError(
                            "Wait for the active run to finish before changing model settings"
                        )
                    self.send_json(200, save_model_configuration(payload))
                return
            self.send_json(202, start_run(payload))
        except (RuntimeError, ApprovalConflict) as error:
            self.send_json(409, {"error": str(error)})
        except (ValueError, TypeError) as error:
            self.send_json(400, {"error": str(error)})
        except Exception as error:
            self.send_json(500, {"error": f"{type(error).__name__}: {error}"})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    load_local_environment(ROOT / ".env")
    print(
        "Syndicate API: http://127.0.0.1:8000 (dry-run inference; explicit selected-offer approval writes local outbox)"
    )
    ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()


if __name__ == "__main__":
    main()
