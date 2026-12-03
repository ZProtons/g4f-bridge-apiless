"""Native G4F execution without the g4f.space HTTP gateway.

Only provider classes declared by the installed G4F model registry are used.
No ClientFactory, hosted base URL, gateway API key, or implicit default provider
is configured here.
"""
from __future__ import annotations

import importlib
import time
import uuid
from typing import Any


class NativeProviderError(RuntimeError):
    """The installed G4F runtime cannot resolve a model's declared providers."""


def build_provider(provider_names: list[str]) -> Any:
    """Resolve the model's ordered provider candidates into a native G4F provider."""
    if not provider_names:
        raise NativeProviderError("This model has no provider mapping in the installed G4F runtime.")

    provider_module = importlib.import_module("g4f.Provider")
    loader = getattr(provider_module, "ProviderLoader", None)
    if loader is None or not callable(getattr(loader, "from_name", None)):
        raise NativeProviderError("Installed G4F does not expose ProviderLoader.from_name().")

    resolved = []
    failures = []
    for name in provider_names:
        try:
            provider_class = loader.from_name(name)
            if not isinstance(provider_class, type):
                raise TypeError(f"ProviderLoader returned {type(provider_class).__name__}, not a class")
            resolved.append(provider_class)
        except Exception as exc:
            failures.append(f"{name}: {type(exc).__name__}: {exc}")

    if not resolved:
        detail = "; ".join(failures) or "no provider candidates could be resolved"
        raise NativeProviderError(f"Could not resolve any native provider for this model: {detail}")

    if len(resolved) == 1:
        return resolved[0]

    retry_provider = getattr(provider_module, "RetryProvider", None)
    if retry_provider is None:
        # Do not silently choose a different provider API or a hosted fallback.
        raise NativeProviderError(
            "This model declares multiple provider candidates, but this G4F version "
            "does not expose RetryProvider."
        )
    return retry_provider(resolved, shuffle=False)


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        result = model_dump(exclude_none=True)
        if isinstance(result, dict):
            return result
    legacy_dict = getattr(value, "dict", None)
    if callable(legacy_dict):
        result = legacy_dict(exclude_none=True)
        if isinstance(result, dict):
            return result
    if isinstance(value, str):
        return {"content": value}
    return {"content": str(value)}


def normalize_completion(value: Any, requested_model: str) -> dict[str, Any]:
    """Normalize a G4F completion object/string to an OpenAI chat response."""
    result = _as_dict(value)
    if isinstance(result.get("choices"), list) and result["choices"]:
        result.setdefault("id", f"chatcmpl-{uuid.uuid4().hex}")
        result.setdefault("object", "chat.completion")
        result.setdefault("created", int(time.time()))
        result["model"] = requested_model
        return result

    content = result.get("content", "")
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": requested_model,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": content},
            "finish_reason": "stop",
        }],
    }


def normalize_chunk(value: Any, requested_model: str, completion_id: str, created: int) -> dict[str, Any]:
    """Normalize one G4F stream item to an OpenAI chat-completion chunk."""
    result = _as_dict(value)
    if isinstance(result.get("choices"), list) and result["choices"]:
        result.setdefault("id", completion_id)
        result.setdefault("object", "chat.completion.chunk")
        result.setdefault("created", created)
        result["model"] = requested_model
        return result

    content = result.get("content", "")
    return {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": requested_model,
        "choices": [{
            "index": 0,
            "delta": {"content": content} if content else {},
            "finish_reason": None,
        }],
    }


async def create_chat_completion(payload: dict[str, Any], model: dict[str, Any]):
    """Execute a chat completion through explicitly selected native G4F providers.

    Returns a G4F response object for non-streaming requests, or an async
    iterator for streaming requests. The caller owns OpenAI SSE serialization.
    """
    from g4f.client import AsyncClient

    provider = build_provider(list(model.get("providers") or []))
    client = AsyncClient(provider=provider, api_key=None)

    arguments = dict(payload)
    arguments["model"] = model["id"]
    arguments.pop("stream", None)

    if payload.get("stream", False):
        return client.chat.completions.stream(**arguments)
    return await client.chat.completions.create(**arguments)
