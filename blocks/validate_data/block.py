"""validate_data: interface stub; core behaviour is not implemented."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult


class ValidateDataInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ValidateDataOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid: bool

    issues: list[str]


class ValidateDataSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ValidateData(Block[ValidateDataInput, ValidateDataOutput]):
    name = "validate_data"
    input_model = ValidateDataInput
    output_model = ValidateDataOutput
    settings_model = ValidateDataSettings

    def run(
        self, inputs: ValidateDataInput, ctx: BlockContext
    ) -> BlockResult[ValidateDataOutput]:
        # TODO: implement the responsibilities and completion checklist in README.md.
        raise NotImplementedError("validate_data is a stub; implement before use")
