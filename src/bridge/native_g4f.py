"""Native G4F execution with an explicit no-G4F-relay provider policy."""
from __future__ import annotations

import importlib
import time
import uuid
from typing import Any
from urllib.parse import urlsplit


class NativeProviderError(RuntimeError):
    """The installed G4F runtime cannot resolve an allowed native provider."""


# The Groq provider in the observed G4F runtime returned a G4F "cake credit"
# budget error, proving that this route was using G4F-operated infrastructure.
# Keep it blocked until G4F exposes a verified direct-upstream implementation.
BLOCKED_RELAY_PROVIDERS = frozenset({"groq"})
G4F_RELAY_HOSTS = frozenset({"g4f.dev", "g4f.space", "g4f-api.com"})


def _provider_rejection_reason(name: str, provider_class: type) -> str | None:
    """Reject known relays and providers that declare mandatory upstream auth."""
    if name.casefold() in BLOCKED_RELAY_PROVIDERS:
        return "known G4F-relayed provider (Groq cake-credit response)"

    # AgentTools is a tool-orchestration provider that internally chooses an
    # arbitrary model/provider. It is not a concrete upstream model endpoint,
    # so exposing its synthetic "agent-tools" model as a provider/model pair
    # would bypass this bridge's explicit provider selection and no-relay policy.
    module_name = str(getattr(provider_class, "__module__", "")).casefold()
    if module_name.endswith(".agenttools"):
        return "G4F agent/tool orchestrator, not a concrete upstream model provider"

    # G4F's needs_auth provider package and needs_auth=True metadata are
    # explicit declarations that the provider cannot run with api_key=None.
    module_name = str(getattr(provider_class, "__module__", "")).casefold()
    if ".needs_auth." in module_name:
        return f"provider is defined in G4F's authentication-required package ({module_name})"
    try:
        if getattr(provider_class, "needs_auth", False) is True:
            return "provider declares needs_auth=True"
    except Exception:
        pass

    for attribute in ("url", "api_base", "api_endpoint", "base_url"):
        try:
            value = getattr(provider_class, attribute, None)
        except Exception:
            continue
        if not isinstance(value, str) or not value.strip():
            continue
        host = (urlsplit(value).hostname or "").casefold().rstrip(".")
        if any(host == domain or host.endswith("." + domain) for domain in G4F_RELAY_HOSTS):
            return f"{attribute} points to G4F-operated host {host}"
    return None


def build_provider(provider_names: list[str]) -> Any:
    """Resolve declared candidates, excluding known G4F-operated relay routes."""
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
            relay_reason = _provider_rejection_reason(name, provider_class)
            if relay_reason:
                failures.append(f"{name}: blocked by no-relay policy / API-less policy: {relay_reason}")
                continue
            resolved.append(provider_class)
        except Exception as exc:
            failures.append(f"{name}: {type(exc).__name__}: {exc}")

    if not resolved:
        detail = "; ".join(failures) or "no provider candidates could be resolved"
        raise NativeProviderError(f"Could not resolve any allowed native provider for this model: {detail}")

    if len(resolved) == 1:
        return resolved[0]

    retry_provider = getattr(provider_module, "RetryProvider", None)
    if retry_provider is None:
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
    """Execute through explicitly selected, policy-allowed G4F provider classes."""
    from g4f.client import AsyncClient

    provider = build_provider(list(model.get("providers") or []))
    client = AsyncClient(provider=provider, api_key=None)

    arguments = dict(payload)
    arguments["model"] = model["id"]
    arguments.pop("stream", None)

    def translate_auth_error(exc: Exception):
        if type(exc).__name__ == "MissingAuthError":
            return NativeProviderError(
                "The selected G4F provider requires an upstream API key; "
                "it is not usable in API-less mode. Choose a provider that does not require credentials."
            )
        return exc

    if payload.get("stream", False):
        try:
            response = client.chat.completions.stream(**arguments)
        except Exception as exc:
            translated = translate_auth_error(exc)
            if translated is not exc:
                raise translated from exc
            raise

        async def guarded_stream():
            try:
                async for chunk in response:
                    yield chunk
            except Exception as exc:
                translated = translate_auth_error(exc)
                if translated is not exc:
                    raise translated from exc
                raise

        return guarded_stream()

    try:
        return await client.chat.completions.create(**arguments)
    except Exception as exc:
        translated = translate_auth_error(exc)
        if translated is not exc:
            raise translated from exc
        raise
