<div align="center">

# ⚡ g4f-bridge

**Native G4F providers → OpenAI / Anthropic / Gemini-compatible local bridge**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white)](https://python.org)
[![Node](https://img.shields.io/badge/Node-22%2B-339933?style=flat&logo=nodedotjs&logoColor=white)](https://nodejs.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100%2B-009688?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Ink](https://img.shields.io/badge/Ink-7-000000?style=flat&logo=react&logoColor=white)](https://inkjs.dev)
[![License](https://img.shields.io/badge/License-GPL%203.0-181717?style=flat)](LICENSE)

```
  ┌─────────────────────────────────────────────────┐
  │  ▸ deepseek/r1      POST /v1/chat/completions   │
  │  ▸ gemini/pro         ← 200 OK (1.2s)           │
  │  ▸ gpt-4o            POST /v1/messages          │
  │  ▸ claude-3.5          ← 200 OK (3.4s)          │
  │                                                 │
  │  [q] stop  [r] restart  [c] config  [m] models  │
  └─────────────────────────────────────────────────┘
```

</div>

---

## Quick Start

```bash
git clone -b discovery/api-less https://github.com/ZProtons/g4f-bridge-apiless.git
cd g4f-bridge-apiless
python -m pip install -e .
g4f-bridge
```

The bridge discovers models from the installed G4F runtime and invokes their declared provider classes directly. No g4f.space gateway key or hosted G4F API endpoint is configured.

---

## Commands

**TUI**
```
g4f-bridge                Start the bridge dashboard
g4f-bridge setup          Deprecated (no gateway-key setup required)
g4f-bridge config         IDE targets and settings
g4f-bridge models         Model picker
g4f-bridge dashboard      Live logs
```

**CLI**
```
g4f-bridge -l                 List models from the installed G4F runtime
g4f-bridge -l 10              List top 10 models
g4f-bridge -b                 Auto-select top 15 models
g4f-bridge -b 5               Top 5 models
g4f-bridge -m gpt             Search by name
g4f-bridge -b -t              Auto-select + test before saving
g4f-bridge -b --target all    Generate for all tools

```

---

## How It Works

```
Your Tool ──► g4f-bridge:1337 ──► G4F native provider classes
               │
               ├── Resolves model → ordered G4F providers
               ├── Translates OpenAI ⇄ Anthropic / Gemini
               └── Streams native provider output
```

| Endpoint | Format | Tools |
|----------|--------|-------|
| `POST /v1/chat/completions` | OpenAI Chat | OpenCode, Codex, Cursor, Antigravity |
| `POST /v1/messages` | Anthropic Messages | Claude Code |
| `GET /v1/models` | Model Discovery | All |

---

## Supported Tools

| Tool | Config | Format | Status |
| :--- | :--- | :--- | :--- |
| OpenCode | ~/.config/opencode/opencode.json | @ai-sdk/openai-compatible | ✅ Working |
| Claude Code | ~/.claude/settings.json | Anthropic env vars | ✅ Working |
| Codex CLI | ~/.codex/config.toml | Custom provider | ⚠️ Beta |
| Cursor | ~/.cursor/settings.json | OpenAI API | ❌ In Devlopment  |
| Antigravity | ~/.gemini/settings.json | Base URL | ❌ In Devlopment |

---

## Configuration

```
~/.g4f-bridge/
└── settings.json     IDEs, models, preferences
```

**Custom config directory**
```bash
export G4F_BRIDGE_CONFIG_DIR=/path/to/custom/dir
g4f-bridge
```

**Provider credentials:** The bridge does not require a G4F gateway API key. Individual upstream providers may still require their own credentials, cookies, or browser sessions.

**No-relay policy:** The observed G4F `Groq` route is blocked because it returned a G4F cake-credit budget error. Provider classes whose declared `url`, `api_base`, `api_endpoint`, or `base_url` points to `g4f.dev`, `g4f.space`, or `g4f-api.com` are also rejected. This blocks identified relay paths, but does not certify every G4F provider as direct-upstream: implementations that hide routing in helper modules or dynamically constructed URLs still require source/runtime auditing.

---

## Features

- Native G4F provider execution with known G4F relay routes blocked
- OpenAI-compatible completions plus Anthropic and Gemini request translation
- Live model stress testing — SSE stream sanitization
- Model discovery endpoint — real-time TUI dashboard
- Cross-platform (Linux/macOS/Windows)

---

## Project Structure

```
g4f-bridge/
├── smart_bridge.py          Python shim
├── src/bridge/              FastAPI server
│   ├── main.py              CLI entry + TUI launcher
│   ├── models.py            Model discovery, testing
│   ├── translate.py         Anthropic ⇄ OpenAI translation
│   └── utils.py             Config, preflight checks
├── src/configs/             Per-IDE config generators
├── tui/                     Node.js TUI (Ink + React)
│   ├── index.tsx            TUI entry
│   ├── app.tsx              Root component
│   ├── screens/             5 screens
│   ├── components/          Reusable UI
│   └── lib/                 API, config, process
├── requirements.txt
├── pyproject.toml
└── package.json
```

---

## Native G4F execution and discovery

The fork adds source-driven provider discovery. It reads the same registries used by
the G4F provider documentation and inspects the installed G4F Python runtime. It
does not maintain a second hardcoded provider catalogue.

Inspect the installed runtime without contacting remote registries:

```bash
python -m pip install -e .
python -m src.bridge.discovery --no-remote --pretty
```

Useful modes:

```bash
python -m src.bridge.discovery --no-remote --pretty  # installed G4F runtime only
python -m src.bridge.discovery --no-runtime --pretty # remote registries only
```

The JSON report records provider/model metadata, discovery provenance, source
errors, and optional authentication hints. Runtime discovery reads G4F's own
ModelRegistry and prefers its generated `g4f.models.__models__` mapping for model-to-provider
candidates. Provider order is preserved because it can represent fallback priority. Models
with no configured provider are marked `provider_mapping_status: "none_declared"`; this
is distinct from a failed provider lookup.

The runtime report keeps `ProviderLoader.names` (primary loader inventory) separate
from `ProviderLoader.extra` (supplemental exports). Both inventories are inspected, but
an entry in `extra` is not assumed to be resolvable by `from_name()`. Provider records
include their `inventory_sources`, and unresolved records include a `failure_kind` and
the original exception type/message. Loader source counts report primary and supplemental
inventory sizes separately. This prevents supplemental symbols such as route helpers or
provider exports without a loader dispatch path from being misreported as ordinary
provider-class import failures.

Provider metadata is not a health check: `working` and `needs_auth` are declarations
from the installed provider class, not live test results. `resolved` means only that
the G4F loader returned a provider class; `instantiable` and live availability remain
unknown until separately tested. Provider/model probing and native request routing
are subsequent milestones.

**API-key boundary:** this project aims to remove dependence on a G4F-hosted
gateway key. Individual upstream providers may still require their own API keys,
cookies, browser sessions, or other credentials. Hosted fallback URLs must not
silently be treated as native/API-less providers.


<div align="center">GPL-3.0</div>
