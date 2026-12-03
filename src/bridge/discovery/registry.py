"""Discover G4F providers and models from live registries and the installed runtime.

The registry is intentionally source-driven: provider names are not maintained in
this project. Remote registries are treated as untrusted, optional inputs; failures
are recorded and never prevent local runtime inspection.
"""
from __future__ import annotations

import importlib
import json
import logging
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any

logger = logging.getLogger("g4f-bridge.discovery")

DOCS_PAGE = "https://g4f.dev/docs/providers-and-models.html"
LIVE_PROVIDER_REGISTRY = "https://g4f.dev/dist/js/providers.json"
CUSTOM_REGISTRIES = (
    "https://g4f.space/custom/api/servers",
    "https://g4f.space/custom/api/servers/public",
)
CORE_REGISTRIES = (
    "https://g4f.space/backend-api/v2/providers",
    "https://g4f.space/backend-api/v2/models",
)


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
        headers={"User-Agent": "g4f-bridge-apiless/0.1 (provider discovery)"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status < 200 or response.status >= 300:
            raise urllib.error.HTTPError(url, response.status, response.reason, response.headers, None)
        return json.loads(response.read().decode("utf-8"))


def _records(payload: Any) -> list[dict[str, Any]]:
    """Extract object records from common API envelope shapes without assuming one schema."""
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
    # Some registries use a name -> metadata mapping.
    if payload and all(isinstance(v, dict) for v in payload.values()):
        return [dict(v, **({"name": k} if not any(n in v for n in ("name", "id", "key", "provider")) else {}))
                for k, v in payload.items()]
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
        "base_url": _first(record, "baseUrl", "base_url", "url", "endpoint"),
        "backup_url": _first(record, "backupUrl", "backup_url"),
        "models": [str(m.get("id") or m.get("name") or m) if isinstance(m, dict) else str(m)
                   for m in models if m not in (None, "")],
        "auth": _first(record, "auth", "authType", "auth_type", "requiresAuth", "requires_auth"),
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
            "source": source,
            "metadata": record,
        })
    return output


def _fetch_source(report: DiscoveryReport, url: str, timeout: float) -> Any | None:
    try:
        payload = _get_json(url, timeout)
        report.sources.append({"url": url, "status": "ok"})
        return payload
    except Exception as exc:  # remote registries are optional
        report.sources.append({"url": url, "status": "error", "error": str(exc)})
        report.errors.append({"source": url, "error": str(exc)})
        logger.debug("Discovery source failed (%s): %s", url, exc)
        return None


def discover_remote(report: DiscoveryReport, timeout: float = 12.0) -> None:
    payload = _fetch_source(report, LIVE_PROVIDER_REGISTRY, timeout)
    if payload is not None:
        for item in _records(payload):
            normalized = _provider_record(item, LIVE_PROVIDER_REGISTRY)
            if normalized:
                report.providers.append(normalized)

    for url in CUSTOM_REGISTRIES:
        payload = _fetch_source(report, url, timeout)
        if payload is None:
            continue
        for item in _records(payload):
            normalized = _provider_record(item, url)
            if normalized:
                report.providers.append(normalized)

    provider_url, model_url = CORE_REGISTRIES
    payload = _fetch_source(report, provider_url, timeout)
    if payload is not None:
        for item in _records(payload):
            normalized = _provider_record(item, provider_url)
            if normalized:
                report.providers.append(normalized)

    payload = _fetch_source(report, model_url, timeout)
    if payload is not None:
        report.models.extend(_model_records(payload, model_url))


def inspect_python_runtime(report: DiscoveryReport) -> None:
    """Inspect the installed G4F package; no project-maintained provider list."""
    try:
        provider_module = importlib.import_module("g4f.Provider")
        loader = getattr(provider_module, "ProviderLoader", None)
        names = getattr(loader, "names", ()) if loader else ()
        extra = getattr(loader, "extra", ()) if loader else ()
        seen: set[str] = set()
        for raw_name in [*names, *extra]:
            name = str(raw_name)
            if name in seen:
                continue
            seen.add(name)
            try:
                provider_cls = loader.from_name(name) if loader and hasattr(loader, "from_name") else None
                if provider_cls is None:
                    continue
                provider_name = getattr(provider_cls, "__name__", name)
                report.providers.append({
                    "id": name,
                    "name": provider_name,
                    "source": "installed-g4f-runtime",
                    "base_url": getattr(provider_cls, "url", None),
                    "backup_url": None,
                    "models": [],
                    "auth": {
                        "working": getattr(provider_cls, "working", None),
                        "needs_auth": getattr(provider_cls, "needs_auth", None),
                        "supports_stream": getattr(provider_cls, "supports_stream", None),
                    },
                    "metadata": {
                        "module": getattr(provider_cls, "__module__", None),
                        "class": provider_name,
                    },
                })
            except Exception as exc:
                report.errors.append({"source": f"g4f.Provider:{name}", "error": str(exc)})
        report.sources.append({
            "url": "python://g4f.Provider.ProviderLoader",
            "status": "ok",
            "provider_count": len(seen),
        })
    except ImportError as exc:
        report.sources.append({"url": "python://g4f", "status": "unavailable", "error": str(exc)})
        report.errors.append({"source": "python://g4f", "error": str(exc)})


def _deduplicate(report: DiscoveryReport) -> None:
    providers: dict[str, dict[str, Any]] = {}
    for item in report.providers:
        key = str(item["id"]).casefold()
        if key not in providers:
            providers[key] = item
            continue
        existing = providers[key]
        existing["sources"] = sorted(set(existing.get("sources", [existing["source"]]) + [item["source"]]))
        existing["models"] = sorted(set(existing.get("models", []) + item.get("models", [])))
        # Keep runtime metadata and remote endpoints together instead of discarding provenance.
        if item["source"] == "installed-g4f-runtime":
            existing["runtime"] = item.get("metadata", {})
        if item.get("base_url") and not existing.get("base_url"):
            existing["base_url"] = item["base_url"]
        if item.get("backup_url") and not existing.get("backup_url"):
            existing["backup_url"] = item["backup_url"]
    report.providers = sorted(providers.values(), key=lambda item: item["id"].casefold())

    models: dict[tuple[str, str], dict[str, Any]] = {}
    for item in report.models:
        key = (str(item["id"]).casefold(), str(item.get("provider") or "").casefold())
        models.setdefault(key, item)
    report.models = sorted(models.values(), key=lambda item: item["id"].casefold())


def discover(timeout: float = 12.0, remote: bool = True, runtime: bool = True) -> DiscoveryReport:
    report = DiscoveryReport()
    if remote:
        discover_remote(report, timeout=timeout)
    if runtime:
        inspect_python_runtime(report)
    _deduplicate(report)
    return report
