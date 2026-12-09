"""Behaviour tests for send_offer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contract.block import make_context
from contract.store import Store

from .block import SendOffer, SendOfferInput, SendOfferOutput, decision_version

META = {
    "statement": 2,
    "seed": 1,
    "as_of_date": "2026-11-30",
    "params": {"bank_name": "Vellora Bank", "tenor_years": 20},
}


def offer(
    cid: str, amount: int = 3004865, band: int = 1, **extra: Any
) -> dict[str, Any]:
    clauses = ["§2.1", "§3.1", "§5.1"]
    record: dict[str, Any] = {
        "customer_id": cid,
        "has_intent": True,
        "decision": "offer",
        "max_amount": amount,
        "rate_band": band,
        "deciding_clauses": clauses,
        "evidence": [{"source": "customers.csv", "id": cid, "quote": "x"}],
        "decision_version": decision_version(cid, amount, band, clauses),
        "approved": False,
    }
    record.update(extra)
    return record


def run(
    tmp_path: Path, offers: list[dict[str, Any]], *, dry_run: bool, outbox: bool = True
) -> tuple[SendOfferOutput, Path]:
    store = Store()
    store.meta = META
    folder = tmp_path / "outbox"
    ctx = make_context(
        store=store, dry_run=dry_run, outbox_dir=folder if outbox else None
    )
    result = SendOffer().run(SendOfferInput.model_validate({"offers": offers}), ctx)
    return result.output, folder


def test_live_run_writes_one_file_per_approved_offer(tmp_path: Path) -> None:
    out, folder = run(
        tmp_path, [offer("CU0001"), offer("CU0002", band=2)], dry_run=False
    )
    assert out.written_customer_ids == ["CU0001", "CU0002"]
    assert out.planned_customer_ids == [] and out.skipped == []
    letter = json.loads((folder / "offer_CU0001.json").read_text(encoding="utf-8"))
    assert letter["max_amount_inr"] == 3004865 and letter["rate_band"] == 1
    assert letter["lender"] == "Vellora Bank" and letter["tenor_years"] == 20
    assert letter["decision_version"] == offer("CU0001")["decision_version"]


def test_dry_run_plans_and_writes_nothing(tmp_path: Path) -> None:
    out, folder = run(tmp_path, [offer("CU0001")], dry_run=True)
    assert out.planned_customer_ids == ["CU0001"]
    assert out.written_customer_ids == []
    assert not folder.exists()


def test_terms_changed_after_the_batch_are_not_sent(tmp_path: Path) -> None:
    changed = offer("CU0001")
    changed["max_amount"] = 2600000  # re-run gave a new amount; version is the old one
    out, folder = run(tmp_path, [changed], dry_run=False)
    assert out.written_customer_ids == []
    assert [(s.customer_id, s.reason) for s in out.skipped] == [
        ("CU0001", "stale_terms")
    ]
    assert not (folder / "offer_CU0001.json").exists()


def test_an_approval_for_other_terms_is_stale(tmp_path: Path) -> None:
    record = offer("CU0001", approved=True, approved_version="v1-0000000000000000")
    out, _ = run(tmp_path, [record], dry_run=False)
    assert [s.reason for s in out.skipped] == ["stale_approval"]


def test_an_approval_for_these_terms_is_sent(tmp_path: Path) -> None:
    record = offer("CU0001")
    record.update(approved=True, approved_version=record["decision_version"])
    out, _ = run(tmp_path, [record], dry_run=False)
    assert out.written_customer_ids == ["CU0001"]


def test_records_that_are_not_sendable_offers_are_skipped(tmp_path: Path) -> None:
    records = [
        offer("CU0001", decision="refer", max_amount=None, rate_band=None),
        offer("CU0002", has_intent=False),
        offer("CU0003", max_amount=0),
        offer("CU0004", decision_version=None),
    ]
    out, folder = run(tmp_path, records, dry_run=False)
    assert [(s.customer_id, s.reason) for s in out.skipped] == [
        ("CU0001", "not_an_offer"),
        ("CU0002", "no_intent"),
        ("CU0003", "invalid_terms"),
        ("CU0004", "missing_version"),
    ]
    assert out.skipped_customer_ids == ["CU0001", "CU0002", "CU0003", "CU0004"]
    assert not folder.exists()


def test_a_second_record_for_a_customer_is_not_sent_twice(tmp_path: Path) -> None:
    out, _ = run(tmp_path, [offer("CU0001"), offer("CU0001")], dry_run=False)
    assert out.written_customer_ids == ["CU0001"]
    assert [s.reason for s in out.skipped] == ["duplicate"]


def test_a_rerun_overwrites_the_same_file(tmp_path: Path) -> None:
    run(tmp_path, [offer("CU0001")], dry_run=False)
    _, folder = run(tmp_path, [offer("CU0001")], dry_run=False)
    assert sorted(p.name for p in folder.iterdir()) == ["offer_CU0001.json"]


def test_without_an_outbox_nothing_is_sent(tmp_path: Path) -> None:
    out, _ = run(tmp_path, [offer("CU0001")], dry_run=False, outbox=False)
    assert [s.reason for s in out.skipped] == ["no_outbox"]


def test_the_version_recipe_matches_approval_gate() -> None:
    # Same terms as approval_gate's test: both blocks must give the same id.
    assert decision_version("CU0001", 3000000, 1, ["§5.1", "§2.1"]) == (
        decision_version("CU0001", 3000000, 1, ["§2.1", "§5.1"])
    )
    assert decision_version("CU0001", 3000000, 1, ["§2.1"]).startswith("v1-")
