<div align="center">

# ⚡ g4f-bridge-apiless

**Native G4F Python providers → OpenAI, Anthropic, Gemini and Responses-compatible local bridge**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100%2B-009688?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![License](https://img.shields.io/badge/License-GPL%203.0-181717?style=flat)](LICENSE)

No G4F API key. No g4f.space gateway. No hardcoded provider/model catalogue.

</div>

---

## What it does

`g4f-bridge-apiless` exposes locally installed G4F Python providers through a localhost API that coding tools can consume.

- Discovers model IDs and provider mappings from the installed `g4f` package.
- Resolves each model/provider pair independently.
- Probes real completions and can filter the selected catalogue to working pairs.
- Calls G4F's Python client directly with `api_key=None`.
- Translates OpenAI Chat Completions, Anthropic Messages, Gemini generateContent and OpenAI Responses formats.
- Generates configuration for OpenCode, Claude Code, Codex CLI, Cursor and Antigravity.

The bridge does **not** call `g4f.space`, use a G4F hosted API key, or consume the G4F hosted API request quota. Individual upstream providers can still enforce their own rate limits, availability restrictions or authentication requirements.

## Quick start

```bash
git clone -b discovery/api-less https://github.com/ZProtons/g4f-bridge-apiless.git
cd g4f-bridge-apiless
python -m pip install -e .
g4f-bridge-apiless
```

Python 3.10+ is required. G4F is installed as a Python dependency. On first run, the bridge discovers the installed runtime catalogue and generates configuration for detected tools.

## CLI

```bash
# List all loadable native G4F model/provider pairs
g4f-bridge-apiless --list

# List the first 25 pairs
g4f-bridge-apiless --list 25

# Search model or provider names
g4f-bridge-apiless --model gemini

# Select the first 20 discovered pairs
g4f-bridge-apiless --best 20

# Probe selected pairs before saving them
g4f-bridge-apiless --best 20 --test

# Select tools explicitly
g4f-bridge-apiless --best 20 --target opencode claude-code

# Generate configs for every supported tool
g4f-bridge-apiless --best --target all
```

The original `g4f-bridge` command is also installed as a compatibility alias.

## Discovery and probing

The documentation page is consulted as a reference:

https://g4f.dev/docs/providers-and-models.html

The executable catalogue comes from the installed Python runtime, not the page's JavaScript or hosted-API examples:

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
