"""Discover G4F providers and models from registries and the installed runtime.

Discovery is separate from availability probing. Metadata such as working and
needs_auth is reported as a provider declaration, never as proof that a live
request will succeed.
"""
from __future__ import annotations

import importlib
from html.parser import HTMLParser
import json
import logging
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any

logger = logging.getLogger("g4f-bridge.discovery")

DOCS_PAGE = "https://g4f.dev/docs/providers-and-models.html"

# These endpoints are consumed for metadata only. The bridge never sends
# inference traffic to g4f.space or uses its hosted relay/API-key service.
JS_PROVIDER_CATALOG = "https://g4f.dev/dist/js/providers.json"
CORE_CATALOG_BASE = "https://g4f.space/backend-api/v2"


def _js_provider_records(payload: Any) -> list[dict[str, Any]]:
    """Normalize the public JS provider manifest without treating it as executable."""
    if not isinstance(payload, dict):
        return []
    providers = payload.get("providers")
    if not isinstance(providers, dict):
        return []
    key_store = payload.get("providerLocalStorage")
    key_store = key_store if isinstance(key_store, dict) else {}
    output = []
    for provider_id, config in providers.items():
        if not isinstance(config, dict):
            config = {}
        output.append({
            "id": str(provider_id),
            "name": str(config.get("label") or provider_id),
            "source": "g4f-js-provider-catalog",
            "sources": ["g4f-js-provider-catalog"],
            "base_url": config.get("baseUrl"),
            "backup_url": config.get("backupUrl"),
            "models": [],
            "auth": {
                "provider_key_slot": key_store.get(provider_id),
                "requirement": "provider-specific-key-or-session-may-be-required"
                    if provider_id in key_store else "unknown",
            },
            "resolution": {"resolved": None, "instantiable": None},
            "metadata": {
                "provider_class": config.get("provider"),
                "worker_url": config.get("workerUrl"),
                "tags": config.get("tags"),
                "catalog_only": True,
                "execution_note": "Manifest metadata only; not a native Python provider.",
            },
        })
    return output


def _core_catalog_models(payload: Any, source: str = "g4f-core-catalog") -> list[dict[str, Any]]:
    """Normalize G4F's provider -> model-list catalogue response."""
    output: list[dict[str, Any]] = []
    if not isinstance(payload, dict):
        return _model_records(payload, source)
    for provider_name, models in payload.items():
        if not isinstance(models, (list, tuple)):
            continue
        for model in models:
            if isinstance(model, dict):
                model_id = _first(model, "id", "name", "model", "slug")
                if not model_id:
                    continue
                metadata = dict(model)
                display_name = _first(model, "label", "title", "name") or model_id
            elif isinstance(model, (str, int, float)):
                model_id = str(model).strip()
                if not model_id:
                    continue
                metadata = {}
                display_name = model_id
            else:
                continue
            output.append({
                "id": str(model_id),
                "name": str(display_name),
                "provider": str(provider_name),
                "providers": [str(provider_name)],
                "provider_mapping_status": "catalogued",
                "source": source,
                "metadata": {**metadata, "catalog_only": True},
            })
    return output


def _ingest_public_catalog(report: DiscoveryReport, timeout: float) -> None:
    """Import G4F's public provider/model metadata; never use it for inference."""
    manifest = _fetch_source(report, JS_PROVIDER_CATALOG, timeout)
    if manifest is not None:
        report.providers.extend(_js_provider_records(manifest))
        report.sources.append({
            "url": JS_PROVIDER_CATALOG,
            "status": "ok",
            "kind": "javascript-provider-manifest",
            "provider_count": len(_js_provider_records(manifest)),
            "note": "Metadata only; JavaScript providers are not executed by this Python bridge.",
        })

    # The docs page itself obtains its Core Providers and Models tables from
    # these read-only metadata endpoints. This is discovery traffic, not a
    # completion route; inference remains bound to the installed Python runtime.
    for resource in ("providers", "models"):
        url = f"{CORE_CATALOG_BASE}/{resource}"
        payload = _fetch_source(report, url, timeout)
        if payload is None:
            continue
        if resource == "providers":
            rows = _records(payload)
            report.providers.extend(
                row for row in (_provider_record(item, "g4f-core-catalog") for item in rows)
                if row is not None
            )
        else:
            report.models.extend(_core_catalog_models(payload))




