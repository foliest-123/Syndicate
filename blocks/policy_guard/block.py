"""policy_guard: interface stub; core behaviour is not implemented."""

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


class PolicyGuardInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[DecisionRecord]


class PolicyGuardOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[DecisionRecord]


class PolicyGuardSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PolicyGuard(Block[PolicyGuardInput, PolicyGuardOutput]):
    name = "policy_guard"
    input_model = PolicyGuardInput
    output_model = PolicyGuardOutput
    settings_model = PolicyGuardSettings

    def run(
        self, inputs: PolicyGuardInput, ctx: BlockContext
    ) -> BlockResult[PolicyGuardOutput]:
        # TODO: implement the responsibilities and completion checklist in README.md.
        raise NotImplementedError("policy_guard is a stub; implement before use")
