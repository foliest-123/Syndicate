"""detect_intent: interface stub; core behaviour is not implemented."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult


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


class DetectIntentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DetectIntentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    records: list[IntentRecord]


class DetectIntentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DetectIntent(Block[DetectIntentInput, DetectIntentOutput]):
    name = "detect_intent"
    input_model = DetectIntentInput
    output_model = DetectIntentOutput
    settings_model = DetectIntentSettings

    def run(
        self, inputs: DetectIntentInput, ctx: BlockContext
    ) -> BlockResult[DetectIntentOutput]:
        # TODO: implement the responsibilities and completion checklist in README.md.
        raise NotImplementedError("detect_intent is a stub; implement before use")
