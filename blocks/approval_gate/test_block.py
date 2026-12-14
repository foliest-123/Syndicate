"""Behaviour tests for approval_gate."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from contract.block import make_context
from contract.graph import GraphFile
from contract.store import Store

from .block import (
    ApprovalGate,
    ApprovalGateInput,
    ApprovalGateOutput,
    decision_version,
)

POLICY = """# Home loan credit policy

## 3. Referrals
§3.4 A single credit over 3 times net monthly income or over INR 5,00,000 is
referred unless its description names its source.
§3.5 A credit described as a gift is always referred.

## 5. Rate bands
§5.1 Score bands A, B and C give rate bands 1, 2 and 3.
"""


def decision(cid: str, kind: str, **extra: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "customer_id": cid,
        "has_intent": kind != "no_offer",
        "decision": kind,
        "max_amount": 3004865 if kind == "offer" else None,
        "rate_band": 1 if kind == "offer" else None,
        "deciding_clauses": ["§5.1"] if kind == "offer" else ["§3.4"],
        "evidence": [{"source": "customers.csv", "id": cid, "quote": "x"}],
    }
    record.update(extra)
    return record


def store_with(tmp_path: Path, *, policy: bool = True) -> Store:
    if policy:
        (tmp_path / "policy").mkdir()
        (tmp_path / "policy" / "credit_policy.md").write_text(POLICY, encoding="utf-8")
    store = Store()
    if policy:
        store.load_dir(tmp_path)
    return store


def run(
    store: Store, decisions: list[dict[str, Any]], **inputs: Any
) -> ApprovalGateOutput:
    ctx = make_context(store=store)
    payload = ApprovalGateInput.model_validate({"decisions": decisions, **inputs})
    return ApprovalGate().run(payload, ctx).output


def test_offers_go_into_the_batch_unapproved_with_a_version(tmp_path: Path) -> None:
    out = run(
        store_with(tmp_path),
        [decision("CU0001", "offer"), decision("CU0002", "no_offer")],
    )
    assert [o.customer_id for o in out.offers] == ["CU0001"]
    offer = out.offers[0]
    assert offer.approved is False and offer.approved_version is None
    assert offer.reviewer is None
    assert offer.decision_version == decision_version("CU0001", 3004865, 1, ["§5.1"])
    assert out.explanation_packs == [] and out.excluded_customer_ids == []
    assert "Nothing is approved yet" in out.summary


def test_the_version_changes_with_any_term_and_ignores_clause_order() -> None:
    base = decision_version("CU0001", 3000000, 1, ["§2.1", "§5.1"])
    assert base.startswith("v1-") and len(base) == 19
    assert base == decision_version("CU0001", 3000000, 1, ["§5.1", "§2.1"])
    assert base != decision_version("CU0001", 2999999, 1, ["§2.1", "§5.1"])
    assert base != decision_version("CU0001", 3000000, 2, ["§2.1", "§5.1"])
    assert base != decision_version("CU0002", 3000000, 1, ["§2.1", "§5.1"])
    assert base != decision_version("CU0001", 3000000, 1, ["§2.1"])


def test_every_referral_gets_a_pack_with_clause_text_and_flagged_txns(
    tmp_path: Path,
) -> None:
    flagged = {
        "source": "transactions.csv",
        "id": "TX00000042",
        "quote": "RTGS/CR/UTR 9",
    }
    refer = decision("CU0003", "refer", evidence=[flagged])
    out = run(store_with(tmp_path), [refer])
    assert out.offers == []
    (pack,) = out.explanation_packs
    assert pack.customer_id == "CU0003"
    assert pack.clause_texts["§3.4"].startswith("A single credit over 3 times")
    assert [e.id for e in pack.flagged_transactions] == ["TX00000042"]
    assert "§3.4" in pack.reason and "TX00000042" in pack.reason
    assert "kpi.customer not available: KPIs not shown" in pack.open_issues


def test_offers_without_valid_terms_are_excluded(tmp_path: Path) -> None:
    bad = decision("CU0004", "offer", max_amount=0)
    no_band = decision("CU0005", "offer", rate_band=None)
    out = run(store_with(tmp_path), [bad, no_band])
    assert out.offers == []
    assert out.excluded_customer_ids == ["CU0004", "CU0005"]


def test_duplicate_records_are_excluded_not_batched_twice(tmp_path: Path) -> None:
    out = run(
        store_with(tmp_path), [decision("CU0001", "offer"), decision("CU0001", "offer")]
    )
    assert len(out.offers) == 1 and out.excluded_customer_ids == ["CU0001"]


def test_kpis_and_graph_context_are_added_when_available(tmp_path: Path) -> None:
    store = store_with(tmp_path)
    store.write(
        "kpi.customer",
        [{"customer_id": "CU0003", "net_monthly_income": 100000.0, "signals": "rent"}],
    )
    graph = GraphFile.model_validate(
        {
            "nodes": [
                {"id": "customer:CU0003", "type": "customer",
                 "props": {"customer_id": "CU0003"}},
                {"id": "customer:CU0007", "type": "customer",
                 "props": {"customer_id": "CU0007"}},
                {"id": "account:AC00010", "type": "account", "props": {}},
                {"id": "loan:CU0003:0", "type": "loan", "props": {}},
                {"id": "lender:Quillon Credit", "type": "lender", "props": {}},
            ],
            "edges": [
                {"source": "customer:CU0003", "target": "account:AC00010", "type": "holds"},
                {"source": "customer:CU0007", "target": "account:AC00010", "type": "holds"},
                {"source": "customer:CU0003", "target": "loan:CU0003:0", "type": "has_loan"},
                {"source": "loan:CU0003:0", "target": "lender:Quillon Credit",
                 "type": "lent_by"},
            ],
        }
    )  # fmt: skip
    out = run(store, [decision("CU0003", "refer")], graph=graph)
    (pack,) = out.explanation_packs
    assert pack.kpis == {"net_monthly_income": 100000.0, "signals": "rent"}
    assert "holds account:AC00010" in pack.graph_context
    assert any("also held by customer:CU0007" in line for line in pack.graph_context)
    assert any("lent_by lender:Quillon Credit" in line for line in pack.graph_context)
    assert not any("KPIs" in issue for issue in pack.open_issues)


def test_without_a_readable_policy_the_pack_says_so(tmp_path: Path) -> None:
    out = run(store_with(tmp_path, policy=False), [decision("CU0003", "refer")])
    (pack,) = out.explanation_packs
    assert pack.clause_texts == {}
    assert pack.reason.startswith("referred under §3.4")
    assert any("policy not readable" in issue for issue in pack.open_issues)


def test_preparing_the_batch_writes_nothing(tmp_path: Path) -> None:
    store = store_with(tmp_path)
    ctx = make_context(store=store, outbox_dir=tmp_path / "outbox", dry_run=False)
    payload = ApprovalGateInput.model_validate(
        {"decisions": [decision("CU0001", "offer"), decision("CU0003", "refer")]}
    )
    result = ApprovalGate().run(payload, ctx)
    assert result.record.writes == []
    assert not (tmp_path / "outbox").exists()
    assert {d.decision for d in result.record.decisions} == {"pending_approval"}
