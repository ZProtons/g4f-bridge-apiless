<div align="center">

# ⚡ g4f-bridge-apiless

**Native G4F Python providers → OpenAI, Anthropic, Gemini and Responses-compatible local bridge**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100%2B-009688?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![License](https://img.shields.io/badge/License-GPL%203.0-181717?style=flat)](LICENSE)

No G4F API key. No hosted inference relay. No hardcoded provider/model catalogue.

</div>

---

## What it does

`g4f-bridge-apiless` exposes locally installed G4F Python providers through a localhost API that coding tools can consume.

- Imports the broad public G4F provider/model metadata catalogue and the installed Python runtime catalogue.
- Resolves each model/provider pair independently.
- Probes real completions and can filter the selected catalogue to working pairs.
- Separates catalogue visibility from native execution eligibility.
- Calls G4F's Python client directly with `api_key=None`.
- Translates OpenAI Chat Completions, Anthropic Messages, Gemini generateContent and OpenAI Responses formats.
- Generates configuration for OpenCode, Claude Code, Codex CLI, Cursor and Antigravity.

The bridge does **not** send inference requests through `g4f.space`, use a G4F hosted API key, or consume the G4F hosted completion quota. It does make read-only requests to G4F's public catalogue metadata endpoints (including the Core Providers/Models index); these requests are used only for discovery. Individual upstream providers can still enforce their own rate limits, availability restrictions or authentication requirements.

## Quick start

```bash
git clone -b discovery/api-less https://github.com/ZProtons/g4f-bridge-apiless.git
cd g4f-bridge-apiless
python -m pip install -e .
g4f-bridge-apiless
```

Python 3.10+ is required. G4F is installed as a Python dependency. On first run, the bridge discovers public model metadata, intersects it with installed native Python providers, and generates configuration for detected tools.

## CLI

```bash
# List all loadable native G4F model/provider pairs
g4f-bridge-apiless --list

# List the first 25 pairs
g4f-bridge-apiless --list 25

# Show the broad public G4F catalogue (including JS/core entries)
g4f-bridge-apiless --catalog

# Show only the first 100 catalogue entries
g4f-bridge-apiless --catalog 100

# Search native model or provider names
g4f-bridge-apiless --model gemini

# Select 20 native pairs distributed across providers
g4f-bridge-apiless --best 20

# Select every discovered native Python model/provider pair
g4f-bridge-apiless --all

# Probe all selected pairs; failures are reported but retained by default
g4f-bridge-apiless --all --test

# Explicitly filter to pairs that passed this live-test run
g4f-bridge-apiless --all --test --working-only

# Select tools explicitly
g4f-bridge-apiless --best 20 --target opencode claude-code

# Generate configs for every supported tool
g4f-bridge-apiless --best --target all
```

`--catalog` reports both `NATIVE` candidates and `CATALOG`-only entries. A catalogue entry may be JavaScript-only, hosted, browser-only, authenticated, or otherwise unavailable to the native Python runtime; it is not a promise that the model can be called without credentials. `--list`, `--best`, and `--all` operate on native Python candidates. `--best N` samples across providers rather than taking the first alphabetic entries; `--all` skips sampling and loads the full native candidate inventory.

Live probing is diagnostic, not a permanent availability verdict. Providers can fail temporarily due to quotas, CAPTCHA, browser sessions, network conditions, or upstream outages. Therefore `--test` reports results but **keeps all selected pairs by default**. Add `--working-only` only when you explicitly want to discard pairs that failed that particular test run. Search, audio, image, and video provider families remain visible in `--catalog` but are excluded from the text-chat model list used by coding clients.

The original `g4f-bridge` command is also installed as a compatibility alias.

## Discovery and probing

The bridge reads the public catalogue sources referenced by the documentation:

- `https://g4f.dev/dist/js/providers.json` — JavaScript provider manifest and endpoint metadata.
- G4F Core Providers/Models metadata endpoints — provider-to-model inventory.
- `https://g4f.dev/docs/providers-and-models.html` — documentation reference.

The JavaScript manifest and unmatched remote entries are **catalogue-only**. Core model IDs are admitted to native execution only when their provider also resolves as an installed Python provider and passes the bridge's auth/relay restrictions. Provider eligibility is always derived from the installed Python runtime:

- `g4f.Provider.ProviderLoader` enumerates provider classes.
- `g4f.models.ModelRegistry` enumerates model definitions.
- `g4f.models.__models__` supplies the model-to-provider mapping, including ordered provider candidates.

Each pair is independently resolved through G4F's provider loader. The optional `--test` path sends a small real completion through that exact provider/model pair. A provider declaration such as `working=True` is metadata, not proof of live availability.

Providers that declare mandatory authentication or resolve to known G4F-operated relay endpoints are excluded from API-less execution. This is a conservative policy, not a guarantee that every remaining third-party provider is permanently free or unrestricted.

## Local API

The bridge listens on `127.0.0.1:1337`.

| Endpoint | Protocol |
|---|---|
| `GET /v1/models` | OpenAI model list |
| `POST /v1/chat/completions` | OpenAI Chat Completions |
| `POST /v1/messages` | Anthropic Messages |
| `POST /v1/messages/count_tokens` | Anthropic token estimate |
| `GET /v1beta/models` | Gemini model list |
| `POST /v1beta/models/{model}:generateContent` | Gemini generate |
| `POST /v1/responses` | OpenAI Responses |

Clients may require a non-empty API-key field for a custom local endpoint. The generated `local-bridge` value is only a local compatibility placeholder; it is not a G4F credential and is not sent to an upstream provider.

## Configuration

Bridge settings are stored under:

```
~/.g4f-bridge/
```

No `keys.json` is needed. The bridge does not prompt for, store or forward G4F gateway API keys.

Supported configuration targets:

- OpenCode
- Claude Code
- Codex CLI
- Cursor
- Antigravity

## Development

```bash
python -m unittest discover -s tests -v
```

The repository is GPL-3.0 licensed. G4F and each upstream provider remain subject to their own licenses and terms.
