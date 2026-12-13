"""Azure runner transport compatibility checks; no external calls."""

from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from contract.model import ModelOutputError, OpenAIModel
from usecase.model import AzureCompatibleModel


class Answer(BaseModel):
    ok: bool


class RecordingClient:
    def __init__(self, text: str = "", tokens: int = 0) -> None:
        self.responses_calls: list[dict[str, Any]] = []
        self.chat_calls: list[dict[str, Any]] = []
        self.text = text
        self.tokens = tokens
        self.responses = SimpleNamespace(create=self.response)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.completion))

    def response(self, **kwargs: Any) -> SimpleNamespace:
        self.responses_calls.append(kwargs)
        return SimpleNamespace(
            output_text=self.text,
            usage=SimpleNamespace(input_tokens=self.tokens, output_tokens=self.tokens),
        )

    def completion(self, **kwargs: Any) -> SimpleNamespace:
        self.chat_calls.append(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content='{"ok":true}', refusal=None)
                )
            ],
            usage=SimpleNamespace(prompt_tokens=12, completion_tokens=8),
        )


def test_empty_zero_token_azure_responses_switches_once_and_accounts_chat_usage() -> (
    None
):
    client = RecordingClient()
    model = AzureCompatibleModel(
        OpenAIModel("example", client=client, provider="azure")
    )
    for _ in range(2):
        assert model.complete(
            [{"role": "user", "content": "JSON"}], schema=Answer
        ).parsed.ok
    assert len(client.responses_calls) == 1
    assert len(client.chat_calls) == 2
    assert len(model.calls) == 2
    assert all(
        call.input_tokens == 12 and call.output_tokens == 8 for call in model.calls
    )
    assert client.chat_calls[0]["max_completion_tokens"] == 4000


def test_nonempty_responses_keep_the_existing_transport() -> None:
    client = RecordingClient('{"ok":true}', tokens=8)
    model = AzureCompatibleModel(
        OpenAIModel("example", client=client, provider="azure")
    )
    assert model.complete(
        [{"role": "user", "content": "JSON"}], schema=Answer
    ).parsed.ok
    assert len(client.responses_calls) == 1
    assert not client.chat_calls


def test_token_consuming_empty_responses_keep_normal_repair_and_do_not_switch() -> None:
    client = RecordingClient(tokens=100)
    model = AzureCompatibleModel(
        OpenAIModel("example", client=client, provider="azure")
    )
    with pytest.raises(ModelOutputError):
        model.complete([{"role": "user", "content": "JSON"}], schema=Answer)
    assert len(client.responses_calls) == 2
    assert not client.chat_calls
    assert sum(call.output_tokens for call in model.calls) == 200
