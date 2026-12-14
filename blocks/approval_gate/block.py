"""approval_gate: prepare what a credit officer reviews before anything is sent.

It does not approve anything. From the guarded decisions it builds:

- the offer batch: every offer with valid terms, each stamped with a
  decision_version (a hash of the exact terms: customer, amount, rate band,
  clauses) and approved=false;
- an explanation pack for every referral: why it was referred, the clause text,
  the transactions behind it, the customer's KPIs and graph context when those
  are available, and the open issues the officer must check.

The runner's approval step that follows asks the officer. send_offer then sends
only offers whose terms still hash to the decision_version that was shown.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.graph import GraphFile
from contract.store import StoreError

VERSION_PREFIX = "v1"
CLAUSE_LINE = re.compile(r"^(§\d+\.\d+)\s+(.*)$")
TABLE_NAME = re.compile(r"^(clean|kpi)\.[a-z_][a-z0-9_]*$")
KpiValue = str | int | float | bool | None


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    id: str
    quote: str


class DecisionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: str
    has_intent: bool
    decision: Literal["offer", "refer", "no_offer"]
    max_amount: int | None = Field(ge=0)
    rate_band: Literal[1, 2, 3] | None
    deciding_clauses: list[str] = Field(min_length=1)
    evidence: list[Evidence]


class OfferRecord(DecisionRecord):
    decision: Literal["offer"] = "offer"
    max_amount: int = Field(gt=0)
    rate_band: Literal[1, 2, 3]
    decision_version: str
    approved: bool = False
    approved_version: str | None = None
    reviewer: str | None = None


class ExplanationPack(BaseModel):
    """What the credit officer reads for one referred customer."""

    model_config = ConfigDict(extra="forbid")

    customer_id: str
    reason: str
    deciding_clauses: list[str]
    clause_texts: dict[str, str] = Field(
        description="Clause ref -> text; empty when the policy is not readable"
    )
    flagged_transactions: list[Evidence]
    kpis: dict[str, KpiValue] = Field(
        description="The customer's kpi.customer row; empty when it is not built"
    )
    graph_context: list[str] = Field(
        description="Accounts, joint holders, employer and loans linked to the customer"
    )
    evidence: list[Evidence]
    open_issues: list[str]


class ApprovalGateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[DecisionRecord]
    graph: GraphFile | None = None


class ApprovalGateOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offers: list[OfferRecord]
    explanation_packs: list[ExplanationPack]
    excluded_customer_ids: list[str]
    summary: str


class ApprovalGateSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_folder: str = "policy"
    kpi_table: str = "kpi.customer"
    show_rows: int = Field(default=20, ge=0)


def decision_version(
    customer_id: str, max_amount: int, rate_band: int, deciding_clauses: list[str]
) -> str:
    """The id of one exact set of offer terms. Any change gives a new version.

    send_offer recomputes this from the record it is about to send; a mismatch
    means the terms changed after the officer saw them (stale approval).
    Recipe: sha256 of the compact, key-sorted JSON of these four fields with the
    clauses sorted, first 16 hex characters, prefixed "v1-".
    """
    terms = {
        "customer_id": customer_id,
        "max_amount": int(max_amount),
        "rate_band": int(rate_band),
        "deciding_clauses": sorted(deciding_clauses),
    }
    text = json.dumps(terms, sort_keys=True, separators=(",", ":"))
    return f"{VERSION_PREFIX}-{hashlib.sha256(text.encode()).hexdigest()[:16]}"


class ApprovalGate(Block[ApprovalGateInput, ApprovalGateOutput]):
    name = "approval_gate"
    input_model = ApprovalGateInput
    output_model = ApprovalGateOutput
    settings_model = ApprovalGateSettings

    def run(
        self, inputs: ApprovalGateInput, ctx: BlockContext
    ) -> BlockResult[ApprovalGateOutput]:
        settings = ApprovalGateSettings.model_validate(ctx.settings)
        clauses = _load_policy(ctx, settings.policy_folder)
        kpis = _load_kpis(ctx, settings.kpi_table)
        graph = _GraphIndex(inputs.graph)

        offers: list[OfferRecord] = []
        packs: list[ExplanationPack] = []
        excluded: list[str] = []
        seen: set[str] = set()
        for record in inputs.decisions:
            if record.customer_id in seen:
                excluded.append(record.customer_id)
                ctx.decide(record.customer_id, "excluded", "duplicate record")
                continue
            seen.add(record.customer_id)
            if record.decision == "offer":
                offer = _offer(record)
                if offer is None:
                    excluded.append(record.customer_id)
                    ctx.decide(
                        record.customer_id,
                        "excluded",
                        "offer without a positive amount and a rate band",
                    )
                    continue
                offers.append(offer)
                ctx.decide(
                    record.customer_id,
                    "pending_approval",
                    f"INR {offer.max_amount:,} band {offer.rate_band} "
                    f"({offer.decision_version})",
                )
            elif record.decision == "refer":
                packs.append(_pack(record, clauses, kpis, graph, settings.kpi_table))

        summary = _summary(offers, packs, excluded, settings.show_rows)
        for line in summary.splitlines():
            ctx.note(line)
        return ctx.result(
            ApprovalGateOutput(
                offers=offers,
                explanation_packs=packs,
                excluded_customer_ids=excluded,
                summary=summary,
            )
        )


def _offer(record: DecisionRecord) -> OfferRecord | None:
    if not record.max_amount or record.max_amount <= 0 or record.rate_band is None:
        return None
    return OfferRecord(
        customer_id=record.customer_id,
        has_intent=record.has_intent,
        max_amount=record.max_amount,
        rate_band=record.rate_band,
        deciding_clauses=record.deciding_clauses,
        evidence=record.evidence,
        decision_version=decision_version(
            record.customer_id,
            record.max_amount,
            record.rate_band,
            record.deciding_clauses,
        ),
        approved=False,
    )


def _pack(
    record: DecisionRecord,
    clauses: dict[str, str],
    kpis: dict[str, dict[str, KpiValue]] | None,
    graph: _GraphIndex,
    kpi_table: str,
) -> ExplanationPack:
    texts = {ref: clauses[ref] for ref in record.deciding_clauses if ref in clauses}
    flagged = [e for e in record.evidence if e.source == "transactions.csv"]
    issues: list[str] = []
    if not clauses:
        issues.append("credit policy not readable: check the cited clauses by hand")
    else:
        unknown = [ref for ref in record.deciding_clauses if ref not in clauses]
        if unknown:
            issues.append(f"cited clauses not in the policy: {', '.join(unknown)}")
    if kpis is None:
        issues.append(f"{kpi_table} not available: KPIs not shown")
    elif record.customer_id not in kpis:
        issues.append(f"no {kpi_table} row for this customer")
    context = graph.context(record.customer_id)
    if graph.empty:
        issues.append("no graph given: accounts, joint holders and loans not shown")
    findings = [
        e
        for e in record.evidence
        if e.source not in ("transactions.csv", "credit_policy.md")
    ]
    if not flagged and not findings:
        issues.append("no evidence cited: confirm the referral reason in the data")

    if texts:
        reason = "; ".join(f"{ref}: {_short(text)}" for ref, text in texts.items())
    else:
        reason = "referred under " + ", ".join(record.deciding_clauses)
    if flagged:
        reason += " | flagged: " + "; ".join(
            f"{e.id} {_short(e.quote, 60)}" for e in flagged[:3]
        )
    elif findings:
        reason += " | found: " + "; ".join(_short(e.quote, 80) for e in findings[:2])
    return ExplanationPack(
        customer_id=record.customer_id,
        reason=reason,
        deciding_clauses=record.deciding_clauses,
        clause_texts=texts,
        flagged_transactions=flagged,
        kpis=(kpis or {}).get(record.customer_id, {}),
        graph_context=context,
        evidence=record.evidence,
        open_issues=issues,
    )


def _short(text: str, limit: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _summary(
    offers: list[OfferRecord],
    packs: list[ExplanationPack],
    excluded: list[str],
    show_rows: int,
) -> str:
    total = sum(o.max_amount for o in offers)
    lines = [
        f"Approval batch: {len(offers)} offers (total INR {total:,}), "
        f"{len(packs)} referral packs, {len(excluded)} excluded. "
        "Nothing is approved yet."
    ]
    for o in offers[:show_rows]:
        lines.append(
            f"  offer {o.customer_id}  INR {o.max_amount:>12,}  band {o.rate_band}  "
            f"{' '.join(o.deciding_clauses)}  {o.decision_version}"
        )
    if len(offers) > show_rows:
        lines.append(f"  ... and {len(offers) - show_rows} more offers")
    for p in packs[:show_rows]:
        lines.append(f"  refer {p.customer_id}  {_short(p.reason, 110)}")
    if len(packs) > show_rows:
        lines.append(f"  ... and {len(packs) - show_rows} more referral packs")
    return "\n".join(lines)


def _load_policy(ctx: BlockContext, folder: str) -> dict[str, str]:
    """Clause ref -> text from the policy documents, or clean.policy_clauses."""
    clauses: dict[str, str] = {}
    documents: list[dict[str, str]] = []
    # The named folder first, then the data folder root (the runner exposes
    # DATA_DIR/*.md as documents("root"); data/SCHEMA.md C2 default).
    for name in (folder, "root"):
        try:
            documents = ctx.store.documents(name)
        except StoreError:
            continue
        if documents:
            break
    for doc in documents:
        current: str | None = None
        for line in doc["text"].splitlines():
            stripped = line.strip()
            match = CLAUSE_LINE.match(stripped)
            if match:
                current = match.group(1)
                clauses[current] = match.group(2).strip()
            elif not stripped or stripped.startswith("#"):
                current = None
            elif current is not None:
                clauses[current] += " " + stripped
    if not clauses and "clean.policy_clauses" in ctx.store.tables():
        for row in ctx.store.query("SELECT clause_id, text FROM clean.policy_clauses"):
            clauses[str(row["clause_id"]).strip()] = str(row["text"])
    return clauses


def _load_kpis(ctx: BlockContext, table: str) -> dict[str, dict[str, KpiValue]] | None:
    """customer_id -> its KPI row, or None when the table is not built yet."""
    if not TABLE_NAME.match(table) or table not in ctx.store.tables():
        return None
    rows: dict[str, dict[str, KpiValue]] = {}
    for row in ctx.store.query(f"SELECT * FROM {table}"):  # table name from settings
        if "customer_id" not in row:
            return None
        rows[str(row["customer_id"])] = {
            key: _plain(value) for key, value in row.items() if key != "customer_id"
        }
    return rows


def _plain(value: object) -> KpiValue:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dt.date | dt.datetime):
        return value.isoformat()
    return str(value)


class _GraphIndex:
    """One-hop context for a customer from the GraphFile build_graph produced."""

    def __init__(self, graph: GraphFile | None) -> None:
        self.empty = graph is None or not graph.nodes
        self._types: dict[str, str] = {}
        self._customers: dict[str, str] = {}
        self._out: dict[str, list[tuple[str, str]]] = {}
        self._in: dict[str, list[tuple[str, str]]] = {}
        if graph is None:
            return
        for node in graph.nodes:
            self._types[node.id] = node.type
            if node.type == "customer":
                # Find the customer by its property, not by an assumed id prefix.
                cid = str(node.props.get("customer_id") or node.id)
                self._customers[cid] = node.id
        for edge in graph.edges:
            self._out.setdefault(edge.source, []).append((edge.type, edge.target))
            self._in.setdefault(edge.target, []).append((edge.type, edge.source))

    def context(self, customer_id: str) -> list[str]:
        node = self._customers.get(customer_id)
        if node is None:
            return []
        lines: list[str] = []
        for edge_type, other in sorted(self._out.get(node, [])):
            lines.append(f"{edge_type} {other}")
            # One more hop where it helps the officer: who else holds an account
            # (a joint holder), and who lent a loan.
            for second_type, holder in sorted(self._in.get(other, [])):
                if holder != node and self._types.get(holder) == "customer":
                    lines.append(f"  {other} is also held by {holder} ({second_type})")
            for second_type, target in sorted(self._out.get(other, [])):
                lines.append(f"  {other} {second_type} {target}")
        return lines
