"""compute_kpis: interface stub; core behaviour is not implemented."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult


class ComputeKpisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ComputeKpisOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_count: int


class ComputeKpisSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ComputeKpis(Block[ComputeKpisInput, ComputeKpisOutput]):
    name = "compute_kpis"
    input_model = ComputeKpisInput
    output_model = ComputeKpisOutput
    settings_model = ComputeKpisSettings

    def run(
        self, inputs: ComputeKpisInput, ctx: BlockContext
    ) -> BlockResult[ComputeKpisOutput]:
        # TODO: implement the responsibilities and completion checklist in README.md.
        raise NotImplementedError("compute_kpis is a stub; implement before use")