class _DocsIndexParser(HTMLParser):
    """Extract documentation metadata without treating JS/API entries as runtime providers."""

    def __init__(self):
        super().__init__()
        self.title = ""
        self.headings: list[str] = []
        self._in_title = False
        self._heading = False
        self._heading_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in {"h1", "h2", "h3"}:
            self._heading = True
            self._heading_parts = []

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in {"h1", "h2", "h3"} and self._heading:
            heading = " ".join("".join(self._heading_parts).split())
            if heading:
                self.headings.append(heading)
            self._heading = False
            self._heading_parts = []

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._heading:
            self._heading_parts.append(data)


@dataclass
class DiscoveryReport:
    providers: list[dict[str, Any]] = field(default_factory=list)
    models: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _get_json(url: str, timeout: float) -> Any:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "g4f-bridge-apiless/0.2 (provider discovery)"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status < 200 or response.status >= 300:
            raise urllib.error.HTTPError(url, response.status, response.reason, response.headers, None)
        return json.loads(response.read().decode("utf-8"))


def _records(payload: Any) -> list[dict[str, Any]]:
    """Extract object records from common API envelope shapes."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("data", "providers", "models", "servers", "items", "results"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = _records(value)
            if nested:
                return nested
    if payload and all(isinstance(value, dict) for value in payload.values()):
        return [
            dict(value, **({"name": key} if not any(
                field_name in value for field_name in ("name", "id", "key", "provider")
            ) else {}))
            for key, value in payload.items()
        ]
    return []


def _first(record: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return value
    return None


def _provider_record(record: dict[str, Any], source: str) -> dict[str, Any] | None:
    name = _first(record, "name", "id", "key", "provider", "slug", "server")
    if isinstance(name, dict):
        name = _first(name, "name", "id", "key")
    if not isinstance(name, str) or not name.strip():
        return None
    models = _first(record, "models", "defaultModels", "default_models")
    if isinstance(models, dict):
        models = list(models.keys())
    if not isinstance(models, list):
        models = []
    return {
        "id": name.strip(),
        "name": str(_first(record, "label", "title", "displayName", "display_name") or name).strip(),
        "source": source,
        "sources": [source],
        "base_url": _first(record, "baseUrl", "base_url", "url", "endpoint"),
        "backup_url": _first(record, "backupUrl", "backup_url"),
        "models": [
            str(model.get("id") or model.get("name") or model) if isinstance(model, dict) else str(model)
            for model in models if model not in (None, "")
        ],
        "auth": _first(record, "auth", "authType", "auth_type", "requiresAuth", "requires_auth"),
        "resolution": {"resolved": None, "instantiable": None},
        "metadata": record,
    }


def _model_records(payload: Any, source: str) -> list[dict[str, Any]]:
    output = []
    for record in _records(payload):
        model_id = _first(record, "id", "name", "model", "slug")
        if not model_id:
            continue
        output.append({
            "id": str(model_id),
            "name": str(_first(record, "label", "name", "displayName") or model_id),
            "provider": _first(record, "provider", "providerId", "provider_id", "owned_by"),
            "providers": [],
            "source": source,
            "metadata": record,
        })
    return output


def _fetch_source(report: DiscoveryReport, url: str, timeout: float) -> Any | None:
    try:
        payload = _get_json(url, timeout)
        report.sources.append({"url": url, "status": "ok"})
        return payload
    except Exception as exc:
        report.sources.append({"url": url, "status": "error", "error": str(exc)})
        report.errors.append({"source": url, "error": str(exc)})
        logger.debug("Discovery source failed (%s): %s", url, exc)
        return None


def discover_remote(report: DiscoveryReport, timeout: float = 12.0) -> None:
    """Read G4F's broad metadata catalogues without enabling hosted inference.

    Remote entries are catalogued for visibility only. Executable API-less
    pairs are still resolved independently from the installed Python runtime.
    """
    _ingest_public_catalog(report, timeout)
    request = urllib.request.Request(
        DOCS_PAGE,
        headers={"User-Agent": "g4f-bridge-apiless/0.2 (documentation reference)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            html = response.read().decode("utf-8", errors="replace")
        parser = _DocsIndexParser()
        parser.feed(html)
        report.sources.append({
            "url": DOCS_PAGE,
            "status": "ok",
            "kind": "documentation-reference",
            "title": " ".join(parser.title.split()),
            "headings": parser.headings,
            "note": "Documentation only; executable providers are enumerated from the installed g4f Python package.",
        })
    except Exception as exc:
        report.sources.append({
            "url": DOCS_PAGE,
            "status": "error",
            "kind": "documentation-reference",
            "error": str(exc),
        })
        report.errors.append({"source": DOCS_PAGE, "error": str(exc)})


def _provider_names(provider_spec: Any) -> list[str]:
    """Flatten G4F provider declarations into names without stringifying wrappers."""
    if provider_spec is None:
        return []
    if isinstance(provider_spec, str):
        return [provider_spec]
    nested = getattr(provider_spec, "providers", None)
    if nested is not None:
        return _provider_names(nested)
    if isinstance(provider_spec, (list, tuple, set)):
        names: list[str] = []
        for item in provider_spec:
            names.extend(_provider_names(item))
        return names
    name = getattr(provider_spec, "__name__", None)
    if isinstance(name, str):
        return [name]
    if not isinstance(provider_spec, type):
        name = getattr(type(provider_spec), "__name__", None)
        if isinstance(name, str) and name not in ("str", "list", "tuple"):
            return [name]
    return []


def _ordered_unique(values: list[str]) -> list[str]:
    """Deduplicate names without changing G4F's declared provider priority."""
    return list(dict.fromkeys(value for value in values if value))


