"""Stream a short, plain-language explanation of one customer's decision for the approver.

Only the stored decision record is sent to the model. The model rewords it; it never
changes the decision, and the explanation is not used by any later step.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from contract.model import AnthropicModel, Message, Model, OpenAIModel

SYSTEM = """You explain a home-loan pre-underwriting decision to a bank credit officer.
Use only the decision record you are given. Never invent figures, policy text or facts.
Write plain, short English for someone who is not technical:
- First line: the outcome in one sentence (offer, refer or no offer) with the amount if there is one.
- Then 2 to 4 bullet points: the main reasons, each tied to the evidence or policy clause behind it.
- If something needs the officer's attention, end with one line starting "Check:".
Rate band 1 is Prime (best credit), 2 is Standard and 3 is Elevated risk; say the name, not the number.
Amounts are in INR; format them with Indian digit grouping. No headings, no JSON, under 120 words."""


def explanation_prompt(record: dict[str, Any]) -> list[Message]:
    return [
        Message(
            role="user",
            content="Decision record:\n"
            + json.dumps(record, ensure_ascii=False, indent=2),
        )
    ]


def stream_explanation(
    model: Model, record: dict[str, Any], max_tokens: int = 600
) -> Iterator[str]:
    """Yield text pieces as the provider produces them; providers without streaming yield one piece."""
    messages = explanation_prompt(record)
    turns = [{"role": m.role, "content": m.content} for m in messages]
    client: Any = getattr(model, "_client", None)
    if isinstance(model, AnthropicModel) and client is not None:
        with client.messages.stream(
            model=model.model_id, max_tokens=max_tokens, system=SYSTEM, messages=turns
        ) as stream:
            yield from stream.text_stream
        return
    if isinstance(model, OpenAIModel) and client is not None:
        if model.provider == "azure":
            # Chat Completions streams on every Azure deployment, including ones whose Responses API returns empty stubs.
            chunks = client.chat.completions.create(
                model=model.model_id,
                stream=True,
                max_completion_tokens=max_tokens,
                messages=[{"role": "system", "content": SYSTEM}, *turns],
            )
            for chunk in chunks:
                if (
                    chunk.choices
                    and chunk.choices[0].delta
                    and chunk.choices[0].delta.content
                ):
                    yield chunk.choices[0].delta.content
            return
        events = client.responses.create(
            model=model.model_id,
            instructions=SYSTEM,
            input=turns,
            max_output_tokens=max_tokens,
            stream=True,
        )
        for event in events:
            if getattr(event, "type", "") == "response.output_text.delta":
                yield event.delta
        return
    yield model.complete(
        [Message(role="system", content=SYSTEM), *messages],
        max_tokens=max_tokens,
        purpose="explain decision",
    ).text
