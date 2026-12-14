"""send_offer: write approved home loan offers to the outbox, one file each.

The manifest sets needs_approval: true, so the runner only runs this step after
an approval step (the officer's batch approval) or after asking on its own. The
block then sends only offers it can still trust:

- decision is offer, has_intent is true, a positive amount and a rate band;
- the terms still hash to the decision_version the officer was shown (the same
  recipe as approval_gate), so terms changed after the batch was built are not
  sent (stale_terms);
- when a record carries an approved_version, it must equal that version
  (stale_approval);
- one file per customer: a second record for the same customer is skipped.

In a dry run the outbox records the planned file and writes nothing. File names
are fixed per customer (offer_<customer_id>.json), so a re-run overwrites the
same file rather than sending a second offer.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

VERSION_PREFIX = "v1"
SkipReason = Literal[
    "not_an_offer",
    "no_intent",
    "invalid_terms",
    "missing_version",
    "stale_terms",
    "stale_approval",
    "duplicate",
    "no_outbox",
]


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    id: str
    quote: str


class OfferRecord(BaseModel):
    """An offer from the approval batch. Loose on purpose: a record that is not a
    sendable offer is skipped with a reason, rather than failing the whole run."""

    model_config = ConfigDict(extra="forbid")

    customer_id: str
    has_intent: bool
    decision: Literal["offer", "refer", "no_offer"] = "offer"
    max_amount: int | None
    rate_band: Literal[1, 2, 3] | None
    deciding_clauses: list[str]
    evidence: list[Evidence]
    decision_version: str | None = None
    approved: bool = False
    approved_version: str | None = None
    reviewer: str | None = None


class SkippedOffer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: str
    reason: SkipReason
    detail: str = ""


class SendOfferInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offers: list[OfferRecord]


class SendOfferOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    planned_customer_ids: list[str]
    written_customer_ids: list[str]
    skipped_customer_ids: list[str]
    skipped: list[SkippedOffer]
    summary: str


class SendOfferSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_prefix: str = Field(default="offer_", pattern=r"^[A-Za-z0-9_-]*$")


def decision_version(
    customer_id: str, max_amount: int, rate_band: int, deciding_clauses: list[str]
) -> str:
    """Same recipe as approval_gate (blocks can't import each other): sha256 of the
    compact, key-sorted JSON of the four terms, clauses sorted, first 16 hex."""
    terms = {
        "customer_id": customer_id,
        "max_amount": int(max_amount),
        "rate_band": int(rate_band),
        "deciding_clauses": sorted(deciding_clauses),
    }
    text = json.dumps(terms, sort_keys=True, separators=(",", ":"))
    return f"{VERSION_PREFIX}-{hashlib.sha256(text.encode()).hexdigest()[:16]}"


class SendOffer(Block[SendOfferInput, SendOfferOutput]):
    name = "send_offer"
    input_model = SendOfferInput
    output_model = SendOfferOutput
    settings_model = SendOfferSettings

    def run(
        self, inputs: SendOfferInput, ctx: BlockContext
    ) -> BlockResult[SendOfferOutput]:
        settings = SendOfferSettings.model_validate(ctx.settings)
        meta = ctx.store.meta or {}
        params = meta.get("params") or {}
        planned: list[str] = []
        written: list[str] = []
        skipped: list[SkippedOffer] = []
        sent: set[str] = set()

        for offer in inputs.offers:
            problem = _check(offer, sent)
            if problem is None and ctx.outbox is None:
                problem = ("no_outbox", "no outbox was given to this step")
            if problem is not None:
                reason, detail = problem
                skipped.append(
                    SkippedOffer(
                        customer_id=offer.customer_id, reason=reason, detail=detail
                    )
                )
                ctx.decide(offer.customer_id, f"skipped:{reason}", detail)
                continue
            assert ctx.outbox is not None and offer.max_amount and offer.rate_band
            sent.add(offer.customer_id)
            letter = {
                "type": "home_loan_pre_approved_offer",
                "customer_id": offer.customer_id,
                "lender": params.get("bank_name"),
                "max_amount_inr": offer.max_amount,
                "rate_band": offer.rate_band,
                "tenor_years": params.get("tenor_years"),
                "as_of_date": meta.get("as_of_date"),
                "deciding_clauses": offer.deciding_clauses,
                "decision_version": offer.decision_version,
                "reviewer": offer.reviewer,
                "evidence": [e.model_dump() for e in offer.evidence],
            }
            name = f"{settings.file_prefix}{offer.customer_id}.json"
            path = ctx.outbox.write(name, json.dumps(letter, indent=2) + "\n")
            if path is None:
                planned.append(offer.customer_id)
                ctx.decide(offer.customer_id, "planned", f"{name} (dry run)")
            else:
                written.append(offer.customer_id)
                ctx.decide(offer.customer_id, "written", str(path))

        summary = _summary(planned, written, skipped)
        ctx.note(summary)
        return ctx.result(
            SendOfferOutput(
                planned_customer_ids=planned,
                written_customer_ids=written,
                skipped_customer_ids=[s.customer_id for s in skipped],
                skipped=skipped,
                summary=summary,
            )
        )


def _check(offer: OfferRecord, sent: set[str]) -> tuple[SkipReason, str] | None:
    """Why this record must not be sent, or None when it may be."""
    if offer.decision != "offer":
        return "not_an_offer", f"decision is {offer.decision}"
    if not offer.has_intent:
        return "no_intent", "an offer without home-loan intent"
    if not offer.max_amount or offer.max_amount <= 0 or offer.rate_band is None:
        return "invalid_terms", "needs a positive max_amount and a rate_band"
    if not offer.decision_version:
        return "missing_version", "not from an approval batch (no decision_version)"
    current = decision_version(
        offer.customer_id, offer.max_amount, offer.rate_band, offer.deciding_clauses
    )
    if current != offer.decision_version:
        return (
            "stale_terms",
            f"terms changed after the batch: {offer.decision_version} -> {current}",
        )
    if offer.approved_version and offer.approved_version != offer.decision_version:
        return (
            "stale_approval",
            f"approved {offer.approved_version}, current {offer.decision_version}",
        )
    if offer.customer_id in sent:
        return "duplicate", "an offer for this customer is already in this run"
    return None


def _summary(
    planned: list[str], written: list[str], skipped: list[SkippedOffer]
) -> str:
    reasons: dict[str, int] = {}
    for s in skipped:
        reasons[s.reason] = reasons.get(s.reason, 0) + 1
    why = ", ".join(f"{k} {n}" for k, n in sorted(reasons.items())) or "none"
    return (
        f"send_offer: {len(written)} offers written, {len(planned)} planned "
        f"(dry run), {len(skipped)} skipped ({why})"
    )
