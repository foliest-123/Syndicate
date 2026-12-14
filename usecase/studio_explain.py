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


RATE_TIERS = {1: "Prime", 2: "Standard", 3: "Elevated risk"}


def decision_reason(record: dict[str, Any]) -> str:
    """The rule-based reason the results table shows (mirrors decisionReason in the frontend)."""
    clauses = set(record.get("deciding_clauses") or [])
    decision = record.get("decision")
    if decision == "offer":
        return "Passes salary history, affordability and credit score checks"
    if decision == "refer":
        reasons = [
            text
            for clause, text in (
                ("§3.3", "Self-employed income swings more than 30% month to month"),
                ("§3.4", "Large credit with no stated source"),
                ("§3.5", "Credit described as a gift"),
            )
            if clause in clauses
        ]
        return "; ".join(reasons) if reasons else "Needs an officer's review"
    if "§4.1" in clauses:
        return "Recent default, or credit score band D or E"
    if clauses & {"§3.2", "§4.2"}:
        return "Salary not received in each of the last 12 months"
    if clauses & {"§3.1", "§4.3"}:
        return "Existing loan payments leave no room for a new EMI"
    if not record.get("has_intent"):
        return "No home-loan intent signals"
    if "§1.2" in clauses:
        return "Already holds a mortgage with the bank"
    return "Not eligible under the credit policy"


def _inr(amount: float) -> str:
    """Indian digit grouping: 12,34,56,789."""
    whole = str(int(round(amount)))
    if len(whole) <= 3:
        return whole
    head, tail = whole[:-3], whole[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join([*groups, tail])


def fallback_explanation(record: dict[str, Any]) -> str:
    """Summary built from the stored decision alone, used when no model is available."""
    decision = record.get("decision")
    amount = record.get("max_amount")
    if decision == "offer":
        first = "Offer" + (
            f" up to INR {_inr(amount)}" if isinstance(amount, int | float) else ""
        )
    elif decision == "refer":
        first = "Referred to a credit officer"
    else:
        first = "No offer"
    lines = [f"{first}.", f"- {decision_reason(record)}"]
    tier = RATE_TIERS.get(record.get("rate_band"))  # type: ignore[arg-type]
    if tier:
        lines.append(f"- Pricing tier: {tier}")
    clauses = record.get("deciding_clauses") or []
    if clauses:
        lines.append(f"- Policy clauses: {', '.join(map(str, clauses))}")
    if decision == "refer":
        lines.append("Check: review the referral evidence before deciding.")
    return "\n".join(lines)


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