def _inspect_runtime_models(report: DiscoveryReport) -> int:
    """Read G4F's registry and its generated model-to-provider mapping."""

    try:
        models_module = importlib.import_module("g4f.models")
    except ImportError as exc:
        report.errors.append({"source": "python://g4f.models", "error": str(exc)})
        report.sources.append({"url": "python://g4f.models", "status": "unavailable", "error": str(exc)})
        return 0

    registry = getattr(models_module, "ModelRegistry", None)
    all_models = getattr(registry, "all_models", None)
    if callable(all_models):
        model_map = all_models()
    else:
        model_map = getattr(getattr(models_module, "ModelUtils", None), "convert", {})
    if not isinstance(model_map, dict):
        model_map = {}

    # G4F builds this mapping from Model.best_provider and IterListProvider.providers.
    # Its values are (model, provider_candidates); entries are omitted when no
    # provider is declared. Prefer this normalized mapping when available.
    generated_models = getattr(models_module, "__models__", {})
    if not isinstance(generated_models, dict):
        generated_models = {}

    start_count = len(report.models)
    for model_id, model in model_map.items():
        if not model_id:
            continue
        provider_spec = getattr(model, "best_provider", None)
        generated_entry = generated_models.get(model_id)
        if isinstance(generated_entry, (tuple, list)) and len(generated_entry) >= 2:
            provider_declaration = generated_entry[1]
            providers = _provider_names(provider_declaration)
            mapping_source = "g4f.models.__models__"
        else:
            provider_declaration = provider_spec
            providers = _provider_names(provider_declaration)
            mapping_source = "Model.best_provider" if provider_declaration is not None else None
        providers = _ordered_unique(providers)
        declaration_type = (
            type(provider_declaration).__name__
            if provider_declaration is not None
            else None
        )
        model_name = str(getattr(model, "name", None) or model_id)
        report.models.append({
            "id": str(model_id),
            "name": model_name,
            "provider": getattr(model, "base_provider", None),
            "providers": providers,
            "provider_mapping_status": "declared" if providers else "none_declared",
            "source": "installed-g4f-runtime",
            "metadata": {
                "model_type": type(model).__name__,
                "long_name": getattr(model, "long_name", None),
                "provider_mapping_source": mapping_source,
                "provider_declaration_type": declaration_type,
            },
        })
    discovered_count = len(report.models) - start_count
    report.sources.append({
        "url": "python://g4f.models.ModelRegistry",
        "status": "ok",
        "model_count": discovered_count,
    })
    return discovered_count


