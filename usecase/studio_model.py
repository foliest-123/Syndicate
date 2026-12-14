"""Local model configuration for Studio; credentials never appear in responses."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from contract.model import DEFAULT_MODEL_IDS

PROVIDER_FIELDS: dict[str, list[tuple[str, str, bool, bool]]] = {
    "openai": [("OPENAI_API_KEY", "API key", True, True)],
    "anthropic": [("ANTHROPIC_API_KEY", "API key", True, True)],
    "azure": [
        ("AZURE_OPENAI_ENDPOINT", "Azure endpoint", False, True),
        ("AZURE_OPENAI_API_KEY", "API key", True, True),
    ],
    "foundry": [
        ("ANTHROPIC_FOUNDRY_RESOURCE", "Foundry resource name", False, True),
        ("ANTHROPIC_FOUNDRY_API_KEY", "API key", True, True),
    ],
    "bedrock": [
        ("AWS_REGION", "AWS region", False, False),
        ("AWS_PROFILE", "AWS profile", False, False),
    ],
}
PROVIDER_LABELS = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "azure": "Azure OpenAI",
    "foundry": "Anthropic on Foundry",
    "bedrock": "AWS Bedrock",
}
SECRET_FIELDS = {
    name
    for fields in PROVIDER_FIELDS.values()
    for name, _, secret, _ in fields
    if secret
}
SECRET_FIELDS.update(
    {"AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_ACCESS_KEY_ID"}
)
ENV_FIELDS = (
    {name for fields in PROVIDER_FIELDS.values() for name, *_ in fields}
    | SECRET_FIELDS
    | {
        "MODEL_PROVIDER",
        "MODEL_ID",
        "MODEL_BUDGET_USD",
        "MODEL_PRICE_PER_MTOK",
        "MODEL_TIMEOUT_S",
        "AWS_SHARED_CREDENTIALS_FILE",
    }
)


def load_local_environment(path: Path) -> None:
    """Load supported plain KEY=value settings; process environment wins."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        key, value = key.strip(), value.strip()
        if key not in ENV_FIELDS or key in os.environ:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ[key] = value


def model_configuration() -> dict[str, Any]:
    selected = os.environ.get("MODEL_PROVIDER", "").strip().lower()
    provider = selected if selected in PROVIDER_FIELDS else ""
    providers = []
    for name, definitions in PROVIDER_FIELDS.items():
        fields = []
        for key, label, secret, required in definitions:
            value = os.environ.get(key, "").strip()
            item: dict[str, Any] = {
                "key": key,
                "label": label,
                "secret": secret,
                "required": required,
                "configured": bool(value),
            }
            if not secret:
                item["value"] = value
            fields.append(item)
        providers.append(
            {
                "id": name,
                "label": PROVIDER_LABELS[name],
                "default_model": DEFAULT_MODEL_IDS[name],
                "fields": fields,
            }
        )
    missing = [
        label
        for key, label, _, required in PROVIDER_FIELDS.get(provider, [])
        if required and not os.environ.get(key, "").strip()
    ]
    return {
        "configured": bool(provider) and not missing,
        "provider": provider,
        "model_id": (
            os.environ.get("MODEL_ID", "").strip() or DEFAULT_MODEL_IDS[provider]
        )
        if provider
        else "",
        "providers": providers,
        "missing_fields": missing,
        "storage": "server_session",
        "verification": "Configuration presence only; credentials are not verified until a model call.",
        "credential_note": "Uses the configured AWS profile or default AWS credential chain; no API key is required."
        if provider == "bedrock"
        else "API keys stay on the backend.",
    }


def save_model_configuration(payload: dict[str, Any]) -> dict[str, Any]:
    if set(payload) - {"provider", "model_id", "fields"}:
        raise ValueError("Unsupported model configuration fields")
    provider, model_id, values = (
        payload.get("provider"),
        payload.get("model_id"),
        payload.get("fields", {}),
    )
    if not isinstance(provider, str) or provider not in PROVIDER_FIELDS:
        raise ValueError("Choose a supported model provider")
    if (
        not isinstance(model_id, str)
        or not model_id.strip()
        or len(model_id) > 256
        or any(c in model_id for c in "\r\n\x00")
    ):
        raise ValueError("Enter a valid model or deployment name")
    definitions = PROVIDER_FIELDS[provider]
    allowed = {key for key, *_ in definitions}
    if not isinstance(values, dict) or set(values) - allowed:
        raise ValueError("Unsupported provider credentials")
    updates = {"MODEL_PROVIDER": provider, "MODEL_ID": model_id.strip()}
    for key, value in values.items():
        if (
            not isinstance(value, str)
            or len(value) > 8192
            or any(c in value for c in "\r\n\x00")
        ):
            raise ValueError("Model settings must be single-line text values")
        if value.strip():
            updates[key] = value.strip()
    candidate = {**os.environ, **updates}
    for key, label, _, required in definitions:
        if required and not candidate.get(key, "").strip():
            raise ValueError(f"{label} is required for {PROVIDER_LABELS[provider]}")
    if provider == "azure":
        endpoint = urlsplit(candidate["AZURE_OPENAI_ENDPOINT"])
        if (
            endpoint.scheme != "https"
            or not endpoint.hostname
            or endpoint.username
            or endpoint.password
            or endpoint.query
            or endpoint.fragment
        ):
            raise ValueError(
                "Use an HTTPS Azure endpoint without credentials, query parameters or fragments"
            )
    if provider == "foundry":
        resource = candidate["ANTHROPIC_FOUNDRY_RESOURCE"]
        if not all(c.isalnum() or c == "-" for c in resource):
            raise ValueError("Enter the Foundry resource name, not a URL")
    # The existing OpenAI/Anthropic adapters read credentials from os.environ.
    # Updates are process-local, under the API lock, and never written to disk.
    os.environ.update(updates)
    return model_configuration()


def redact_secrets(value: Any) -> Any:
    if isinstance(value, str):
        for key in SECRET_FIELDS:
            secret = os.environ.get(key, "")
            if secret:
                value = value.replace(secret, "[REDACTED]")
        return value
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, dict):
        return {key: redact_secrets(item) for key, item in value.items()}
    return value
