<p align="center">
  <a href="python-api.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="python-api.zh-CN.md">简体中文</a></sub>
</p>

# Python Library API Reference

Undefined can be embedded as a Python library into other applications, scripts, or test environments to reuse the configuration system, AI client, Skills registries, cognitive memory, knowledge base, and other components without starting the full QQ Bot CLI.

> CLI entrypoints (`Undefined` / `Undefined-webui`) remain unchanged; the library embedding path is isolated from the CLI startup chain. See [Configuration Reference — Library Embedding](configuration.md#2-library-embedded-configuration).

---

## Installation

```bash
# Source development
uv sync

# Or PyPI package
pip install Undefined-bot
```

Supported Python versions: `3.11` ~ `3.13`.

The package includes a [`py.typed`](../src/Undefined/py.typed) marker so mypy, Pyright, and IDEs consume type annotations directly.

---

## Recommended Import Paths

### Root Package (`stable`, lazy re-export)

The following symbols are guaranteed to remain stable via `from Undefined import …` (see the full list in [Public API Symbol Table](#public-api-symbol-table) below):

```python
from Undefined import (
    __version__,
    Config,
    get_config,
    set_config,
    AIClient,
    ToolRegistry,
    AgentRegistry,
    PipelineRegistry,
    BaseRegistry,
    AnthropicSkillRegistry,
    CognitiveService,
    KnowledgeManager,
    MemeService,
    AttachmentRegistry,
    RuntimeAPIServer,
    RuntimeAPIContext,
)
```

Root-package symbols match the [Public API Symbol Table](#public-api-symbol-table); if you prefer more granular imports, you may use the subpackage paths below—both are semantically identical.

### Subpackages (`stable` / `subpackage`)

| Stability | Module | Common Symbols |
|-----------|--------|----------------|
| stable | `Undefined.config` | `Config`, `get_config`, `set_config`, `ConfigBuilder`, `ChatModelConfig`, `VisionModelConfig`, … |
| stable | `Undefined.ai` | `AIClient` |
| stable | `Undefined.skills` | `ToolRegistry`, `AgentRegistry`, `PipelineRegistry` |
| stable | `Undefined.cognitive` | `CognitiveService`, `CognitiveVectorStore`, `ProfileStorage`, … |
| stable | `Undefined.knowledge` | `KnowledgeManager`, `Embedder`, `Reranker`, `RetrievalRuntime` |
| stable | `Undefined.memes` | `MemeService`, `MemeStore`, `MemeWorker`, … |
| stable | `Undefined.attachments` | `AttachmentRegistry` |
| stable | `Undefined.api` | `RuntimeAPIServer`, `RuntimeAPIContext` |
| subpackage | `Undefined.skills.registry` | `BaseRegistry`, `SkillItem`, `SkillStats` |
| subpackage | `Undefined.skills.anthropic_skills` | `AnthropicSkillRegistry` |
| subpackage | `Undefined.mcp` | `MCPToolRegistry`, `MCPToolSetRegistry` |

### Backward-Compatible Import Paths

After module splitting, the following import paths remain valid (pointing to the subpackage public API rather than sibling single `.py` files):

```python
from Undefined.config.loader import Config          # → Undefined.config.Config
from Undefined.ai.client import AIClient
from Undefined.attachments import AttachmentRegistry
from Undefined.skills.tools import ToolRegistry
from Undefined.cognitive.service import CognitiveService
from Undefined.knowledge.manager import KnowledgeManager
from Undefined.memes.service import MemeService
from Undefined.api.app import RuntimeAPIServer
```

> **Note**: Do not keep full `.py` copies alongside a package directory of the same name (e.g., `handlers.py` + `handlers/`). Python will only load the package directory, turning the sibling `.py` file into unreachable dead code; the repository enforces this via `tests/test_package_layout.py`.

### Internal Modules (No Stability Guarantee)

The following modules are **not** re-exported from the root package and are not guaranteed to remain compatible across versions:

- `Undefined.main`, `Undefined.webui`, `Undefined.handlers`, `Undefined.onebot`
- Runtime orchestration modules under `Undefined.services`; the sole internal import path for `AICoordinator` is `Undefined.services.coordinator` (the old `Undefined.services.ai_coordinator` path has been removed)
- `Undefined.config.coercers`, `Undefined.config.parsers` (`Undefined.config.model_parsers` is kept solely as a compatibility re-export)
- `Undefined.utils.io`, `Undefined.utils.paths`

Internal OneBot timestamp parsing provides two conventions: `parse_message_time(message)` retains the current-time fallback on invalid timestamps for existing display callers; `try_parse_message_time(message)` returns `datetime | None` for scenarios such as history statistics where unknown timestamps must be distinguished. Both support seconds, milliseconds, and numeric string timestamps; statistical callers must filter out `None` before counting or sorting rather than substituting the current time.

---

## Configuration API

The core entrypoints for library embedding are `Config.from_mapping()` and the opt-in `set_config()`.

### Loading Precedence

```
Explicit Python mapping / override  >  config.toml  >  Environment Variables  >  Code Defaults
```

- `Config.from_mapping()` / `Config.builder()`: **Does not read** `config.toml`, `config.local.json`, or `.env`, making it ideal for tests and fileless deployments; `[webui]` uses the provided mapping just like all other fields, and an explicit superadmin is still automatically added to the admin list.
- `Config.load()`: Loads from a specified path or `config.toml` under CWD (CLI path).
- Environment variables serve as a fallback only when the corresponding item is **not provided** in TOML / mapping; see [Configuration Reference — Environment Variable Fallback](configuration.md#8-environment-variable-fallbacks-migration-guide).

`Config.load(strict=False)` relaxes only required-field validation; TOML syntax, encoding, or file read errors still raise `ValueError`. On reload failure, `ConfigManager.reload()` retains the previous configuration; if a subscriber fails to apply changes, it logs the error while keeping the updated config and will notify again on a subsequent reload of the same content. Runtime hot-reload applicator functions report failures after completing remaining synchronous steps, and background failures also enter retry.

`WebUISettings.from_config(config, config_exists=...)` builds settings from an already-validated `Config` without reading files; a running WebUI uses this entrypoint to refresh the snapshot for the same reload. `config_exists` indicates whether the snapshot came from an existing configuration; either an explicit or implicit `changeme` flags default-password mode and blocks login. The standalone `load_webui_settings()` retains lenient parsing and initial defaults for first-time startup and must not be used in place of a validated runtime snapshot.

### `Config.from_mapping`

Constructs configuration from an in-memory `dict` matching the structure of `config.toml`:

```python
from Undefined.config import Config

cfg = Config.from_mapping(
    {
        "core": {"bot_qq": 123456, "superadmin_qq": 654321},
        "onebot": {"ws_url": "ws://127.0.0.1:3001"},
        "models": {
            "chat": {
                "api_url": "https://api.example/v1",
                "api_key": "sk-xxx",
                "model_name": "gpt-4o-mini",
            },
            "vision": {
                "api_url": "https://api.example/v1",
                "api_key": "sk-xxx",
                "model_name": "gpt-4o-mini",
            },
            "agent": {
                "api_url": "https://api.example/v1",
                "api_key": "sk-xxx",
                "model_name": "gpt-4o-mini",
            },
        },
    },
    strict=False,  # Relaxed for library embedding / tests; strict=True recommended for production bots
)

print(cfg.chat_model.model_name)  # gpt-4o-mini
```

With `strict=True`, missing required fields (such as `onebot.ws_url`, each model's `api_url`, etc.) raise an exception, matching CLI strict-mode behavior.

### `OneBotClient` File Transport Dependencies

`OneBotClient(ws_url, token="", *, config_getter=None, file_transport=None)` preserves the original positional arguments and send return values. When no configuration is injected, local files default to `local`, preserving legacy local-path sending behavior; when embedded usage needs Stream uploads, pass a `config_getter` explicitly returning `FileSendSettings("stream")`, or inject a callable returning the current `Config` if hot reload at runtime is needed:

```python
from Undefined.onebot import OneBotClient

client = OneBotClient(cfg.onebot_ws_url, cfg.onebot_token, config_getter=lambda: cfg)
```

`OneBotFileTransport`'s `chunk_size`, `timeout`, and `store` are intended for test injection rather than additional business configuration. URL mode requires passing the same client into `RuntimeAPIContext.onebot` and explicitly starting `RuntimeAPIServer`; the server binds to the client's temporary file store and actual listening port, and OneBot send methods do not start Runtime automatically. Preparation errors raise `FileTransferError` with `mode`, `stage`, `user_message`, and the `file_transfer_error` flag; unconfirmed outcomes after dispatch still raise `OneBotDeliveryUncertainError`. See [Configuration Reference](configuration.md#43-onebot-protocol-client-connection) for detailed modes and deployment requirements.

### `OneBotClient` Shutdown & Reconnect

`stop_accepting_messages()` closes ingestion for new messages and notice events while keeping handling of existing API responses active so already-accepted tasks can wind down; `drain_message_tasks()` can then be awaited until those tasks finish. `disconnect()` closes the new-event gate first, then closes the WebSocket and cancels and reaps remaining message tasks; calling it directly will not spawn new message tasks during teardown either.

`disconnect()` terminates the current client instance; subsequent startups should create a new `OneBotClient`. On network disconnection, `run_with_reconnect()`'s auto-reconnect path neither calls `disconnect()` nor closes the new-event gate.

### `Config.builder`

Fluent builder suited for overriding a few fields on top of a base mapping:

```python
cfg = (
    Config.builder()
    .with_mapping({"onebot": {"ws_url": "ws://127.0.0.1:3001"}, "models": {...}})
    .override(log_level="DEBUG")
    .build(strict=False)
)
```

### `set_config` (Opt-in Singleton Injection)

Injects an already-constructed `Config` into the global singleton for `get_config()` and `get_config_manager().load()`:

```python
from Undefined.config import Config, get_config, get_config_manager, set_config

cfg = Config.from_mapping({...}, strict=False)
set_config(cfg)

assert get_config(strict=False) is cfg
assert get_config_manager().load(strict=False) is cfg
```

**Constraints**:

- `set_config()` is strictly for opt-in library embedding; **CLI / WebUI startup chains must never call it**.
- When `set_config()` has not been called, `get_config()` continues to read `./config.toml` under CWD (matching CLI behavior).
- Injecting updates the `ConfigManager` cache, so embedded code should not mix it with separate `Config.load()` instances.

### Environment-Only Construction

When the mapping is empty, registered environment variables still act as fallbacks to populate configuration:

```python
import os

os.environ["ONEBOT_WS_URL"] = "ws://127.0.0.1:3001"
os.environ["CHAT_MODEL_API_URL"] = "https://api.example/v1"
# ... other required env vars

cfg = Config.from_mapping({}, strict=False)
```

See [Configuration Reference §8](configuration.md#8-environment-variable-fallbacks-migration-guide) for the complete environment variable registry.

---

## Typical Embedding Examples

### Unit Testing

```python
from Undefined.config import Config, set_config

@pytest.fixture
def app_config():
    cfg = Config.from_mapping(MINIMAL_MAPPING, strict=False)
    set_config(cfg)
    yield cfg
```

### Reusing `AIClient` in a Script

```python
from Undefined.config import Config
from Undefined.ai.client import AIClient

cfg = Config.from_mapping({...}, strict=False)
client = AIClient(cfg)
# Use client to issue LLM requests …
```

### Mounting the Runtime API

```python
from Undefined.config import Config, set_config
from Undefined.api import RuntimeAPIServer, RuntimeAPIContext

cfg = Config.from_mapping({...}, strict=True)
set_config(cfg)
server = RuntimeAPIServer(RuntimeAPIContext(...))
```

---

## Public API Symbol Table

Symbols listed in the root package and subpackage `__all__` exports form the stable surface and will not break within a semver minor release.

### Root Package Re-exports (`stable`)

| Symbol | Defining Module | Description |
|--------|-----------------|-------------|
| `__version__` | `Undefined` | Package version |
| `Config` | `Undefined.config` | Application configuration dataclass |
| `get_config` | `Undefined.config` | Retrieve the global config singleton |
| `set_config` | `Undefined.config` | Opt-in Config injection (never called by CLI) |
| `Config.builder` | `Undefined.config` | Fluent config builder |
| `Config.from_mapping` | `Undefined.config` | Build config from a dict |
| `AIClient` | `Undefined.ai` | LLM request client |
| `ToolRegistry` | `Undefined.skills` | Tool registry |
| `AgentRegistry` | `Undefined.skills` | Agent registry |
| `PipelineRegistry` | `Undefined.skills` | Auto-processing pipeline registry |
| `BaseRegistry` | `Undefined.skills.registry` | Base registry class |
| `AnthropicSkillRegistry` | `Undefined.skills.anthropic_skills` | Anthropic Skills registry |
| `CognitiveService` | `Undefined.cognitive` | Cognitive memory service |
| `KnowledgeManager` | `Undefined.knowledge` | Local knowledge base manager |
| `MemeService` | `Undefined.memes` | Meme library service |
| `AttachmentRegistry` | `Undefined.attachments` | Attachment UID registry |
| `RuntimeAPIServer` | `Undefined.api` | Main-process Runtime API server |
| `RuntimeAPIContext` | `Undefined.api` | Runtime API execution context |

### Subpackage Public Surface

| Package | Stability | Symbols |
|---------|-----------|---------|
| `Undefined.config` | stable | `Config`, `get_config`, `get_config_manager`, `set_config`, `WebUISettings`, `load_webui_settings`, `ChatModelConfig`, `VisionModelConfig`, `SecurityModelConfig`, `APIConfig`, `AgentModelConfig`, `EmbeddingModelConfig`, `GrokModelConfig`, `RerankModelConfig`, `ModelPool`, `ModelPoolEntry`, `MemeConfig`, `MessageBatcherConfig`, `RenderCacheConfig` |
| `Undefined.ai` | stable | `AIClient` |
| `Undefined.skills` | stable | `ToolRegistry`, `AgentRegistry`, `PipelineRegistry` |
| `Undefined.skills.registry` | subpackage | `BaseRegistry`, `SkillItem`, `SkillStats`, `RegistryExecutionTimeoutError` |
| `Undefined.skills.anthropic_skills` | subpackage | `AnthropicSkillRegistry` |
| `Undefined.skills.pipelines` | subpackage | `PipelineRegistry`, `PipelineDetection` |
| `Undefined.cognitive` | stable | `CognitiveService`, `CognitiveVectorStore`, `ProfileStorage`, `HistorianWorker`, `JobQueue` |
| `Undefined.knowledge` | stable | `KnowledgeManager`, `Embedder`, `Reranker`, `RetrievalRuntime` |
| `Undefined.memes` | stable | `MemeService`, `MemeStore`, `MemeWorker`, `MemeVectorStore`, `MemeRecord`, `MemeSearchItem`, `MemeSourceRecord` |
| `Undefined.attachments` | stable | `AttachmentRegistry` |
| `Undefined.api` | stable | `RuntimeAPIServer`, `RuntimeAPIContext` |
| `Undefined.mcp` | subpackage | `MCPToolRegistry`, `MCPToolSetRegistry` |

All read, write, revision-history, and merge-lock operations on `ProfileStorage` accept only `user` / `group` entity types and non-empty single-segment entity IDs (rejecting path separators, `.` / `..`, or Windows drive letters). After resolving symlinks, profile files and revision history paths must remain inside `base_path`, otherwise `ValueError` is raised; path resolution and file I/O run together on worker threads so the event loop is not blocked. Runtime's profile query endpoint translates such errors into HTTP 400.

---

## Related Documentation

- [Configuration Reference](configuration.md) — TOML fields, hot reload, library embedding (§2), full environment variable table (§8)
- [Installation & Deployment](deployment.md) — CLI deployment and library embedding cross-reference
- [Runtime API / OpenAPI](openapi.md) — HTTP integration
- [Development & Extension Hub](development.md) — Source tree and self-check commands
