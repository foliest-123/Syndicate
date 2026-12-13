"""Runner model compatibility without changing the shared block contract."""

from __future__ import annotations

import logging
from collections.abc import Mapping

from contract.model import Message, Model, ModelError, OpenAIModel, RawReply
from contract.model import make_model as make_contract_model

logger = logging.getLogger(__name__)


class AzureCompatibleModel(OpenAIModel):
    """Use Chat Completions if this Azure endpoint returns an empty Responses stub.

    Some deployments accept /responses but return completed, zero-token, empty
    output. Retrying JSON repair on that transport cannot fix the empty stub.
    A nonempty or token-consuming Responses reply keeps the shared behavior.
    """

    def __init__(self, original: OpenAIModel) -> None:
        super().__init__(
            original.model_id,
            client=original._client,
            provider=original.provider,
            budget=original.budget,
            price_in_per_mtok=original.price_in_per_mtok,
            price_out_per_mtok=original.price_out_per_mtok,
        )
        self.price_note = original.price_note
        self._use_chat = False

    def _send(self, system: str, messages: list[Message], max_tokens: int) -> RawReply:
        if not self._use_chat:
            response = super()._send(system, messages, max_tokens)
            if response.text.strip() or response.input_tokens or response.output_tokens:
                return response
            self._use_chat = True
            logger.warning(
                "Azure Responses returned empty zero-token output; "
                "using Chat Completions for the rest of this run."
            )
        conversation = [{"role": m.role, "content": m.content} for m in messages]
        if system:
            conversation.insert(0, {"role": "system", "content": system})
        reply = self._client.chat.completions.create(
            model=self.model_id,
            messages=conversation,
            max_completion_tokens=max_tokens,
        )
        if not reply.choices:
            raise ModelError("Azure Chat Completions returned no choices")
        choice = reply.choices[0]
        if getattr(choice.message, "refusal", None):
            raise ModelError("Azure Chat Completions refused this request")
        if reply.usage is None:
            raise ModelError("Azure Chat Completions returned no token usage")
        return RawReply(
            text=choice.message.content or "",
            input_tokens=int(reply.usage.prompt_tokens),
            output_tokens=int(reply.usage.completion_tokens),
        )


def make_model(env: Mapping[str, str] | None = None) -> Model | None:
    model = make_contract_model(env)
    if isinstance(model, OpenAIModel) and model.provider == "azure":
        return AzureCompatibleModel(model)
    return model
