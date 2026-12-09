"""approval_gate: interface stub; core behaviour is not implemented."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult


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
    model_config = ConfigDict(extra="forbid")

    customer_id: str
    reason: str
    deciding_clauses: list[str]
    evidence: list[Evidence]


class ApprovalGateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[DecisionRecord]


class ApprovalGateOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offers: list[OfferRecord]

    explanation_packs: list[ExplanationPack]


class ApprovalGateSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ApprovalGate(Block[ApprovalGateInput, ApprovalGateOutput]):
    name = "approval_gate"
    input_model = ApprovalGateInput
    output_model = ApprovalGateOutput
    settings_model = ApprovalGateSettings

    def run(
        self, inputs: ApprovalGateInput, ctx: BlockContext
    ) -> BlockResult[ApprovalGateOutput]:
        # TODO: implement the responsibilities and completion checklist in README.md.
        raise NotImplementedError("approval_gate is a stub; implement before use")
