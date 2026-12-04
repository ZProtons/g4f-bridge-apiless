"""OpenCode configuration for native, API-less G4F model/provider pairs."""
import os

from ..bridge.utils import _get_opencode_config_dir, _safe_read_json, _safe_write_json


def chunk_models(models_dict, max_size=15):
    chunks = []
    current = {}
    for key, value in models_dict.items():
        current[key] = value
        if len(current) >= max_size:
            chunks.append(current)
            current = {}
    if current:
        chunks.append(current)
    return chunks


def _build_config(final_models, top_n=None):
    models = {
        model["label"]: {"name": model["label"]}
        for model in final_models
        if model.get("native") and model.get("backend") == "G4F"
    }
    providers = {}
    for index, chunk in enumerate(chunk_models(models)):
        providers[f"g4f-apiless-bridge-{index}"] = {
            "npm": "@ai-sdk/openai-compatible",
            "name": "G4F (API-less)",
            "options": {
                "baseURL": "http://127.0.0.1:1337/v1",
                "apiKey": "local-bridge",
            },
            "models": chunk,
        }
    return {"provider": providers}


# Remove keys emitted by both the original proxy fork and early API-less builds.
BRIDGE_PROVIDER_PREFIXES = (
    "g4f-exact-bridge-", "g4f-apiless-bridge-", "eaon-bridge-",
    "pa-bridge-", "agentrouter-bridge-", "omniroute-bridge-", "re-bridge-",
)


def _is_bridge_provider_key(key):
    return key.startswith(BRIDGE_PROVIDER_PREFIXES)


def write_config(final_models, top_n=None):
    config_dir = _get_opencode_config_dir()
    config_path = os.path.join(config_dir, "opencode.json")
    existing, error = _safe_read_json(config_path)
    if error:
        print(f"OpenCode: Failed to read existing config: {error}")
        return
    if not isinstance(existing, dict):
        existing = {}
    if not isinstance(existing.get("provider"), dict):
        existing["provider"] = {}

    for key in [key for key in existing["provider"] if _is_bridge_provider_key(key)]:
        del existing["provider"][key]
    existing["provider"].update(_build_config(final_models, top_n)["provider"])

    ok, error = _safe_write_json(config_path, existing)
    if ok:
        print(f"OpenCode: {config_path} successfully updated!")
    else:
        print(f"OpenCode: Failed to write config: {error}")
