"""Live model discovery for G4F API-less access.

No provider or model is hardcoded. Models come from the public catalog at
https://g4f.space/v1/models, and the provider metadata comes from
https://g4f.dev/dist/js/providers.json. Neither call sends an API key.
"""

import json
import logging
import urllib.request
from dataclasses import dataclass, field, asdict

logger = logging.getLogger("g4f-bridge.apiless")

CATALOG_URL = "https://g4f.space/v1/models"
PROVIDERS_URL = "https://g4f.dev/dist/js/providers.json"
CHAT_URL = "https://g4f.space/v1/chat/completions"
USER_AGENT = "g4f-bridge-apiless/0.1"


@dataclass
class CatalogModel:
    raw_id: str               # e.g. "srv_mwwi0gz1a5cf5449efec:openai/gpt-oss-120b"
    server_id: str | None     # "srv_..." prefix, or None for unprefixed ids
    model: str                # upstream model name, e.g. "openai/gpt-oss-120b"
    owner: str | None = None  # provider/owner field reported by the catalog
    requests: int = 0         # popularity counter reported by the catalog


@dataclass
class ProbeResult:
    raw_id: str
    ok: bool
    status: int | None = None
    latency_s: float | None = None
    error: str | None = None
    sample: str | None = None
    extra: dict = field(default_factory=dict)


def _get_json(url: str, timeout: float = 20.0):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_model_id(raw_id: str) -> tuple[str | None, str]:
    """Split 'srv_xxx:upstream/model' into (server_id, model)."""
    if ":" in raw_id:
        server, _, model = raw_id.partition(":")
        if server.startswith("srv_"):
            return server, model
    return None, raw_id


def fetch_catalog(url: str = CATALOG_URL) -> list[CatalogModel]:
    """Return every catalog entry, skipping the 'auto' router entry."""
    data = _get_json(url).get("data", [])
    models: list[CatalogModel] = []
    for entry in data:
        raw_id = (entry.get("id") or entry.get("model") or "").strip()
        if not raw_id or raw_id == "auto":
            continue
        server_id, model = parse_model_id(raw_id)
        models.append(CatalogModel(
            raw_id=raw_id,
            server_id=server_id,
            model=model,
            owner=entry.get("owned_by") or entry.get("owner") or entry.get("provider"),
            requests=int(entry.get("requests") or 0),
        ))
    logger.info("Catalog returned %d models", len(models))
    return models


def fetch_provider_meta(url: str = PROVIDERS_URL) -> dict:
    """Return the providers.json document (providers, defaultModels, checkUrls, ...)."""
    return _get_json(url)


def provider_index(meta: dict) -> dict[str, dict]:
    """Map server_id -> provider entry, using the 'id' field that providers.json carries."""
    index: dict[str, dict] = {}
    for key, entry in (meta.get("providers") or {}).items():
        pid = entry.get("id")
        if pid:
            index[pid] = {"key": key, **entry}
    return index


def dump_catalog(models: list[CatalogModel]) -> list[dict]:
    return [asdict(m) for m in models]
