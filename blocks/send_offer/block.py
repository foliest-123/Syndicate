"""send_offer: interface stub; core behaviour is not implemented."""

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


class SendOfferInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offers: list[OfferRecord]


class SendOfferOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    planned_customer_ids: list[str]

    written_customer_ids: list[str]

    skipped_customer_ids: list[str]


class SendOfferSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SendOffer(Block[SendOfferInput, SendOfferOutput]):
    name = "send_offer"
    input_model = SendOfferInput
    output_model = SendOfferOutput
    settings_model = SendOfferSettings

    def run(
        self, inputs: SendOfferInput, ctx: BlockContext
    ) -> BlockResult[SendOfferOutput]:
        # TODO: implement the responsibilities and completion checklist in README.md.
        raise NotImplementedError("send_offer is a stub; implement before use")
