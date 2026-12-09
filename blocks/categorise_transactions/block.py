"""categorise_transactions: interface stub; core behaviour is not implemented."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult


class LabelCategory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    txn_id: str
    category: Literal[
        "salary",
        "business_income",
        "other_income",
        "rent",
        "home_loan_payment",
        "loan_payment",
        "card_payment",
        "own_transfer",
        "groceries",
        "utilities",
        "dining_shopping",
        "travel",
        "gambling",
        "property_related",
        "cash",
        "other",
    ]


class CategoriseTransactionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CategoriseTransactionsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_categories: list[LabelCategory]


class CategoriseTransactionsSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["rules_only", "model_only", "hybrid"] = "hybrid"

    confidence_threshold: float = Field(default=0.8, ge=0, le=1)

    batch_size: int = Field(default=50, ge=1)


class CategoriseTransactions(
    Block[CategoriseTransactionsInput, CategoriseTransactionsOutput]
):
    name = "categorise_transactions"
    input_model = CategoriseTransactionsInput
    output_model = CategoriseTransactionsOutput
    settings_model = CategoriseTransactionsSettings

    def run(
        self, inputs: CategoriseTransactionsInput, ctx: BlockContext
    ) -> BlockResult[CategoriseTransactionsOutput]:
        # TODO: implement the responsibilities and completion checklist in README.md.
        raise NotImplementedError(
            "categorise_transactions is a stub; implement before use"
        )
