"""pre_underwrite: interface stub; core behaviour is not implemented."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.graph import GraphFile


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    id: str
    quote: str


class IntentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: str
    has_intent: bool
    signals_fired: list[Literal["savings", "rent", "loan_ending", "property"]]
    evidence: list[Evidence]


class DecisionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: str
    has_intent: bool
    decision: Literal["offer", "refer", "no_offer"]
    max_amount: int | None = Field(ge=0)
    rate_band: Literal[1, 2, 3] | None
    deciding_clauses: list[str] = Field(min_length=1)
    evidence: list[Evidence]


class PreUnderwriteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: list[IntentRecord]

    graph: GraphFile


class PreUnderwriteOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[DecisionRecord]


class PreUnderwriteSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_max_cases: int = Field(default=20, ge=0)

    agent_max_steps: int = Field(default=8, ge=1)

    agent_max_cost_usd: float = Field(default=2.0, gt=0)


class PreUnderwrite(Block[PreUnderwriteInput, PreUnderwriteOutput]):
    name = "pre_underwrite"
    input_model = PreUnderwriteInput
    output_model = PreUnderwriteOutput
    settings_model = PreUnderwriteSettings

    def run(
        self, inputs: PreUnderwriteInput, ctx: BlockContext
    ) -> BlockResult[PreUnderwriteOutput]:
        # TODO: implement the responsibilities and completion checklist in README.md.
        raise NotImplementedError("pre_underwrite is a stub; implement before use")
