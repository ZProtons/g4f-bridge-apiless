<div align="center">

# ⚡ g4f-bridge

**Native G4F providers → OpenAI / Anthropic / Gemini-compatible local bridge**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white)](https://python.org)
[![Node](https://img.shields.io/badge/Node-22%2B-339933?style=flat&logo=nodedotjs&logoColor=white)](https://nodejs.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100%2B-009688?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Ink](https://img.shields.io/badge/Ink-7-000000?style=flat&logo=react&logoColor=white)](https://inkjs.dev)
[![License](https://img.shields.io/badge/License-GPL%203.0-181717?style=flat)](LICENSE)

</div>

---

## Quick Start

```bash
git clone -b discovery/api-less https://github.com/ZProtons/g4f-bridge-apiless.git
cd g4f-bridge-apiless
python -m pip install -e .
g4f-bridge
```

The bridge discovers models from the installed G4F runtime and invokes declared provider classes. It does not configure a G4F gateway key or hosted G4F API endpoint.

---

## How It Works

```
Your Tool ──► g4f-bridge:1337 ──► G4F provider implementation ──► upstream
```

| Endpoint | Format | Tools |
|----------|--------|-------|
| `POST /v1/chat/completions` | OpenAI Chat | OpenCode, Codex, Cursor, Antigravity |
| `POST /v1/messages` | Anthropic Messages | Claude Code |
| `GET /v1/models` | Model Discovery | All |

---

## Provider credentials and routing policy

The bridge does not require a G4F gateway API key. Individual upstream providers may
still require their own API keys, cookies, browser sessions, or other credentials.

The native provider resolver applies a strict no-known-relay policy:
- It rejects the observed G4F `Groq` route because it returned a G4F cake-credit budget error.
- It rejects provider classes whose declared `url`, `api_base`, `api_endpoint`, or
  `base_url` points to `g4f.dev`, `g4f.space`, or `g4f-api.com`.
- If a model has other declared candidates, those candidates remain eligible; if none
  remain, the model is not advertised.

This is a denylist for identified relay paths, not proof that every third-party G4F
provider implementation is direct-upstream. Provider implementations can hide routing
inside helper modules or dynamically constructed URLs; those require source/runtime
auditing before being certified as direct.

---

## Native G4F execution and discovery

Discovery reads the installed G4F model registry and generated model-to-provider mapping.
Provider order is preserved. Runtime discovery does not contact remote registries when
the bridge builds its local model catalogue.

Inspect the installed runtime:

```bash
python -m pip install -e .
python -m src.bridge.discovery --no-remote --pretty
```

Provider metadata is not a health check. A resolved provider class is not proof that
its upstream service is reachable or that its implementation avoids third-party relays.

<div align="center">GPL-3.0</div>