def inspect_python_runtime(report: DiscoveryReport) -> None:
    """Inspect G4F's loader and model registry; do not infer live availability."""
    try:
        provider_module = importlib.import_module("g4f.Provider")
    except ImportError as exc:
        report.sources.append({"url": "python://g4f.Provider", "status": "unavailable", "error": str(exc)})
        report.errors.append({"source": "python://g4f.Provider", "error": str(exc)})
        _inspect_runtime_models(report)
        return

    loader = getattr(provider_module, "ProviderLoader", None)
    names = list(getattr(loader, "names", ()) or ()) if loader else []
    extra = list(getattr(loader, "extra", ()) or ()) if loader else []
    inventory: dict[str, list[str]] = {}

    for source_name, entries in (("names", names), ("extra", extra)):
        for entry in entries:
            name = str(entry).strip()
            if name:
                inventory.setdefault(name, [])
                if source_name not in inventory[name]:
                    inventory[name].append(source_name)

    if not inventory:
        provider_utils = getattr(provider_module, "ProviderUtils", None)
        convert = getattr(provider_utils, "convert", None)
        keys = getattr(convert, "keys", None)
        if callable(keys):
            try:
                for entry in keys():
                    name = str(entry).strip()
                    if name:
                        inventory.setdefault(name, []).append("provider_utils.convert")
            except Exception as exc:
                report.errors.append({
                    "source": "g4f.Provider.ProviderUtils",
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                })

    resolved_count = 0
    resolved_by_inventory = {"names": 0, "extra": 0, "provider_utils.convert": 0}
    for name, inventory_sources in inventory.items():
        try:
            provider_cls = loader.from_name(name) if loader and hasattr(loader, "from_name") else None
            if provider_cls is None:
                raise LookupError("ProviderLoader did not return a provider class")
            resolved_count += 1
            for source_name in inventory_sources:
                resolved_by_inventory[source_name] = resolved_by_inventory.get(source_name, 0) + 1
            provider_name = getattr(provider_cls, "__name__", name)
            module_name = getattr(provider_cls, "__module__", None)
            needs_auth = getattr(provider_cls, "needs_auth", None)
            declared_working = getattr(provider_cls, "working", None)
            supports_stream = getattr(provider_cls, "supports_stream", None)
            report.providers.append({
                "id": name,
                "name": provider_name,
                "source": "installed-g4f-runtime",
                "sources": ["installed-g4f-runtime"],
                "base_url": getattr(provider_cls, "url", None),
                "backup_url": None,
                "models": [],
                "auth": {
                    "needs_auth": needs_auth,
                    "working": declared_working,
                    "supports_stream": supports_stream,
                },
                "resolution": {
                    "resolved": True,
                    "instantiable": None,
                    "declared_working": declared_working,
                    "auth_requirement": "class_declares_auth_required" if needs_auth is True else (
                        "class_declares_no_auth" if needs_auth is False else "unknown"
                    ),
                },
                "metadata": {
                    "module": module_name,
                    "class": provider_name,
                    "dynamic_class": module_name == "abc",
                    "inventory_sources": inventory_sources,
                },
            })
        except Exception as exc:
            message = str(exc)
            failure_kind = (
                "not_registered_with_loader"
                if isinstance(exc, ImportError) and message.startswith(f"Provider not found: {name}")
                else "import_error" if isinstance(exc, ImportError)
                else type(exc).__name__.lower()
            )
            report.providers.append({
                "id": name,
                "name": name,
                "source": "installed-g4f-runtime",
                "sources": ["installed-g4f-runtime"],
                "base_url": None,
                "backup_url": None,
                "models": [],
                "auth": {"needs_auth": None, "working": None, "supports_stream": None},
                "resolution": {
                    "resolved": False,
                    "instantiable": None,
                    "declared_working": None,
                    "auth_requirement": "unknown",
                    "failure_kind": failure_kind,
                },
                "metadata": {"inventory_sources": inventory_sources},
                "resolution_error": message,
            })
            report.errors.append({
                "source": f"g4f.Provider:{name}",
                "error": message,
                "error_type": type(exc).__name__,
                "inventory_sources": ",".join(inventory_sources),
                "failure_kind": failure_kind,
            })

    primary_count = sum("names" in sources for sources in inventory.values())
    extra_count = sum("extra" in sources for sources in inventory.values())
    report.sources.append({
        "url": "python://g4f.Provider.ProviderLoader",
        "status": "ok",
        "enumerated_count": len(inventory),
        "primary_count": primary_count,
        "extra_count": extra_count,
        "resolved_count": resolved_count,
        "unresolved_count": len(inventory) - resolved_count,
        "resolved_by_inventory": resolved_by_inventory,
    })
    _inspect_runtime_models(report)


