"""Dynamic model/provider catalogue and live probes for native G4F."""
from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any

from .discovery import discover
from .native_g4f import (
    NativeProviderError,
    build_provider,
    create_chat_completion,
    normalize_completion,
)

logger = logging.getLogger("g4f-bridge.models")

MODEL_MAP: dict[str, dict[str, Any]] = {}
CLAUDE_MODEL_MAP: dict[str, dict[str, Any]] = {}
ACTIVE_MODELS: set[str] = set()


def _resolve_model(requested_label: str):
    return MODEL_MAP.get(requested_label) or CLAUDE_MODEL_MAP.get(requested_label)


def get_catalog_models() -> list[dict[str, Any]]:
    """Return the broad G4F catalogue with explicit execution classification."""
    report = discover(remote=True, runtime=True)
    provider_index = {
        str(item.get("id", "")).casefold(): item for item in report.providers
    }
    resolved_cache: dict[str, tuple[bool, str | None]] = {}
    output: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for entry in report.models:
        model_id = str(entry.get("id") or "").strip()
        if not model_id or model_id.casefold() == "auto":
            continue
        provider_names = entry.get("providers") or (
            [entry.get("provider")] if entry.get("provider") else []
        )
        for provider_name in provider_names:
            provider_name = str(provider_name).strip()
            if not provider_name:
                continue
            key = (model_id.casefold(), provider_name.casefold())
            if key in seen:
                continue
            seen.add(key)
            provider_key = provider_name.casefold()
            if provider_key not in resolved_cache:
                try:
                    build_provider([provider_name])
                    resolved_cache[provider_key] = (True, None)
                except NativeProviderError as exc:
                    resolved_cache[provider_key] = (False, str(exc))
            native, reason = resolved_cache[provider_key]
            provider_meta = provider_index.get(provider_key, {})
            runtime_native = (
                provider_meta.get("resolution", {}).get("resolved") is True
                and "installed-g4f-runtime" in provider_meta.get("sources", [])
            )
            output.append({
                "id": model_id,
                "name": str(entry.get("name") or model_id),
                "provider": provider_name,
                "label": provider_name + ":" + model_id,
                "source": entry.get("source", "unknown"),
                "native_python": bool(native and runtime_native),
                "execution_status": (
                    "native-candidate" if native and runtime_native
                    else "catalog-only"
                ),
                "execution_note": (
                    None if native and runtime_native
                    else reason or "Not resolved as an installed native Python provider."
                ),
                "metadata": entry.get("metadata") or {},
            })
    output.sort(key=lambda row: (
        row["execution_status"] != "native-candidate",
        row["provider"].casefold(),
        row["id"].casefold(),
    ))
    return output


