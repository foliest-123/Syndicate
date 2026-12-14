"""Regression coverage for explicit Studio approval (no model or pipeline calls)."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from blocks.send_offer.block import decision_version
from usecase import studio_approval as approval


@pytest.fixture
def review_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    original_loader = approval.load_block
    original_root = approval.ROOT
    monkeypatch.setattr(approval, "ROOT", tmp_path)
    monkeypatch.setattr(approval, "STATE", tmp_path)
    monkeypatch.setattr(
        approval,
        "load_block",
        lambda _folder, name: original_loader(original_root / "blocks", name),
    )
    offers = []
    for customer in ("C001", "C002"):
        offers.append(
            {
                "customer_id": customer,
                "has_intent": True,
                "decision": "offer",
                "max_amount": 1_000_000,
                "rate_band": 1,
                "deciding_clauses": ["§1.1"],
                "evidence": [
                    {"source": "policy", "id": "§1.1", "quote": "Eligible offer"}
                ],
                "decision_version": decision_version(customer, 1_000_000, 1, ["§1.1"]),
                "approved": False,
                "approved_version": None,
                "reviewer": None,
            }
        )
    source = {
        "offers": offers,
        "metadata": {
            "as_of_date": "2026-12-01",
            "params": {"bank_name": "Example Bank", "tenor_years": 20},
        },
        "send_settings": {},
        "enabled": True,
        "reason": "",
    }
    return {
        "id": "test-run",
        "status": "ok",
        "summary": {"complete": True},
        "_approval_batch": {"source": source, "batch_version": approval.digest(source)},
        "_offer_states": {},
    }


def request(job: dict[str, Any], *customers: str) -> dict[str, Any]:
    frozen = job["_approval_batch"]
    return {
        "batch_version": frozen["batch_version"],
        "reviewer": "officer@example.test",
        "offers": [
            {
                "customer_id": row["customer_id"],
                "decision_version": row["decision_version"],
            }
            for row in frozen["source"]["offers"]
            if row["customer_id"] in customers
        ],
    }


def test_only_selected_exact_version_is_written_and_retry_is_idempotent(
    review_job: dict[str, Any], tmp_path: Path
) -> None:
    payload = request(review_job, "C001")
    result = approval.approve_and_write(review_job, payload, latest=True, busy=False)
    file = tmp_path / "outbox" / "offer_C001.json"
    contents = file.read_bytes()
    letter = json.loads(contents)
    assert result["written_customer_ids"] == ["C001"]
    assert letter["approved"] is True
    assert letter["approved_version"] == payload["offers"][0]["decision_version"]
    assert letter["approval_batch_version"] == payload["batch_version"]
    assert letter["reviewer"] == payload["reviewer"]
    assert not (tmp_path / "outbox" / "offer_C002.json").exists()
    assert (tmp_path / result["receipt_path"]).is_file()
    repeat = approval.approve_and_write(review_job, payload, latest=True, busy=False)
    assert repeat["already_written_customer_ids"] == ["C001"]
    assert file.read_bytes() == contents


@pytest.mark.parametrize(
    "change", ["decision", "batch", "terms", "source", "rehashed_terms"]
)
def test_tampered_selection_or_snapshot_writes_nothing(
    review_job: dict[str, Any], tmp_path: Path, change: str
) -> None:
    payload = request(review_job, "C001")
    if change == "decision":
        payload["offers"][0]["decision_version"] = "wrong"
    elif change == "batch":
        payload["batch_version"] = "wrong"
    elif change == "terms":
        payload["offers"][0]["max_amount"] = 2_000_000
    else:
        frozen = review_job["_approval_batch"]
        frozen["source"]["offers"][0]["max_amount"] = 2_000_000
        if change == "rehashed_terms":
            frozen["batch_version"] = approval.digest(frozen["source"])
            payload["batch_version"] = frozen["batch_version"]
    with pytest.raises(ValueError):
        approval.approve_and_write(review_job, payload, latest=True, busy=False)
    assert not (tmp_path / "outbox").exists()
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    "status,complete,latest,busy",
    [
        ("failed", True, True, False),
        ("ok", False, True, False),
        ("ok", True, False, False),
        ("ok", True, True, True),
    ],
)
def test_unavailable_run_cannot_be_approved(
    review_job: dict[str, Any], status: str, complete: bool, latest: bool, busy: bool
) -> None:
    review_job.update(status=status, summary={"complete": complete})
    with pytest.raises(approval.ApprovalConflict):
        approval.approve_and_write(
            review_job, request(review_job, "C001"), latest=latest, busy=busy
        )


def test_partial_write_is_reported_and_failed_offer_can_be_retried(
    review_job: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_write = approval.atomic_write

    def fail_second_offer(path: Path, text: str) -> None:
        if path.name == "offer_C002.json":
            raise OSError("Simulated local write failure")
        original_write(path, text)

    monkeypatch.setattr(approval, "atomic_write", fail_second_offer)
    result = approval.approve_and_write(
        review_job, request(review_job, "C001", "C002"), latest=True, busy=False
    )
    assert result["written_customer_ids"] == ["C001"]
    assert result["failed"][0]["customer_id"] == "C002"
    receipt = json.loads((tmp_path / result["receipt_path"]).read_text())
    assert receipt["status"] == "partial"
    page = approval.list_offers(review_job, latest=True, busy=False, offset=0, limit=25)
    assert page["rows"][1]["approved"] is True
    assert page["rows"][1]["status"] == "write_failed"
    source = copy.deepcopy(review_job["_approval_batch"])
    monkeypatch.setattr(approval, "atomic_write", original_write)
    retry = approval.approve_and_write(
        review_job, request(review_job, "C002"), latest=True, busy=False
    )
    assert retry["written_customer_ids"] == ["C002"]
    assert review_job["_approval_batch"] == source
