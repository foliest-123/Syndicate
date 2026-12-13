"""Version-bound local offer review and delivery for Studio.

The browser submits identifiers/versions only. Offer terms, evidence, metadata
and send settings always come from the completed server-side run snapshot.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from contract.block import BlockContext
from contract.store import Outbox, Store
from usecase.run import ROOT as ROOT  # re-exported: tests patch it
from usecase.run import load_block as load_block
from usecase.studio_paths import STATE as STATE  # tests patch it


class ApprovalConflict(ValueError):
    """The batch/version is stale, unavailable or already superseded."""


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()


def freeze_batch(
    spec: dict[str, Any], outputs: dict[str, Any], metadata: dict[str, Any]
) -> dict[str, Any] | None:
    steps = spec["steps"]
    batch_step = next(
        (step for step in steps if step.get("block") == "approval_gate"), None
    )
    guard_step = next(
        (step for step in steps if step.get("block") == "policy_guard"), None
    )
    sender_step = next(
        (step for step in steps if step.get("block") == "send_offer"), None
    )
    if not batch_step or not guard_step:
        return None
    batch, guarded = outputs.get(batch_step["id"]), outputs.get(guard_step["id"])
    if batch is None or guarded is None:
        return None
    guard_data = guarded.model_dump(mode="json")
    decisions = {row["customer_id"]: row for row in guard_data["decisions"]}
    offers = batch.model_dump(mode="json")["offers"]
    ids = [row["customer_id"] for row in offers]
    if len(ids) != len(set(ids)):
        raise ApprovalConflict("The approval batch contains duplicate customers")
    for offer in offers:
        original = decisions.get(offer["customer_id"])
        if (
            original is None
            or original["decision"] != "offer"
            or not original["has_intent"]
        ):
            raise ApprovalConflict(
                "Only guarded offers with verified intent can be approved"
            )
        for field in (
            "customer_id",
            "has_intent",
            "decision",
            "max_amount",
            "rate_band",
            "deciding_clauses",
            "evidence",
        ):
            if offer[field] != original[field]:
                raise ApprovalConflict(
                    "The approval batch differs from the guarded decisions"
                )
    source = {
        "offers": offers,
        "metadata": copy.deepcopy(metadata),
        "send_settings": sender_step.get("settings", {}) if sender_step else {},
        "enabled": bool(sender_step) and guard_data.get("policy_checked") is True,
        "reason": ""
        if sender_step and guard_data.get("policy_checked") is True
        else 'Connect "Prepare officer review" → "Credit officer approval" → "Prepare approved offers" and ensure "Check credit policy" verifies the supplied policy.',
    }
    return {"source": source, "batch_version": digest(source)}


def checked_source(job: dict[str, Any]) -> dict[str, Any]:
    frozen = job.get("_approval_batch")
    if not frozen or digest(frozen["source"]) != frozen["batch_version"]:
        raise ApprovalConflict(
            "The stored batch is unavailable or changed; run the workflow again"
        )
    source: dict[str, Any] = frozen["source"]
    return source


def approval_reason(job: dict[str, Any], *, latest: bool, busy: bool) -> str:
    if job["status"] != "ok" or not (job.get("summary") or {}).get("complete"):
        return "Only a completed successful run can be approved."
    if not job.get("_approval_batch"):
        return 'No reviewable batch is stored. Add and connect "Prepare officer review" → "Credit officer approval" → "Prepare approved offers", then run the workflow.'
    source = checked_source(job)
    if not source["enabled"]:
        return str(source["reason"])
    if not latest:
        return "A newer guarded run supersedes this batch. Review the latest run."
    if busy:
        return "Wait for the active pipeline run to finish before approving offers."
    return ""


def list_offers(
    job: dict[str, Any], *, latest: bool, busy: bool, offset: int, limit: int
) -> dict[str, Any]:
    reason = approval_reason(job, latest=latest, busy=busy)
    frozen = job.get("_approval_batch")
    source = checked_source(job) if frozen else None
    offers = source["offers"] if source else []
    states = job.get("_offer_states", {})
    written = sum(state["status"] == "written" for state in states.values())
    rows = []
    for offer in offers[offset : offset + limit]:
        state = states.get(offer["customer_id"], {})
        approved = state.get("status") in (
            "written",
            "write_failed",
            "approved_pending_write",
        )
        rows.append(
            {
                **copy.deepcopy(offer),
                "status": state.get("status", "pending"),
                "approved": approved,
                "approved_version": state.get("decision_version") if approved else None,
                "reviewer": state.get("reviewer"),
                "approved_at": state.get("approved_at"),
                "outbox_path": state.get("outbox_path"),
                "write_error": state.get("error"),
                "revoked_by": state.get("revoked_by"),
                "revoked_at": state.get("revoked_at"),
            }
        )
    metadata = source["metadata"] if source else {}
    return {
        "run_id": job["id"],
        "batch_version": frozen["batch_version"] if frozen else None,
        "can_approve": not reason,
        "reason": reason,
        "total": len(offers),
        "written": written,
        "pending": len(offers) - written,
        "rows": rows,
        "as_of_date": metadata.get("as_of_date"),
        "lender": metadata.get("params", {}).get("bank_name"),
        "tenor_years": metadata.get("params", {}).get("tenor_years"),
        "audit_path": f"runs/studio/{job['id']}/approvals/",
    }


class PreviewOutbox(Outbox):
    """Run the real sender checks and capture planned text without writing files."""

    def __init__(self, folder: Path) -> None:
        super().__init__(folder, dry_run=True)
        self.letters: dict[str, str] = {}

    def write(self, name: str, text: str) -> Path | None:
        result = super().write(name, text)
        self.letters[name] = text
        return result


def safe_outbox() -> Path:
    folder = STATE / "outbox"
    if folder.resolve() != folder:
        raise ApprovalConflict("The local outbox must not be a redirected directory")
    return folder


def atomic_write(path: Path, text: str) -> None:
    """Each individual offer/receipt is replaced atomically, never half-written."""
    if (
        path.is_symlink()
        or not path.resolve().is_relative_to(STATE.resolve())
        or path.resolve().parent != path.parent.resolve()
    ):
        raise ApprovalConflict("Refusing a redirected output file")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def prepare_letters(
    source: dict[str, Any], selected: list[dict[str, Any]], reviewer: str
) -> dict[str, str]:
    loaded = load_block(ROOT / "blocks", "send_offer")
    store = Store()
    store.meta = copy.deepcopy(source["metadata"])
    outbox = PreviewOutbox(safe_outbox())
    context = BlockContext(
        store=store,
        settings=source["send_settings"],
        dry_run=True,
        outbox=outbox,
        model=None,
        log=lambda _: None,
        block_name="send_offer",
        block_version=loaded.manifest.version,
    )
    inputs = loaded.block.input_model.model_validate(
        {
            "offers": [
                {
                    **offer,
                    "approved": True,
                    "approved_version": offer["decision_version"],
                    "reviewer": reviewer,
                }
                for offer in selected
            ]
        }
    )
    result = loaded.block.run(inputs, context).output.model_dump(mode="json")
    if result["skipped"] or set(result["planned_customer_ids"]) != {
        row["customer_id"] for row in selected
    }:
        raise ApprovalConflict(
            "Selected offers failed the sender's exact-version checks; no files were written"
        )
    return outbox.letters


def approve_and_write(
    job: dict[str, Any], payload: dict[str, Any], *, latest: bool, busy: bool
) -> dict[str, Any]:
    """Called under the API lock; validate the entire selection before side effects."""
    if set(payload) != {"batch_version", "reviewer", "offers"}:
        raise ValueError(
            "Submit only batch_version, reviewer and selected offer identifiers/versions"
        )
    reason = approval_reason(job, latest=latest, busy=busy)
    if reason:
        raise ApprovalConflict(reason)
    frozen = job["_approval_batch"]
    if payload["batch_version"] != frozen["batch_version"]:
        raise ApprovalConflict(
            "The reviewed batch version is stale; refresh and review it again"
        )
    reviewer, selection = payload["reviewer"], payload["offers"]
    if (
        not isinstance(reviewer, str)
        or not reviewer.strip()
        or len(reviewer) > 254
        or any(ord(c) < 32 for c in reviewer)
    ):
        raise ValueError("Enter a valid reviewer name or email")
    if not isinstance(selection, list) or not 1 <= len(selection) <= 1000:
        raise ValueError("Select between one and 1000 offers")
    source = checked_source(job)
    available = {row["customer_id"]: row for row in source["offers"]}
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in selection:
        if not isinstance(row, dict) or set(row) != {"customer_id", "decision_version"}:
            raise ValueError(
                "Each selection needs only customer_id and decision_version"
            )
        cid = row["customer_id"]
        if (
            not isinstance(cid, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", cid)
            or cid in seen
        ):
            raise ValueError("Selected customer identifiers must be valid and unique")
        offer = available.get(cid)
        if offer is None or row["decision_version"] != offer["decision_version"]:
            raise ApprovalConflict(
                "A selected offer is unavailable or its exact decision version changed"
            )
        if not offer["deciding_clauses"]:
            raise ApprovalConflict("An offer has no deciding policy clauses")
        seen.add(cid)
        selected.append(copy.deepcopy(offer))
    # The real sender independently recomputes every selected terms hash here.
    letters = prepare_letters(source, selected, reviewer.strip())
    states = job.setdefault("_offer_states", {})
    folder = safe_outbox()
    prepared: list[dict[str, Any]] = []
    already_written: list[str] = []
    now = datetime.now(UTC).isoformat()
    for name, text in letters.items():
        letter = json.loads(text)
        cid = letter["customer_id"]
        destination = folder / name
        state = states.get(cid, {})
        if state.get("status") == "written":
            if (
                not destination.is_file()
                or destination.is_symlink()
                or hashlib.sha256(destination.read_bytes()).hexdigest()
                != state["file_digest"]
            ):
                raise ApprovalConflict(
                    "A previously written offer file changed; create and review a new batch"
                )
            already_written.append(cid)
            continue
        if destination.is_symlink() or destination.resolve().parent != folder.resolve():
            raise ApprovalConflict("Refusing a redirected outbox file")
        letter.update(
            approved=True,
            approved_version=letter["decision_version"],
            approved_at=now,
            approval_run_id=job["id"],
            approval_batch_version=frozen["batch_version"],
        )
        contents = json.dumps(letter, indent=2, ensure_ascii=False) + "\n"
        prepared.append(
            {
                "customer_id": cid,
                "decision_version": letter["decision_version"],
                "outbox_path": f"outbox/{name}",
                "file_digest": hashlib.sha256(contents.encode("utf-8")).hexdigest(),
                "contents": contents,
            }
        )
    if not prepared:
        return {
            "written_customer_ids": [],
            "already_written_customer_ids": already_written,
            "failed": [],
            "receipt_path": None,
        }
    action_id = uuid.uuid4().hex
    audit_path = (
        STATE / "runs" / "studio" / job["id"] / "approvals" / f"{action_id}.json"
    )
    receipt: dict[str, Any] = {
        "id": action_id,
        "run_id": job["id"],
        "batch_version": frozen["batch_version"],
        "reviewer": reviewer.strip(),
        "approved_at": now,
        "status": "approved_pending_write",
        "offers": [
            {key: value for key, value in row.items() if key != "contents"}
            for row in prepared
        ],
    }
    # Approval evidence is durable before any corresponding outbox write.
    atomic_write(audit_path, json.dumps(receipt, indent=2) + "\n")
    written: list[str] = []
    failed: list[dict[str, str]] = []
    for row, audit_row in zip(prepared, receipt["offers"], strict=True):
        state = {key: value for key, value in row.items() if key != "contents"}
        state.update(
            reviewer=reviewer.strip(),
            approved_at=now,
            status="approved_pending_write",
            approved=True,
            approved_version=row["decision_version"],
        )
        states[row["customer_id"]] = state
        try:
            atomic_write(folder / Path(row["outbox_path"]).name, row["contents"])
            state["status"] = "written"
            written.append(row["customer_id"])
        except (OSError, ApprovalConflict) as error:
            state.update(
                status="write_failed",
                error=f"{type(error).__name__}: local file could not be written",
            )
            failed.append({"customer_id": row["customer_id"], "error": state["error"]})
        audit_row.update(status=state["status"], error=state.get("error"))
        receipt["status"] = "writing"
        atomic_write(audit_path, json.dumps(receipt, indent=2) + "\n")
    receipt["status"] = "partial" if failed else "written"
    atomic_write(audit_path, json.dumps(receipt, indent=2) + "\n")
    return {
        "written_customer_ids": written,
        "already_written_customer_ids": already_written,
        "failed": failed,
        "receipt_path": str(audit_path.relative_to(STATE)),
    }


def revoke_approval(
    job: dict[str, Any], payload: dict[str, Any], *, latest: bool, busy: bool
) -> dict[str, Any]:
    """Remove approvals: delete each offer's unchanged outbox file and return it to pending.

    Called under the API lock. Every selected file is checked before any is removed, and the
    receipt naming the reviewer is written before the first deletion.
    """
    if set(payload) != {"reviewer", "customer_ids"}:
        raise ValueError("Submit only reviewer and customer_ids")
    reason = approval_reason(job, latest=latest, busy=busy)
    if reason:
        raise ApprovalConflict(reason)
    reviewer, ids = payload["reviewer"], payload["customer_ids"]
    if (
        not isinstance(reviewer, str)
        or not reviewer.strip()
        or len(reviewer) > 254
        or any(ord(c) < 32 for c in reviewer)
    ):
        raise ValueError("Enter a valid reviewer name or email")
    reviewer = reviewer.strip()
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 1000
        or len(set(map(str, ids))) != len(ids)
    ):
        raise ValueError("Select between one and 1000 distinct approved offers")
    states = job.setdefault("_offer_states", {})
    folder = safe_outbox()
    plan: list[tuple[str, dict[str, Any], Path | None]] = []
    for cid in ids:
        if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", cid):
            raise ValueError("Customer identifiers must be valid")
        state = states.get(cid)
        if not state or state.get("status") not in (
            "written",
            "write_failed",
            "approved_pending_write",
        ):
            raise ApprovalConflict(f"{cid} is not approved")
        path = (
            folder / Path(state["outbox_path"]).name
            if state.get("outbox_path")
            else None
        )
        if path is not None and path.exists():
            if path.is_symlink() or path.resolve().parent != folder.resolve():
                raise ApprovalConflict("Refusing a redirected outbox file")
            if state.get("status") == "written" and hashlib.sha256(
                path.read_bytes()
            ).hexdigest() != state.get("file_digest"):
                raise ApprovalConflict(
                    f"The outbox file for {cid} changed after approval; it was not removed"
                )
        plan.append((cid, state, path))
    now = datetime.now(UTC).isoformat()
    action_id = uuid.uuid4().hex
    audit_path = (
        STATE / "runs" / "studio" / job["id"] / "approvals" / f"{action_id}.json"
    )
    receipt: dict[str, Any] = {
        "id": action_id,
        "run_id": job["id"],
        "action": "revoke",
        "reviewer": reviewer,
        "revoked_at": now,
        "offers": [
            {
                "customer_id": cid,
                "approved_by": state.get("reviewer"),
                "decision_version": state.get("decision_version"),
            }
            for cid, state, _ in plan
        ],
    }
    atomic_write(audit_path, json.dumps(receipt, indent=2) + "\n")
    for cid, _, path in plan:
        if path is not None:
            path.unlink(missing_ok=True)
        states[cid] = {"status": "pending", "revoked_by": reviewer, "revoked_at": now}
    return {
        "revoked_customer_ids": [cid for cid, _, _ in plan],
        "receipt_path": str(audit_path.relative_to(STATE)),
    }
