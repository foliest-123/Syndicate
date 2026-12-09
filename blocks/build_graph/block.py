"""build_graph: interface stub; core behaviour is not implemented."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult
from contract.graph import GraphFile


class BuildGraphInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BuildGraphOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graph: GraphFile


class BuildGraphSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BuildGraph(Block[BuildGraphInput, BuildGraphOutput]):
    name = "build_graph"
    input_model = BuildGraphInput
    output_model = BuildGraphOutput
    settings_model = BuildGraphSettings

    def run(
        self, inputs: BuildGraphInput, ctx: BlockContext
    ) -> BlockResult[BuildGraphOutput]:
        # TODO: implement the responsibilities and completion checklist in README.md.
        raise NotImplementedError("build_graph is a stub; implement before use")