def _deduplicate(report: DiscoveryReport) -> None:
    providers: dict[str, dict[str, Any]] = {}
    for item in report.providers:
        key = str(item["id"]).casefold()
        if key not in providers:
            item.setdefault("sources", [item.get("source", "unknown")])
            item.setdefault("resolution", {"resolved": None, "instantiable": None})
            providers[key] = item
            continue

        existing = providers[key]
        existing["sources"] = sorted(set(existing.get("sources", []) + item.get("sources", [item.get("source", "unknown")])))
        existing["models"] = sorted(set(existing.get("models", []) + item.get("models", [])))
        if item.get("base_url") and not existing.get("base_url"):
            existing["base_url"] = item["base_url"]
        if item.get("backup_url") and not existing.get("backup_url"):
            existing["backup_url"] = item["backup_url"]
        if item.get("resolution", {}).get("resolved") is True:
            existing["resolution"] = item["resolution"]
            existing["runtime"] = item.get("metadata", {})
            existing["auth"] = item.get("auth", existing.get("auth", {}))
        elif item.get("resolution", {}).get("resolved") is False and existing.get("resolution", {}).get("resolved") is None:
            existing["resolution"] = item["resolution"]
            existing["resolution_error"] = item.get("resolution_error")
    report.providers = sorted(providers.values(), key=lambda item: item["id"].casefold())

    models: dict[tuple[str, str], dict[str, Any]] = {}
    for item in report.models:
        key = (str(item["id"]).casefold(), str(item.get("provider") or "").casefold())
        if key not in models:
            models[key] = item
        else:
            models[key].setdefault("providers", [])
            models[key]["providers"] = _ordered_unique(models[key]["providers"] + item.get("providers", []))
            if models[key].get("provider_mapping_status") != "declared" and item.get("provider_mapping_status") == "declared":
                models[key]["provider_mapping_status"] = "declared"
    report.models = sorted(models.values(), key=lambda item: item["id"].casefold())

    provider_index = {item["id"].casefold(): item for item in report.providers}
    for model in report.models:
        for provider_name in model.get("providers", []):
            provider = provider_index.get(str(provider_name).casefold())
            if provider is not None:
                provider["models"] = _ordered_unique(provider.get("models", []) + [model["id"]])


def discover(timeout: float = 12.0, remote: bool = True, runtime: bool = True) -> DiscoveryReport:
    report = DiscoveryReport()
    if remote:
        discover_remote(report, timeout=timeout)
    if runtime:
        inspect_python_runtime(report)
    _deduplicate(report)
    return report