def select_diverse_models(models: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Round-robin provider groups so one alphabetic provider cannot dominate."""
    if limit < 0:
        limit = 15
    groups: dict[str, list[dict[str, Any]]] = {}
    for model in models:
        groups.setdefault(str(model.get("provider", "")).casefold(), []).append(model)
    selected: list[dict[str, Any]] = []
    while len(selected) < limit:
        added = False
        for key in list(groups):
            if groups[key] and len(selected) < limit:
                selected.append(groups[key].pop(0))
                added = True
            if not groups[key]:
                del groups[key]
        if not added:
            break
    return selected


def get_all_models() -> list[dict[str, Any]]:
    """Build native candidates from runtime models plus public model metadata.

    Remote catalogue entries are admitted only when their provider resolves to
    an installed native Python provider. Remote metadata never supplies an
    inference endpoint or overrides provider authentication/relay checks.
    """
    report = discover(remote=True, runtime=True)
    provider_index = {
        str(item.get("id", "")).casefold(): item for item in report.providers
    }
    models: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    provider_eligibility: dict[str, bool] = {}
    non_chat_markers = (
        "image", "flux", "video", "audio", "tts", "whisper",
        "embed", "transcription", "speech", "sd-",
    )
    # Search and media providers are catalogue entries, not chat-completion
    # backends. Keep them visible in --catalog but out of coding-client configs.
    non_chat_provider_markers = (
        "image", "audio", "search", "youtube", "video",
    )

    for entry in report.models:
        model_id = str(entry.get("id") or "").strip()
        if not model_id or model_id.casefold() == "auto":
            continue

        metadata = entry.get("metadata") or {}
        model_type = str(metadata.get("model_type") or metadata.get("type") or "").casefold()
        is_runtime_model = entry.get("source") == "installed-g4f-runtime"
        if is_runtime_model and model_type not in {"model", "visionmodel"}:
            continue
        if not is_runtime_model:
            if model_type and model_type not in {
                "chat", "text", "text-generation", "chat.completions", "vision",
            }:
                continue
            if not model_type and any(marker in model_id.casefold() for marker in non_chat_markers):
                continue

        provider_names = entry.get("providers") or (
            [entry.get("provider")] if entry.get("provider") else []
        )
        for provider_name in provider_names:
            provider_name = str(provider_name).strip()
            if any(marker in provider_name.casefold() for marker in non_chat_provider_markers):
                continue
            key = (model_id.casefold(), provider_name.casefold())
            if not provider_name or key in seen:
                continue

            provider_meta = provider_index.get(provider_name.casefold(), {})
            runtime_provider = (
                provider_meta.get("resolution", {}).get("resolved") is True
                and "installed-g4f-runtime" in provider_meta.get("sources", [])
            )
            if not runtime_provider:
                continue

            if provider_name.casefold() not in provider_eligibility:
                try:
                    build_provider([provider_name])
                    provider_eligibility[provider_name.casefold()] = True
                except NativeProviderError as exc:
                    provider_eligibility[provider_name.casefold()] = False
                    logger.debug("Skipping provider %s: %s", provider_name, exc)
            if not provider_eligibility[provider_name.casefold()]:
                continue
            seen.add(key)

            label = f"{provider_name}:{model_id}"
            models.append({
                "id": model_id,
                "label": label,
                "model": model_id,
                "requests": 0,
                "backend": "G4F",
                "providers": [provider_name],
                "native": True,
                "vision": model_type == "visionmodel" or bool(metadata.get("vision")),
                "provider": provider_name,
                "source": entry.get("source", "unknown"),
            })

    models.sort(key=lambda item: (item["provider"].casefold(), item["id"].casefold()))
    logger.info(
        "Discovered %d native G4F model/provider pairs from %d total catalogue models",
        len(models),
        len(report.models),
    )
    for issue in report.errors:
        logger.debug("G4F discovery issue at %s: %s", issue.get("source"), issue.get("error"))
    return models


def _completion_has_output(value: Any, model_id: str) -> bool:
    response = normalize_completion(value, model_id)
    choices = response.get("choices") or []
    if not choices:
        return False
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return True
    if isinstance(content, list) and content:
        return True
    return bool(message.get("tool_calls"))


def test_model_live(model_obj: dict[str, Any]) -> bool:
    """Send a small real completion through one exact provider/model pair."""
    label = model_obj["label"]
    model_id = model_obj["id"]
    logger.info("Probing native G4F pair %s", label)

    async def probe() -> bool:
        result = await asyncio.wait_for(
            create_chat_completion(
                {
                    "model": model_id,
                    "messages": [{
                        "role": "user",
                        "content": "Reply with exactly: G4F_OK",
                    }],
                    "stream": False,
                    "max_tokens": 16,
                },
                model_obj,
            ),
            timeout=45,
        )
        return _completion_has_output(result, model_id)

    try:
        passed = asyncio.run(probe())
    except NativeProviderError as exc:
        logger.warning("  SKIP %s: not usable in API-less mode: %s", label, exc)
        return False
    except RuntimeError as exc:
        # The CLI is synchronous. If called from an existing event loop,
        # avoid silently creating a nested loop with undefined behavior.
        logger.warning("Could not run synchronous probe for %s: %s", label, exc)
        return False
    except Exception as exc:
        logger.warning("Probe failed for %s: %s: %s", label, type(exc).__name__, exc)
        return False

    if passed:
        logger.info("  PASS %s returned a non-empty completion", label)
    else:
        logger.warning("  Probe returned no usable completion for %s", label)
    return passed


def interactive_model_selection(search_terms, all_models):
    seen = set()
    matches = []
    for term in search_terms:
        for model in all_models:
            label = model.get("label", "")
            if term.casefold() in label.casefold() and label.casefold() not in seen:
                seen.add(label.casefold())
                matches.append(model)

    if not matches:
        logger.warning("No models found matching '%s'.", "', '".join(search_terms))
        return []

    print(f"\nFound {len(matches)} model/provider pairs matching '{', '.join(search_terms)}':")
    for index, model in enumerate(matches, 1):
        print(f"  {index}. {model['label']}")
    print("  A. All of them")
    print("  Q. Quit")

    while True:
        choice = input("\nSelect pairs (comma-separated numbers, A, or Q): ").strip().lower()
        if choice == "q":
            sys.exit(0)
        if choice == "a":
            return matches
        try:
            indices = [int(part.strip()) for part in choice.split(",") if part.strip()]
            if indices and all(1 <= index <= len(matches) for index in indices):
                return [matches[index - 1] for index in indices]
        except ValueError:
            pass
        print("Invalid choice, please try again.")
