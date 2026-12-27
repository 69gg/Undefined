<p align="center">
  <a href="configuration.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="" /></a>
</p>

# Configuration Reference (`config.toml`)

This document is the complete reference for Undefined's current configuration system, covering:
- Configuration loading order and parsing rules
- **Library-embedded** programmatic configuration (`Config.from_mapping` / `set_config`)
- Required fields in strict mode
- Purpose, defaults, constraints, and fallback behavior for every section and field
- Hot reload vs. restart-required boundaries
- Legacy field compatibility and environment variable migration recommendations

It is recommended to read this alongside [config.toml.example](../config.toml.example).

---

## 1. Configuration Files & Loading Mechanism

### 1.1 Primary Configuration File
- Primary file: `config.toml`
- Example template: `config.toml.example`
- When starting WebUI, if `config.toml` does not exist, it is automatically generated from the example template.
- If you already have `config.toml` and want to backfill newly added options/comments, use the "Sync Template" button in WebUI or run `python scripts/sync_config_template.py` (`uv run python scripts/sync_config_template.py` is also supported).
- Management's full save, incremental modification, restore, template sync, and password update share a read-modify-write lock on the config file and replace the file atomically; request cancellation waits until the write, main-loop hot reload, and any necessary credential revocation complete before propagating. Backup listing and restore reads are also serialized with backup pruning.
- During WebUI restore, sync, or reload, the old save queue is stopped and in-flight saves finish before replacing the configuration; the form pauses editing during this window and rebuilds from the server config once complete.

### 1.2 Runtime Local File
- `config.local.json`: Runtime-maintained local admin list (e.g., via `/admin add`).
- This file is merged with `core.admin_qq`.
- This file is also within the hot-reload watch scope.

### 1.3 Loading Precedence
1. Explicit values in `config.toml`
2. Corresponding environment variables (used as fallback only when the TOML field is missing)
3. Code defaults

Note: When an environment variable fallback is detected, a warning is logged; migrating settings into `config.toml` for unified management is recommended.

### 1.4 Parsing & Normalization Rules
- Read encoding: `utf-8-sig`.
- Strings: `strip()` is applied; empty strings are generally treated as unconfigured.
- Integers/floats: invalid values fall back to defaults.
- Booleans: supports `true/false`, `1/0`, `yes/no`, `on/off`.
- URL base addresses: `api_endpoints.*_base_url` automatically strips trailing `/`.
- TOML parse errors report the exact line and column, the offending line, and Windows path hints.

---

## 2. Library-Embedded Configuration

In addition to CLI / WebUI reading `config.toml` from CWD, Undefined supports **programmatically constructing configuration** in Python code for tests, scripts, or downstream applications embedding library components.

> For the full API reference, see [Python Library API Reference](python-api.md).

### 2.1 Use Cases

- Unit / integration tests: no real `config.toml` required
- Downstream applications: reusing modules such as `AIClient` or `KnowledgeManager` without launching the QQ Bot
- CI / containers: injecting secrets via environment variables + an empty mapping while keeping only non-sensitive items in config files

### 2.2 Loading Precedence

```
Python explicit mapping / builder.override  >  config.toml  >  environment variables  >  code defaults
```

| Entry Point | Reads `config.toml`? | Description |
|------|---------------------|------|
| `Config.load()` | Yes | Default CLI / WebUI path |
| `Config.from_mapping(dict)` | No | Pure in-memory construction |
| `Config.builder().with_mapping(...).build()` | No | Chained overrides on top of a mapping |
| `get_config()` | Conditional | Equivalent to `Config.load()` when `set_config()` has not been called |

`from_mapping` / `builder` still read **registered** fallback entries from process environment variables (for fields not provided in TOML / mapping). See [`env_registry.py`](../src/Undefined/config/env_registry.py) and [§8 Environment Variable Fallbacks](#8-environment-variable-fallbacks-migration-guide) for the registry.

All fields constructed in memory (including `[webui]`) come from the supplied mapping and the environment variables mentioned above; `config.toml`, `config.local.json`, and `.env` are not read. The dynamic admin file is only merged in the file-loading entry `Config.load()`, while in-memory construction still includes the explicit superadmin in the admin list.

### 2.3 `Config.from_mapping`

The structure matches `config.toml`, for example:

```python
from Undefined.config import Config

cfg = Config.from_mapping(
    {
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
    strict=False,
)
```

- `strict=True`: Same as CLI — raises an error and exits if any required field in [§3 Strict Mode](#3-strict-mode-stricttrue-required-fields) is missing.
- `strict=False`: Suitable for testing and progressive embedding; `strict=True` is still recommended for production bots.

### 2.4 `Config.builder`

```python
cfg = (
    Config.builder()
    .with_mapping(base_mapping)
    .override(log_level="DEBUG")
    .build(strict=False)
)
```

`override()` currently overrides top-level keys of the mapping; provide nested structures directly inside the dict passed to `with_mapping`.

### 2.5 `set_config()` (opt-in)

```python
from Undefined.config import Config, get_config, get_config_manager, set_config

cfg = Config.from_mapping({...}, strict=False)
set_config(cfg)
assert get_config(strict=False) is cfg
assert get_config_manager().load(strict=False) is cfg
```

**Hard Constraints**:

- `set_config()` is strictly for library-embedding opt-in; **CLI / WebUI startup chains must not call it**.
- When `set_config()` has not been called, `get_config()` still loads `./config.toml` from CWD, matching standalone Bot execution.
- Calling `set_config()` simultaneously updates the caches of both `get_config()` and `get_config_manager().load()`, preventing dual-track reads from returning different instances.

---

## 3. Strict Mode (`strict=True`) Required Fields

The main application flow loads configuration in strict mode. Missing any of the following fields will raise an error and exit:
- `core.bot_qq`
- `core.superadmin_qq`
- `onebot.ws_url`
- `models.chat.api_url` / `api_key` / `model_name`
- `models.vision.api_url` / `api_key` / `model_name`
- `models.agent.api_url` / `api_key` / `model_name`
- If `knowledge.enabled=true`, you must also configure: `models.embedding.api_url` / `model_name`

> Note: When `cognitive.enabled=true` and embedding is unconfigured, the program will not raise and exit; instead, it automatically degrades and disables cognitive memory at startup with a warning log.

---

## 4. Minimal Runnable Configuration Example

```toml
[core]
bot_qq = 123456
superadmin_qq = 654321

[onebot]
ws_url = "ws://127.0.0.1:3001"
token = ""

[models.chat]
api_url = "https://api.openai.com/v1"
api_key = "sk-xxx"
model_name = "gpt-4o-mini"

[models.vision]
api_url = "https://api.openai.com/v1"
api_key = "sk-xxx"
model_name = "gpt-4o-mini"

[models.agent]
api_url = "https://api.openai.com/v1"
api_key = "sk-xxx"
model_name = "gpt-4o-mini"
```

---

## 5. Complete Field Reference

### 4.1 `[core]` Core Bot Behavior

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `bot_qq` | `0` | Bot QQ number | Must be `>0` to be valid (required in strict mode) |
| `superadmin_qq` | `0` | Superadmin QQ number | Must be `>0` to be valid (required in strict mode) |
| `admin_qq` | `[]` | Initial admin list | Merged with dynamic admins in `config.local.json` |
| `forward_proxy_qq` | `0` | Audio forwarding proxy QQ (optional) | `<=0` treated as `None` |
| `process_every_message` | `true` | Whether to process every group chat message | When off, only handles @-mention triggers |
| `process_private_message` | `true` | Whether to process private chat replies | When off, private chats only record history without replying |
| `process_poke_message` | `true` | Whether to respond to pokes | When off, ignores pokes |
| `process_every_message_mode` | `"off"` | Allowlist/blacklist mode for handling every ordinary group message (matches `[access]`): `off` / `blacklist` / `allowlist` | In `allowlist` mode, an empty `process_every_message_allowed_group_ids` list means unrestricted (all groups enabled); filtering applies only when non-empty. In restricted groups, plain messages skip AI auto-replies while history, keyword replies, repeats, auto-extract pipelines, automations, and @/private/poke handling keep working; quoting a bot message does not count as @. Combined with `process_every_message=false`, plain messages are dropped even earlier. Supports hot reload |
| `process_every_message_allowed_group_ids` | `[]` | Group IDs allowed to process every ordinary message | Active in `allowlist` mode; empty = unrestricted (all groups enabled). Supports hot reload |
| `process_every_message_blocked_group_ids` | `[]` | Group IDs restricted to @mentions only | Active in `blacklist` mode; applies to everyone including superadmins. Supports hot reload |
| `context_recent_messages_limit` | `20` | Number of recent history messages injected into the prompt; frozen as a request-level snapshot before the current input batch is enqueued | `<0` treated as `0` (disables injection); no fixed upper bound, constrained by `max_records` and storage; enqueued requests are unaffected by subsequent messages or config hot reloads |
| `ai_request_max_retries` | `2` | Max retry attempts on a single LLM request failure; also taken when there are no tool calls and the actual `assistant.content` is blank/whitespace, retrying the exact same turn. Security model injection detection, Naga moderation, and injection-reply calls also use this count on retryable HTTP errors (429 / 5xx) | `<0` falls back to `0`; supports hot reload |
| `group_llm_queue_max_pending` | `128` | Admission limit for new requests in the per-model normal group-chat LLM waiting queue; supports env var `GROUP_LLM_QUEUE_MAX_PENDING` | Must be a positive integer, invalid values raise an error; supports hot reload; lowering it does not drop already accepted requests |
| `missing_tool_call_retries` | `3` | Corrective retry count when the model returns non-empty plain text that cannot be recovered as a usable tool call for the current turn (keeps assistant plain text + generic corrective prompt, without hardcoding specific tools); blank responses do not count toward this; before entering the next corrective retry round, a warning log records the full raw response as `raw_content=repr(...)`; see [Model API & Compatibility Layer](model-compatibility.md#text-tool-call-fallback-parsing) for format and fallback rules | `<0` falls back to `0`; supports hot reload |

---

### 4.2 `[access]` Access Control

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `mode` | `"off"` | Mode: `off` / `blacklist` / `allowlist` | Invalid values fall back to `off` |
| `allowed_group_ids` | `[]` | Group allowlist | Active in `allowlist` mode |
| `blocked_group_ids` | `[]` | Group blocklist | Active in `blacklist` mode (takes precedence) |
| `allowed_private_ids` | `[]` | Private chat allowlist | Active in `allowlist` mode |
| `blocked_private_ids` | `[]` | Private chat blocklist | Active in `blacklist` mode |
| `superadmin_bypass_allowlist` | `true` | Whether superadmin private chats bypass the private allowlist | Private chats only; does not affect groups |
| `superadmin_bypass_private_blacklist` | `false` | Whether superadmin private chats bypass the private blocklist | Private chats only |

Additional notes:
- If `access.mode` is unset while any list is non-empty, compatibility mode `legacy` (combined allowlist/blocklist) is entered; explicitly setting `mode` is recommended.
- `blocked_*` takes precedence over `allowed_*`.

---

### 4.3 `[onebot]` Protocol Client Connection

> **Deployment Prerequisite**: Sending and receiving QQ messages is handled entirely by an external protocol client; this section only describes how to connect to it. Please deploy an OneBot V11 protocol client (such as [NapCatQQ](https://github.com/NapNeko/NapCatQQ) or [Lagrange.Core](https://github.com/LagrangeDev/Lagrange.Core)) following its official documentation and configure WebSocket connectivity before filling in the fields below. See [Overview of Self-Hosted Services to Deploy Alongside](deployment.md#4-self-hosted-companion-services-overview) for a summary of the four self-hosted services.

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `ws_url` | `""` | OneBot WebSocket URL | Template examples usually set `ws://127.0.0.1:3001`; required in strict mode |
| `token` | `""` | OneBot token | Used in both URL query parameter and `Authorization` header |
| `file_send_mode` | `"local"` | Bot local file delivery method: `local` / `url` / `stream` | Missing or empty uses default for legacy deployment compatibility; trimmed and lowercased; invalid non-empty values raise a config error |
| `file_send_host` | `"127.0.0.1"` | Runtime download host passed to OneBot in URL mode | IPv4, IPv6, or domain name without scheme, port, or path; missing or empty uses default |

Changes to `onebot.ws_url` / `onebot.token` require restarting the process. `file_send_mode` / `file_send_host` support hot reload: each logical delivery obtains an independent snapshot when it starts; queued and in-flight deliveries keep their old values, while subsequent deliveries use the new values. Environment variables are `ONEBOT_FILE_SEND_MODE` / `ONEBOT_FILE_SEND_HOST`, following the TOML-first, env-fallback rule.

- `local` (default): Keeps the original path or `file://` format; the protocol client must be able to read that path.
- `url`: Reuses the Runtime HTTP listener and copies local files into temporary downloadable resources. The URL uses `file_send_host` and the **currently active listening port**, not a new `api.port` that has not yet taken effect via restart. Requires `[api].enabled = true` and reachability from the protocol client; the default `127.0.0.1` refers to the protocol client's own loopback address, so across containers you should specify a reachable Bot host or domain and configure a reachable `[api].host`.
- `stream`: Uploads in 64 KiB chunks via the NapCat `upload_file_stream` extension and sends using the protocol-side path once verified. Raises an explicit error if unsupported by the protocol client, requiring manual selection of another mode. Zero-byte files are not supported in this mode.

These options only affect Bot local files; existing HTTP/HTTPS URLs, Base64 payloads, and protocol-side resource IDs remain unchanged, and display filenames, attachment UIDs, and history sources are preserved. Legacy configs without the new fields and without an env override continue using `local` to preserve existing send behavior; `url` and `stream` require explicit selection. Do not assume all OneBot implementations or Lagrange.Core support NapCat extensions.

`uv run deploy up` explicitly configures `file_send_mode = "stream"` for its bundled NapCat in both `container` and `host` modes, so neither `file_send_host` nor a shared send directory is needed. `local` in the table above remains the default for general and legacy configs.

Stream local file deliveries are serialized within the same Bot, while plain text does not wait on the upload lock. Stream/URL file preparation, sending, and fallback to a file segment after explicit failure share an 8-minute budget excluding queue wait time; temporary resources are retained for 16 minutes. URL copies remain downloadable even if the source file is deleted or the mode changes; expired tokens reject new requests while allowing in-progress downloads to complete. File preparation failures never trigger file-segment fallback or mark delivery as sent; automatic retransmission is forbidden when delivery outcome is uncertain after dispatch. The system never automatically switches modes, retries uploads automatically, or starts Runtime automatically.

Transport uses chunked IO; existing attachment registration and NapCat's chunk reassembly may still read entire files, so fixed memory usage across the whole pipeline is not guaranteed. See [Three-Mode Deployment Requirements](deployment.md#napcat--lagrangecore-deployment-requirements), [Self-Hosted Services Overview](deployment.md#4-self-hosted-companion-services-overview), and [Temporary File Endpoint](openapi.md#onebot-temporary-file-download).

---

### 4.4 `[models]` Model Configuration Overview

### 4.4.1 Common Fields for Generative Models

| Field | Description |
|---|---|
| `api_url` | Provider base URL; OpenAI-compatible endpoints are typically `.../v1`, while native Anthropic endpoints can be the site root or `.../v1` |
| `api_key` | API Key |
| `model_name` | Model name |
| `max_tokens` | Max output tokens; in OpenAI mode, `0` or negative omits the limit field; Anthropic Messages requires a positive integer |
| `context_window_tokens` | Model context window limit (tokens), used for `/summary` chunking and prompt budgeting; parser defaults to `8192` and must be set according to upstream model capacity |
| `queue_interval_seconds` | Request queue dispatch interval (seconds) for this model; `<=0` is event-driven (dispatches immediately on arrival with no idle polling); `>0` scans at the specified interval |
| `use_proxy` | Whether requests for this model use the proxy configured in `[proxy]`; defaults to `false`, configured independently per model type |
| `api_mode` | `openai.chat_completions`, `openai.responses`, or `anthropic.messages`; legacy `chat_completions` / `responses` still work with a warning |
| `reasoning_enabled` | Whether to send the effort parameter corresponding to the current API mode |
| `reasoning_effort` | Custom effort string; `adaptive` is sent verbatim, and other values are neither enum-restricted nor case-rewritten |
| `thinking_param_enabled` | Whether to send the top-level `thinking` parameter auto-generated from `thinking_enabled`; defaults to `true`, without affecting effort or an explicit `thinking` passed by the caller |
| `thinking_enabled` | Whether to enable the legacy `thinking` parameter |
| `thinking_budget_tokens` | Thinking budget |
| `thinking_include_budget` | Whether to send manual `budget_tokens`; when disabled under `anthropic.messages`, uses adaptive thinking |
| `thinking_tool_call_compat` | Whether to retain compatible human-readable `reasoning_content` in local history; defaults to `true` |
| `reasoning_content_replay` | Whether to replay reasoning carriers verbatim upstream; covers Chat compatibility fields, Responses reasoning items / encrypted content, and Anthropic thinking / redacted blocks; defaults to `true` |
| `system_prompt_as_user` | Whether to merge and inject all `system`/`developer` messages into the first `user` message (`openai.chat_completions` only); defaults to `false` |
| `responses_tool_choice_compat` | `tool_choice` compatibility toggle under `responses`: recommended only when requests still return 500 with it off and you suspect the upstream does not support object-style `tool_choice`; when enabled, downgrades to string `"required"`; defaults to `false` |
| `responses_force_stateless_replay` | Forced multi-turn stateless fallback under `responses`: when enabled, multi-turn tool calls always skip `previous_response_id` and replay the full message list; defaults to `false` |
| `prompt_cache_enabled` | Whether to auto-generate a stable `prompt_cache_key` in OpenAI modes; not sent in Anthropic mode; defaults to `true` |
| `request_params` | Extra request body parameters (passed through to the model API; reserved fields are ignored) |

When the normal group-chat queue grows too long, only outer requests that have not yet been dispatched are pruned; LLM sub-requests and retries awaited by already-started AI calls preserve their original relative order so callers do not wait until timeout due to pruning.

Before a new LLM sub-request for normal group chat is enqueued, the current pending LLM count for that model is checked; when it reaches `[core].group_llm_queue_max_pending`, a readable `QueueFull` error is returned and logged, and the caller cleans up that request's waiting state without pruning already accepted requests. Normal auto-replies may end after limited retries without sending a reply. This limit does not apply to other priority lanes or other models; retries of already accepted tasks can still be re-inserted, and lowering the limit does not clear existing tasks. It is an admission queue limit for new requests, not a total concurrency or memory cap: in-flight calls are not counted, and retries may temporarily push pending counts above the configured value.

API mode details:
- `api_mode="openai.chat_completions"`: Uses `AsyncOpenAI.chat.completions.create(...)`
  - Sends `max_tokens` when `max_tokens > 0`; omits when `0` or negative
  - Sends top-level `thinking` (commonly used by compatible APIs) when `thinking_enabled=true` and `thinking_param_enabled=true`
  - Sends top-level `reasoning_effort="..."` when `reasoning_enabled=true`
  - When replay is enabled, prioritizes restoring raw response fields: `reasoning_content`, `reasoning_details`, `reasoning`, `encrypted_content`, `thinking`; OpenRouter's `reasoning_details` array, signatures, and ciphertext preserve their original order and values
  - Falls back to human-readable `reasoning_content` only when legacy history lacks raw carriers
- `api_mode="openai.responses"`: Uses `AsyncOpenAI.responses.create(...)`
  - Maps `max_tokens > 0` to `max_output_tokens`; omits when `0` or negative
  - Sends top-level `thinking` (used by compatible APIs) when `thinking_enabled=true` and `thinking_param_enabled=true`
  - Sends `reasoning.effort` when `reasoning_enabled=true`; other keys in `request_params.reasoning` such as `summary` are preserved and merged with effort
  - If `request_params` includes `response_format` / `verbosity`, they are automatically mapped to `text.format` / `text.verbosity`
  - Uses the official object format by default: `{"type":"function","name":"..."}`
  - When `responses_tool_choice_compat=true`, downgrades targeted function `tool_choice` to string `"required"` and keeps only the target tool for compatibility with incomplete proxies
  - Uses `previous_response_id + function_call_output` incremental continuation by default, resending current `instructions` on each turn
  - When `responses_force_stateless_replay=true`, skips `previous_response_id` and replays raw `output` items in historical order; automatically requests and replays `reasoning.encrypted_content` when reasoning replay is enabled
  - SDK-expanded `function_call.id=null` / `namespace=null` are stripped selectively only on function call replay items; real `fc_*` IDs, non-null namespaces, and other explicit nulls are not globally stripped
  - Responses tool continuation follows OpenAI's standard field semantics: tool results link to the prior tool call via `function_call_output.call_id`; if `function_call.id` is present, it must be the model-generated output item ID (usually `fc_*`), never a `call_*` ID mistakenly placed in `id`
  - Only try enabling these compatibility switches if requests still return 500 with them off
  - `new-api v0.11.4-alpha.3` is currently known to exhibit this compatibility issue
- `api_mode="anthropic.messages"`: Uses `AsyncAnthropic.messages.create(...)` / `messages.stream(...)`
  - The official Messages API defines `max_tokens` as required; runtime requires a positive integer and sends it verbatim, failing before the request is sent if `0` or negative
  - Automatically converts top-level `system`, images, function tools, and `tool_use` / `tool_result` without hand-rolled HTTP requests
  - Sends `thinking={type="enabled", budget_tokens=...}` when `thinking_enabled=true`, `thinking_param_enabled=true`, and `thinking_include_budget=true`; budget must be `>=1024` and strictly less than the current `max_tokens`
  - Sends `thinking={type="adaptive"}` when `thinking_enabled=true`, `thinking_param_enabled=true`, and `thinking_include_budget=false`
  - Sends `output_config.effort` when `reasoning_enabled=true`, passing `reasoning_effort` verbatim; other `output_config` keys are preserved
  - When replay is enabled, sends complete `thinking` / `redacted_thinking` / `text` / `tool_use` blocks in original order; when disabled, only strips thinking and redacted blocks
  - Forcing a specific tool is unsupported while Anthropic thinking is enabled; forced `tool_choice` is downgraded to `auto`

Prompt caching notes:
- Under `openai.chat_completions` / `openai.responses`, when `prompt_cache_enabled=true` and `prompt_cache_key` is not explicitly set, runtime automatically generates a stable key from "model name + call_type + session scope".
- `anthropic.messages` does not send OpenAI's `prompt_cache_key`; to use Anthropic prompt caching, configure the official `cache_control` via `request_params.cache_control`.
- This key only improves routing stability and does not alter prompt contents.
- To maximize cache hit rates, keep static content earlier in the prompt and frequently changing content later.

`request_params` notes:
- Suitable for provider-specific request body fields such as `metadata`, `temperature`, or compatible gateway extension parameters.
- `reasoning_effort` and `thinking` are controlled by dedicated config fields, and same-named reserved fields in `request_params` cannot override them; compatible Chat's `reasoning` object, additional keys like `reasoning.summary` in Responses, and other `output_config` keys in Anthropic are explicit merge exceptions where dedicated effort settings take precedence.
- `thinking_param_enabled=false` only suppresses auto-generation from `thinking_enabled`. Any `thinking` explicitly passed by code callers via per-request parameters is still sent; `reasoning_enabled` / `reasoning_effort` are completely independent and unaffected by this switch.
- Message summary chunking reads `[models.summary].context_window_tokens` (falling back to `[models.agent]` if unconfigured); hardcoded windows or `context_length`-style fields inside `request_params` are no longer used.

#### Thinking Chain Continuation Migration Notes

Earlier docs described `thinking_tool_call_compat=true` as "sending `reasoning_content` back upstream". The current implementation splits this into two independent switches:

| Switch | Effect |
|------|------|
| `thinking_tool_call_compat=true` (default) | Retains compatible human-readable `reasoning_content` in local history for logging and legacy history fallback |
| `reasoning_content_replay=true` (default) | Prioritizes replaying all native reasoning structures in active history verbatim; falls back to `reasoning_content` only when legacy history lacks raw structures |

**Upgrade recommendations**:
- If you do not want to send any plaintext, summary, signature, or encrypted reasoning material upstream, explicitly set `reasoning_content_replay = false` in the corresponding model section.
- Compatible endpoints such as MiMo / DeepSeek normally use `api_mode = "openai.chat_completions"`; only enable `responses_force_stateless_replay` on Responses-compatible gateways when stateful continuation is unavailable.

Legacy compatibility field:
- `models.<x>.deepseek_new_cot_support`
  - When enabled: equivalent to default `thinking_include_budget=false` + `thinking_tool_call_compat=true`
  - Explicit new fields take precedence when set.

Request/response normalization across the three SDKs, native CoT carrier replay, Responses stateful continuation, and text tool-call fallback parsing are all documented in [Model API & Compatibility Layer](model-compatibility.md).

### 4.4.2 `[models.chat]` Main Chat Model

Defaults:
- `max_tokens=8192`
- `queue_interval_seconds=1.0` (`<=0` for event-driven immediate dispatch; `>0` for interval scanning)
- `api_mode="openai.chat_completions"`
- `reasoning_enabled=false`
- `reasoning_effort="medium"`
- `thinking_param_enabled=true`
- `thinking_budget_tokens=20000`
- `thinking_tool_call_compat=true`
- `reasoning_content_replay=true`
- `responses_tool_choice_compat=false`
- `responses_force_stateless_replay=false`
- `use_proxy=false`

Notes:
- If the upstream only provides `/v1/responses`, switch `api_mode` to `openai.responses`.
- `[models.chat.request_params]` can hold `temperature`, `response_format`, `verbosity`, compatible gateway `reasoning` objects, or other custom fields.

### 4.4.3 `[models.vision]` Vision Model

Defaults:
- `queue_interval_seconds=1.0` (`<=0` for event-driven immediate dispatch; `>0` for interval scanning)
- `api_mode="openai.chat_completions"`
- `reasoning_enabled=false`
- `reasoning_effort="medium"`
- `thinking_param_enabled=true`
- `thinking_budget_tokens=20000`
- `thinking_tool_call_compat=true`
- `reasoning_content_replay=true`
- `responses_tool_choice_compat=false`
- `responses_force_stateless_replay=false`
- `use_proxy=false`

The in-process cache for media analysis is keyed by full media source, media type, and extra instructions; identical inputs reuse results, while long paths or data URLs sharing a common prefix will not collide or mix up analysis results.

### 4.4.4 `[models.security]` Security Model

Fields:
- Additional switch: `enabled=true`
- Defaults: `max_tokens=100`, `queue_interval_seconds=1.0` (`<=0` for event-driven immediate dispatch; `>0` for interval scanning), `api_mode="openai.chat_completions"`, `reasoning_enabled=false`, `reasoning_effort="medium"`, `thinking_param_enabled=true`, `thinking_budget_tokens=0`, `thinking_tool_call_compat=true`, `reasoning_content_replay=true`, `responses_tool_choice_compat=false`, `responses_force_stateless_replay=false`, `use_proxy=false`

Key fallback behavior:
- If any of `api_url/api_key/model_name` is missing, automatically falls back to the chat model (with a warning).
- Fallback inherits chat's `api_mode`, `reasoning_*`, `thinking_param_enabled`, `responses_tool_choice_compat`, `responses_force_stateless_replay`, and `request_params`; remaining legacy `thinking_*` keep security model's own defaults; `use_proxy` still only reads `[models.security]`'s own config, defaulting to `false`.
- Injection detection, Naga moderation, and injection replies retry on retryable HTTP errors (429 / 5xx) according to `[core].ai_request_max_retries`; if injection detection still fails after retries are exhausted, it is treated as injection detected.

### 4.4.5 `[models.naga]` Naga Moderation Model

Purpose:
- Used solely for message moderation prior to `POST /api/v1/naga/messages/send`.

Defaults:
- `max_tokens=160`
- `queue_interval_seconds=1.0` (`<=0` for event-driven immediate dispatch; `>0` for interval scanning)
- `api_mode="openai.chat_completions"`
- `reasoning_enabled=false`
- `reasoning_effort="medium"`
- `thinking_param_enabled=true`
- `thinking_enabled=false`
- `thinking_budget_tokens=0`
- `thinking_include_budget=true`
- `thinking_tool_call_compat=true`
- `reasoning_content_replay=true`
- `responses_tool_choice_compat=false`
- `responses_force_stateless_replay=false`
- `use_proxy=false`

Key fallback behavior:
- If the entire section is missing or any of `api_url/api_key/model_name` is missing: falls back completely to `models.security` and inherits its request parameters; `use_proxy` still only reads `[models.naga]`'s own config, defaulting to `false`.

### 4.4.6 `[models.agent]` Agent Execution Model

Defaults:
- `max_tokens=4096`
- `queue_interval_seconds=1.0` (`<=0` for event-driven immediate dispatch; `>0` for interval scanning)
- `api_mode="openai.chat_completions"`
- `reasoning_enabled=false`
- `reasoning_effort="medium"`
- `thinking_param_enabled=true`
- `thinking_tool_call_compat=true`
- `reasoning_content_replay=true`
- `responses_tool_choice_compat=false`
- `responses_force_stateless_replay=false`
- `use_proxy=false`

### 4.4.7 `[models.historian]` Historian Model

- Used for background cognitive memory rewriting.
- If the entire section is missing or empty: falls back completely to `models.agent`.
- If partial fields are missing: inherits field-by-field from agent config, including `api_mode`, `reasoning_*`, `thinking_*`, `responses_tool_choice_compat`, `responses_force_stateless_replay`, and `request_params`.
- `thinking_param_enabled` inherits from agent by default, and can be independently overridden in the historian section or via `HISTORIAN_MODEL_THINKING_PARAM_ENABLED`.
- `use_proxy` does not inherit from agent; when `[models.historian]` is present and unconfigured, it still defaults to `false`.
- `queue_interval_seconds<=0` triggers event-driven immediate dispatch with no idle scanning; `>0` scans at intervals.

#### `[models.summary]` Message Summary Model

- Used by `/summary`, `/sum`, and internal `SummaryService`; `summary_agent` inside main AI conversations still uses `[models.agent]`.
- If the entire section is missing or empty: falls back completely to `models.agent`.
- If partial fields are missing: inherits field-by-field from agent config, including `api_mode`, `reasoning_*`, `thinking_*`, `responses_tool_choice_compat`, `responses_force_stateless_replay`, and `request_params`.
- `thinking_param_enabled` inherits from agent by default, and can be independently overridden in the summary section or via `SUMMARY_MODEL_THINKING_PARAM_ENABLED`.
- `use_proxy` does not inherit from agent; when `[models.summary]` is present and unconfigured, it still defaults to `false`.

#### `[models.reply_judge]` Primary Reply-Judge Model

- Optional model override for reply judging (used with `[reply_judge]`). Supports full `ChatModelConfig`-level parameters (including `request_params`) and `[models.reply_judge.pool]` model pools.
- Fallback chain: falls back completely to `[models.agent]` (including `use_proxy` and `request_params`) when the section is absent and no `REPLY_JUDGE_MODEL_*` environment override is set.
- When the section or any `REPLY_JUDGE_MODEL_*` override is present, unspecified fields (including `use_proxy`) inherit from `[models.agent]` (and `request_params` merges on top of fallback); operators must explicitly set `use_proxy = false` to disable an inherited proxy.
- `config.toml.example` defaults match the shared generation fields (`max_tokens=4096`, `context_window_tokens=32768`, `queue_interval_seconds=1.0`, `api_mode="openai.chat_completions"`, `thinking_enabled=false`, `thinking_budget_tokens=0`, `reasoning_enabled=false`, `reasoning_effort="medium"`, `thinking_param_enabled=true`, `thinking_include_budget=true`, `thinking_tool_call_compat=true`, `reasoning_content_replay=true`, `system_prompt_as_user=false`, `responses_tool_choice_compat=false`, `responses_force_stateless_replay=false`, `prompt_cache_enabled=true`, `stream_enabled=false`, `use_proxy=false`).
- Environment variable prefix: `REPLY_JUDGE_MODEL_*` (all 21 common generation-model fields).

#### `[[models.reply_judge.reviewers]]` Reviewer List

- Optional array of tables for configuring multiple heterogeneous judges or per-group judge panels (matching the `models.pool` experience).
- Each entry supports full `ChatModelConfig`-level parameters (including `request_params`, `pool`, and `use_proxy` inheritance); unspecified fields inherit from `[models.reply_judge]`.
- Added fields: `name` (optional label), `group_ids` (optional; empty = generic reviewer, listed group IDs = used only for those groups), and `count` (optional positive integer; blank/omitted = unset).
- **Per-group resolution order (highest to lowest)**:
  1. Reviewers whose `group_ids` match the current group → use only that group's reviewers;
  2. Otherwise, generic reviewers with empty `group_ids` → use the generic reviewers;
  3. Otherwise → use the group's primary judge (`[[models.reply_judge.group_models]]`, then `[models.reply_judge]`).
- **Slot allocation and `count` validation**:
  - Configure 1 reviewer entry to invoke the same model `reviewer_count` times concurrently per batch.
  - Configure multiple reviewer entries without `count` to cycle across entries until `reviewer_count` slots are filled.
  - Generic reviewers and each group's dedicated reviewers are validated independently: if any entry in a scope sets `count`, the sum for that scope (omitted counts as `1`) must strictly equal `[reply_judge].reviewer_count`, or config loading, hot reload, and WebUI saves are rejected.

> Use `[[models.reply_judge.reviewers]]` for heterogeneous judge models. The legacy `[models.reply_judge_secondary]` section has been removed from templates and docs; the parser still accepts it with a deprecation warning.

#### `[models.silent_memory]` Silent Memory Extraction Model

- Optional model override for background silent memory extraction triggered via the dedicated `__silent_memory__` queue when reply judging reaches the silence threshold. Supports full `ChatModelConfig`-level parameters (including `request_params`) and `[models.silent_memory.pool]` model pools.
- Fallback chain: falls back to `[models.agent]` when the section is absent and no `SILENT_MEMORY_MODEL_*` environment override is set.
- When overridden, unspecified fields (including `use_proxy`) inherit from `[models.agent]` (`request_params` merges); set `use_proxy = false` explicitly to disable an inherited proxy.
- When `[reply_judge].silent_memory_queue_interval_seconds` is unset, the `__silent_memory__` queue falls back to `models.silent_memory.queue_interval_seconds`.
- Environment variable prefix: `SILENT_MEMORY_MODEL_*` (all 21 common generation-model fields).

#### `[models.message_polish]` Outbound Message Persona-Polish Model

- Optional model override for outbound message persona polishing (used with `[message_polish]` via the dedicated `__message_polish__` queue). Supports full `ChatModelConfig`-level parameters (including `request_params`) and `[models.message_polish.pool]` model pools.
- Fallback chain: falls back to `[models.chat]` (converted via `chat_to_agent_model_config`) when the section is absent and no `MESSAGE_POLISH_MODEL_*` environment override is set.
- When overridden, unspecified fields (including `use_proxy`) inherit from `[models.chat]` (`request_params` merges); set `use_proxy = false` explicitly to disable an inherited proxy.
- When `[message_polish].queue_interval_seconds` is unset, the `__message_polish__` queue falls back to `models.message_polish.queue_interval_seconds`.
- Environment variable prefix: `MESSAGE_POLISH_MODEL_*` (all 21 common generation-model fields).

### 4.4.8 `[models.search]` Web Search Model

Purpose:
- Used exclusively by the `ai_search` sub-tool inside `web_agent` (requires a model that supports web search).
- When calling this model, the tool injects a dedicated system prompt: using the server's current time as the baseline for "today / latest / recent", requiring searching first, issuing multiple search queries or multiple search tools, prohibiting fabrication, and citing sources in the output.

Defaults:
- `max_tokens=8192`
- `queue_interval_seconds=1.0` (`<=0` for event-driven immediate dispatch; `>0` for interval scanning)
- `api_mode="openai.chat_completions"`
- `reasoning_enabled=false`
- `reasoning_effort="medium"`
- `thinking_param_enabled=true`
- `thinking_enabled=false`
- `thinking_budget_tokens=20000`
- `thinking_include_budget=true`
- `thinking_tool_call_compat=true`
- `reasoning_content_replay=true`
- `responses_tool_choice_compat=false`
- `responses_force_stateless_replay=false`
- `use_proxy=false`

Notes:
- Like other generative models, `[models.search]` supports all three `api_mode` options and full thinking/reasoning/replay configuration.
- Reserved-field rules for `[models.search.request_params]` are determined by the selected `api_mode`.

### 4.4.9 Model Pools

Related sections:
- `[models.chat.pool]` / `[[models.chat.pool.models]]`
- `[models.agent.pool]` / `[[models.agent.pool.models]]`
- `[models.reply_judge.pool]` / `[[models.reply_judge.pool.models]]` (and `pool` inside `[[models.reply_judge.reviewers]]`)
- `[models.silent_memory.pool]` / `[[models.silent_memory.pool.models]]`
- `[models.message_polish.pool]` / `[[models.message_polish.pool.models]]`

Fields:

| Field | Default | Description |
|---|---:|---|
| `enabled` | `false` | Toggle for this pool |
| `strategy` | `"default"` | `default` / `round_robin` / `random` |
| `models` | `[]` | List of models in the pool |

Supported fields per `models` entry:
- `model_name` (required)
- `api_url` / `api_key` / `max_tokens` / `queue_interval_seconds`
- `api_mode` / `reasoning_enabled` / `reasoning_effort` / `reasoning_content_replay`
- `thinking_*` (including `thinking_param_enabled`) / `system_prompt_as_user` / `responses_tool_choice_compat` / `responses_force_stateless_replay`
- `prompt_cache_enabled` / `stream_enabled` / `request_params`
- Optional fields above inherit from the primary model when omitted
- `use_proxy` is an independent per-entry switch defaulting to `false`; it does not inherit from the primary model and has no pool-level master switch
- `queue_interval_seconds<=0` enables event-driven immediate dispatch; `>0` scans at intervals.

`request_params` inheritance rules:
- `request_params` in `[[models.<key>.pool.models]]`, `[[models.<kind>.group_models]]`, and `[[models.<kind>.private_models]]` are shallow-merged by top-level keys with the primary model.
- Same-named keys are overridden by the override/pool entry; nested objects are replaced whole without deep merging.

Activation conditions (all must be satisfied to enable a pool):
1. `features.pool_enabled=true`
2. The corresponding pool has `enabled=true`
3. The pool list is non-empty

<a id="4410-per-group-full-parameter-model-overrides-modelskindgroup_models"></a>

#### 4.4.9.1 Per-Group Full-Parameter Model Overrides (`[[models.<kind>.group_models]]`)

Supported across all 11 chat/generation/judging models: `chat`, `vision`, `security`, `naga`, `agent`, `historian`, `summary`, `reply_judge`, `silent_memory`, `message_polish`, and `search` (`embedding`, `rerank`, `image_gen`, and `image_edit` remain global).

- **Full parameter set**: Each `[[models.<kind>.group_models]]` entry accepts `group_ids = [...]` plus all 22 LLM parameters (`api_url`, `api_key`, `model_name`, `max_tokens`, `context_window_tokens`, `queue_interval_seconds`, `api_mode`, `thinking_*`, `reasoning_*`, `responses_*`, `prompt_cache_enabled`, `stream_enabled`, `use_proxy`, `request_params`); unset fields inherit from the primary model.
- **Priority and fallback**:
  - When a group matches `group_models`, the group override takes precedence over the default pool;
  - Non-matching groups fall back to the primary model (pool-off behavior is completely unaffected);
  - Duplicate `group_id`s across entries of the same model, or missing/non-positive/invalid `group_ids` (including booleans and non-integers), are rejected immediately on load, hot reload, and WebUI saves (`POST /api/patch` & `POST /api/config`);
  - Child models that explicitly configure their own model identity (`model_name`/`api_url`/`api_key`) do not inherit the parent model's `group_models`; vision media analysis caching is scoped to the resolved model configuration.
- **Example**:

```toml
[[models.chat.group_models]]
group_ids = [123456, 234567]
model_name = "claude-sonnet-4"
api_url = "https://api.example.com/v1"
api_key = "sk-vip"
max_tokens = 8192
```

#### 4.4.9.2 Per-Private-Chat Full-Parameter Model Overrides (`[[models.<kind>.private_models]]`)

Configured separately from `group_models` and supported across the **9 LLM models** that have private-chat runtime paths: `chat`, `vision`, `security`, `naga`, `agent`, `historian`, `summary`, `message_polish`, and `search` (group-only `reply_judge` and `silent_memory`, as well as global `embedding`, `rerank`, `image_gen`, and `image_edit`, do not expose `private_models`).

- **Full parameter set**: Each `[[models.<kind>.private_models]]` entry sets `private_ids = [...]` plus all 22 LLM parameters; unset fields inherit from the primary model.
- **Priority and isolation**:
  - When a private chat matches `private_models`, the override always takes **highest precedence** (bypassing default pool rotation and `/compare` + `选X` personal preferences);
  - Group chats strictly match `group_models` by `group_id` and never fall back to `private_models` via `sender_id`; the same numeric ID may appear in both `group_ids` and `private_ids` without conflict;
  - WeChat private chats match by their bound logical QQ ID; WebChat (virtual `user_id = 42`) also matches when `private_ids = [42]` is explicitly configured;
  - For dual-channel Naga moderation (`mode = "both"`), resolution follows `group_models(group_id)` → `private_models(qq_id)` → default `[models.naga]`;
  - Duplicate `private_id`s across entries of the same model, or missing/non-positive/invalid `private_ids` (including booleans and non-integers), are rejected immediately on load, hot reload, and WebUI saves;
  - The injected `【当前运行环境配置】` prompt block (chat, vision, agent, security, and search model names plus thinking/reasoning status) reflects the active session's resolved effective model configs in real time.
- **Example**:

```toml
[[models.chat.private_models]]
private_ids = [10001, 10002]
model_name = "gpt-5"
api_url = "https://api.example.com/v1"
api_key = "sk-private"
max_tokens = 16384
thinking_enabled = true
```

### 4.4.10 `[models.embedding]` Embedding Model

`[models.embedding]` is the shared **default** embedding config across all features, and the only embedding table required.

| Field | Default | Description |
|---|---:|---|
| `api_url` | `""` | Embedding API URL |
| `api_key` | `""` | API Key |
| `model_name` | `""` | Model name |
| `use_proxy` | `false` | Whether to use the proxy configured in `[proxy]` |
| `queue_interval_seconds` | `0.0` | Dispatch interval; `<=0` dispatches immediately on arrival, `>0` sets interval between dispatches |
| `dimensions` | `0` | Vector dimensions; `0`/empty treated as `None` (model default) |
| `query_instruction` | `""` | Query prefix; leading/trailing whitespace preserved verbatim and concatenated directly with query text |
| `document_instruction` | `""` | Document prefix; leading/trailing whitespace preserved verbatim and concatenated directly with document text |
| `request_params` | `{}` | Extra request body parameters; reserved fields such as `model`/`input`/`dimensions` are ignored |

<a id="44101-modelsembeddingfeaturesname-per-feature-overrides"></a>

#### 4.4.10.1 `[models.embedding.features.<name>]` Per-Feature Overrides

Feature names supporting per-feature overrides: `knowledge` (knowledge base), `cognitive` (cognitive memory), `memes` (meme library).
Each feature can choose to inherit the default configuration completely or override field by field:

```toml
[models.embedding.features.cognitive]
use_default = false          # Configure individually
model_name = "qwen3-embedding-4b"
dimensions = 2560
queue_interval_seconds = 1.0
query_instruction = "Instruct: 检索相关记忆\nQuery: "
document_instruction = "passage: "
```

| Field | Sentinel Value (= Inherit Default) | Description |
|---|---:|---|
| `use_default` | `true` | When `true`, all other fields in this table are ignored |
| `api_url` / `api_key` / `model_name` | `""` | Override connection and model name |
| `use_proxy` | `"inherit"` | Also accepts `"default"`; `true`/`false` overrides the default |
| `context_window_tokens` | `<=0` | Override context window limit |
| `queue_interval_seconds` | `<0` | `0` means dispatch immediately on request arrival |
| `dimensions` | `<0` | `0` means use the model's default dimensions |
| `query_instruction` / `document_instruction` | `""` | Override instruction prefix; empty **or whitespace-only** strings mean inherit. Instructions are concatenated directly with text so leading/trailing whitespace is significant; override tables cannot express "explicitly clear"—if you need "prefix by default, none for one feature", leave the default prefix empty and configure it only on features that need it |
| `[.request_params]` | Empty table | Merged by key on top of default `request_params`, with this table winning on key collisions |

Semantics:

- Fields omitted from this table, as well as fields set to their sentinel value, continue inheriting from `[models.embedding]`;
- **Three-state distinction for `dimensions`**: `-1` (or omitted default) = inherit `dimensions` from the default table; `0` = omit dimensions parameter and use the model's native default; `>0` = explicitly specify dimensions. Inheriting and "using model default" are distinct: when the default table specifies a concrete dimension (e.g. `2560`), setting `0` in an override table yields the model's native default rather than the default table's value; ChromaDB locks dimensionality on first write, so changing dimensions requires running the re-embedding script;
- Features whose effective configuration (including instruction prefixes) is identical share the same Embedder and dispatch queue; if any field differs, that feature gets an independent Embedder and queue, while the reranker is shared across all features;
- Misspelled or unknown feature names are ignored with a warning log, and that feature falls back to the default configuration;
- Embedding configuration (including `features` sub-tables) and `[models.rerank]` are both constructed at startup; hot reload only logs "restart required" and does not mutate running instances.

### 4.4.11 `[models.rerank]` Rerank Model

| Field | Default | Description |
|---|---:|---|
| `api_url` | `""` | Rerank API URL |
| `api_key` | `""` | API Key |
| `model_name` | `""` | Model name |
| `use_proxy` | `false` | Whether to use the proxy configured in `[proxy]` |
| `queue_interval_seconds` | `0.0` | `<=0` dispatches immediately on request arrival; `>0` sets interval between dispatches |
| `query_instruction` | `""` | Query prefix |
| `request_params` | `{}` | Extra request body parameters; reserved fields such as `model`/`query`/`documents`/`top_n` are ignored |

### 4.4.12 `[models.image_gen]` / `[models.image_edit]` Image Generation Models

| Field | Default | Description |
|---|---:|---|
| `api_url` | `""` | OpenAI-compatible image generation API URL |
| `api_key` | `""` | API Key |
| `model_name` | `""` | Model name |
| `use_proxy` | `false` | Whether requests for this model use the proxy configured in `[proxy]` |
| `context_window_tokens` | `0` | Reserved field; `0` means not counted in text context budgets |
| `request_params` | `{}` | Extra request body parameters |

Notes:
- `[models.image_gen].use_proxy` controls OpenAI-compatible image generation requests.
- `[models.image_edit].use_proxy` controls reference-image generation/edit requests.
- `[image_gen].use_proxy` controls non-model providers (such as Xingzhige) and the image download pipeline; the three do not inherit from each other.
- Image generation responses **automatically detect** `http(s) url` / data URL / raw base64 inside `url` / `b64_json` / `base64` from the payload, regardless of `request_params.response_format` or tool arguments; the latter only express **request** preference. Base64 decoding validates the alphabet and common image magic bytes to avoid mistaking error text for an image.

`request_params` notes:
- Applies only to **request body** fields, not client options such as `api_key`, `base_url`, `timeout`, or `extra_headers`.
- The **runtime-reserved fields** listed below for each mode are derived from formal parameters or dedicated settings; same-named values in `request_params` are ignored and cannot override the final request body. Only unlisted fields are passed through, except for explicitly documented merge fields.
- `openai.chat_completions` runtime-reserved fields: `model`, `messages`, `max_tokens`, `tools`, `tool_choice`, `stream`, `stream_options`, `thinking`, `reasoning_effort`, `output_config`. `request_params.reasoning` is a passthrough exception for compatible gateways; dedicated `max_tokens` is sent only when positive and omitted otherwise.
- `openai.responses` runtime-reserved fields: `model`, `input`, `instructions`, `max_output_tokens`, `tools`, `tool_choice`, `previous_response_id`, `stream`, `stream_options`, `thinking`, `reasoning_effort`, `output_config`. `request_params.reasoning` is a merge exception whose extra keys like `summary` are retained while dedicated effort overrides `effort`; dedicated `max_tokens` maps to `max_output_tokens` only when positive and is omitted otherwise. History `output` items are maintained by runtime—do not manually overwrite `function_call.id` / `call_id`.
- `anthropic.messages` runtime-reserved fields: `model`, `messages`, `system`, `max_tokens`, `tools`, `tool_choice`, `stream`, `thinking`, `reasoning`, `reasoning_effort`, `prompt_cache_key`. `request_params.output_config` is a merge exception where other keys are retained while dedicated effort overrides `effort`; `max_tokens` must be a positive integer and is sent verbatim.
- When `stream_enabled` is enabled with `openai.chat_completions`, runtime automatically sends `stream_options.include_usage=true`; Responses and Anthropic each use their respective SDK streaming APIs and aggregate the final response.
- Streaming requests only fall back to non-streaming on explicit streaming-parameter incompatibility errors or unimplemented SDK methods; auth, rate-limit, network, timeout, parsing, or code exceptions surface directly for easier root-cause diagnosis.
- Embedding reserved fields: `model`, `input`, `dimensions`.
- Rerank reserved fields: `model`, `query`, `documents`, `top_n`, `return_documents`.

---

### 4.5 `[knowledge]` Local Knowledge Base

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `enabled` | `false` | Whether to enable the knowledge base | Requires complete embedding config when enabled |
| `base_dir` | `"knowledge"` | Knowledge base root directory | |
| `auto_scan` | `false` | Whether to periodically scan for file changes | |
| `auto_embed` | `false` | Whether to automatically run embedding | |
| `scan_interval` | `60.0` | Scan interval (seconds) | `<=0` falls back to `60.0` |
| `embed_batch_size` | `64` | Batch size | `<=0` falls back to `64` |
| `chunk_size` | `10` | Chunk window size (by lines) | `<=0` falls back to `10` |
| `chunk_overlap` | `2` | Overlapping lines between adjacent chunks | `<0` falls back to `0` |
| `default_top_k` | `5` | Retrieval count | `<=0` falls back to `5` |
| `enable_rerank` | `false` | Whether to enable two-stage reranking | Automatic constraints below |
| `rerank_top_k` | `3` | Number of results returned after reranking | `<=0` falls back to `3` |

Rerank constraints:
- `rerank_top_k` must be `< default_top_k`.
- If not satisfied, automatically falls back to `default_top_k - 1`.
- If `default_top_k <= 1`, rerank is automatically disabled.

Auto-scan behavior:
- `auto_scan=true` and `auto_embed=true`: continuous periodic scanning.
- `auto_scan=false` and `auto_embed=true`: performs one initial scan at startup only.
- `auto_embed=false`: manual trigger only.

---

### 4.6 `[logging]` Logging

| Field | Default | Description |
|---|---:|---|
| `level` | `"INFO"` | Log level (DEBUG/INFO/WARNING/ERROR) |
| `file_path` | `"logs/bot.log"` | Log file path |
| `max_size_mb` | `10` | Per-file rotation size (MB) |
| `backup_count` | `5` | Number of rotated backups retained |
| `tty_enabled` | `false` | Whether to output to terminal |
| `log_thinking` | `true` | Whether to log thinking chains |

Notes:
- `max_size_mb` is converted to bytes at runtime.
- Changes to `logging.level/file_path/max_size_mb/backup_count/tty_enabled` require a restart.
- `log_thinking` supports hot reload (read dynamically per request).

---

### 4.7 `[tools]` Tool Schema Compatibility Configuration

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `dot_delimiter` | `"-_-"` | Separator replacing `.` in tool names | Only `[a-zA-Z0-9_-]` allowed and must not contain `.`; invalid values fall back to default |
| `description_truncate_enabled` | `false` | Whether to truncate tool descriptions by length | |
| `description_max_len` | `1024` | Max length of tool descriptions | Internally defaults to 1024 when `<=0` |
| `sanitize_verbose` | `false` | Log detailed tool sanitization output | |
| `description_preview_len` | `160` | Preview length in logs | Internally defaults to 160 when `<=0` |

Note: Description sanitization (control characters, whitespace normalization, etc.) is always enabled; `description_truncate_enabled` only controls length truncation.

---

### 4.8 `[features]` Feature Master Switches

| Field | Default | Description |
|---|---:|---|
| `nagaagent_mode_enabled` | `false` | Process-wide master gate for NagaAgent capabilities; actual activation per session is still governed by `[naga].mode` |
| `pool_enabled` | `false` | Global master switch for multi-model pools |

---

### 4.9 `[easter_egg]` Easter Egg Behavior

| Field | Default | Description | Values |
|---|---:|---|---|
| `agent_call_message_enabled` | `"none"` | Call notification mode | `none` / `agent` / `tools` / `all` / `clean` |
| `keyword_reply_enabled` | `false` | Group chat keyword auto-reply | Boolean |
| `repeat_enabled` | `false` | Group chat repeat (echoes when N consecutive identical messages appear) | Boolean |
| `repeat_threshold` | `3` | Number of consecutive identical messages (from different senders) to trigger repeat | Integer, 2–20 |
| `repeat_cooldown_minutes` | `60` | Repeat cooldown (minutes). After repeating content, won't repeat it again during cooldown. `？` and `?` are treated as equivalent. 0 = no cooldown | Integer, ≥ 0 |
| `inverted_question_enabled` | `false` | Inverted question mark (sends `¿` when repeat triggers on a question mark) | Boolean |

Virtual `tool_search` follows normal tool notification rules: sent in `tools`, `clean`, and `all` modes, not sent in `none` or `agent` modes. It only loads schemas; when the target tool executes in the following turn, it triggers its own notification according to the rules. `clean` suppresses auto-prefetched calls marked with `easter_egg_silent`, as well as `send_message` and `end`, without filtering normal `tool_search` calls.

When a single model response invokes multiple calls to the same tool in parallel, the call notifications are merged into one message with a repeat count—for example, four `crawl_webpage` calls inside `web_agent` send only `web_agent：crawl_webpage，我调用你了，我要调用你了！ x4`. Different tools still notify separately; counts reset on subsequent model turns and do not accumulate across turns.

Repeat supports registered attachments such as images: when consecutive identical messages are `<attachment uid="..."/>` image references, the system renders them back into real image messages instead of sending raw UID placeholder strings into the group.

Compatibility: legacy field `[core].keyword_reply_enabled` is still readable; migrating to `[easter_egg]` is recommended.

---

### 4.10 `[history]` Message History

| Field | Default | Description |
|---|---:|---|
| `max_records` | `10000` | Maximum messages retained per conversation |
| `summary_fetch_limit` | `1000` | Maximum messages fetched by count in `/summary` (configurable, no hardcoded 500 cap; bounded by `max_records`) |
| `summary_time_fetch_limit` | `5000` | Maximum messages scanned by time range in `/summary` (configurable) |

Note: These values are mainly used during `MessageHistoryManager` initialization; restarting after runtime modifications is recommended to observe changes. Incoming messages are synchronously written into in-memory history first so commands, auto-pipelines, and subsequent AI flows can read them immediately; disk JSON persistence serializes and coalesces writes per conversation in the background, merging consecutive messages into the latest snapshot to reduce the chance of fast paths like message repeat being blocked by full-history disk flushes. The `/summary` command itself no longer clamps message counts to 500; the effective cap is determined by `summary_fetch_limit` and `max_records`.

### 4.10.1 `[attachments]` Attachment Cache

| Field | Default | Description |
|---|---:|---|
| `remote_download_max_size_mb` | `25` | Max size (MB) for auto-downloading and caching remote attachments. Items exceeding the limit only register a URL reference; set to `0` to completely disable remote attachment downloads |
| `remote_download_allow_private_origins` | `[]` | Trusted media service origins allowed for non-public addresses, e.g., `["http://media.internal:8080"]`. Exact match on scheme, host, and port; paths, credentials, and wildcards are unsupported; supports hot reload |
| `use_proxy` | `false` | Whether remote attachment downloads use the proxy configured in `[proxy]` |
| `cache_max_total_size_mb` | `0` | Max total disk size (MB) for attachment cache files. `0` disables total-size pruning; when exceeded, oldest local cached copies are deleted first, while records with URLs retain their UID and URL for subsequent refetching |
| `cache_max_records` | `2000` | Max number of registered attachment records. `0` means unlimited |
| `cache_max_age_days` | `7` | Max retention days for local attachment cache. `0` disables age-based pruning; records with URLs only delete local copies and retain UID/URL, while old records without URLs are deleted |
| `url_reference_max_records` | `2000` | Max number of URL-reference-only attachment records. `0` means unlimited |
| `url_max_length` | `8192` | Max length of remote attachment URLs allowed for registration. `0` means unlimited |

Externally received remote images or files are downloaded to the attachment cache first by default before generating a UID, preventing subsequent URL expiration; for large files exceeding the threshold, a UID is still generated, bound to the URL reference rather than a cached file, and the AI sees the original `source_ref` in context. If a local cache file is evicted due to total size or age pruning while the record still retains a URL, subsequent accesses needing file content prioritize refetching from the URL.

Remote images holding only a URL reference are sent using the exact registered original URL—commas, square brackets, and `&` in query parameters are not truncated. Internal CQ parameters are escaped and decoded only once when converted into OneBot message segments; literal entities such as `&#44;` and `&amp;` already inside the URL remain untouched. This does not alter remote download limits or destination validation policies.

Local `file://` URIs share unified path-resolution rules across attachment registration, display name extraction, and the sending layer—decoded only once, supporting Chinese characters, spaces, `localhost`, and UNC paths; `%` in ordinary file paths keeps its literal meaning. Attachment records still preserve the original source reference.

Remote attachment downloads only allow public HTTP(S) destinations by default, rejecting URLs containing credentials as well as loopback, private, link-local, multicast, and other non-public targets. All DNS resolution results for a hostname must satisfy the policy; the actual request pins the validated IP while preserving the original `Host`, TLS SNI, and certificate verification to prevent DNS rebinding bypasses after validation. Every redirect and subsequent refetch revalidates the target; DNS, connection, redirects, and download share a 120-second total timeout and follow at most 20 redirects. Policy rejections or network errors are never downgraded into new URL references.

When downloading from an intranet media service such as NapCat is needed, add only the verified trusted exact origin to `remote_download_allow_private_origins`; this allows downloading from any path on that service without permitting other ports, schemes, or redirect destinations. Config changes affect only subsequent downloads and do not delete existing cache entries. Registering a URL reference alone makes no DNS or HTTP request; actual refetching must still pass the active destination policy. `use_proxy` remains active—the proxy receives the validated target IP, and the proxy address itself is trusted by the deployer; proxy mode also requires the Bot host to be able to resolve the target hostname.

Merged forwards reuse the same registry to register as `forward_...` UIDs and appear in real-time AI inputs as `<forward uid="..."/>`. Upon receiving a merged forward, preprocessing recursively saves the currently accessible forwarding tree to `data/cache/forward_snapshots/`, and subsequent `messages.get_forward_msg` reads prefer the local snapshot—falling back to OneBot and backfilling the snapshot only on a miss. History records still retain the recursively expanded text, while same-turn prompts deduplicate the current message's historical copy by `message_id`, leaving only the UID in real-time context; when the AI needs to inspect the top or inner layers, it calls tools layer by layer, and inner merged forwards are assigned new `forward_...` UIDs. If the protocol client cannot fetch inner forwards again, clear diagnostics and visible raw fields are returned.

### 4.10.2 `[message_batcher]` Same-Sender Short-Window Message Batching

| Field | Default | Description |
|---|---:|---|
| `enabled` | `true` | Master switch, enabled by default; disabling reverts to legacy per-message independent AI invocations. The current main prompt is tailored for the "current input batch" semantics with batcher enabled; disabling it may cause consecutive follow-up/correction messages to mismatch prompt semantics, requiring prompt adjustments or accepting legacy per-message behavior |
| `window_seconds` | `5.0` | Waiting window (seconds) for batching messages from the same sender |
| `strategy` | `"extend"` | `extend` = new message resets window; `fixed` = fixed window starting from the first message |
| `max_window_seconds` | `30.0` | Maximum wait from the first message, hard-capping `extend` against infinite extension; `0` means unlimited (dispatch relies only on `window_seconds` + `max_messages_per_batch`) |
| `max_messages_per_batch` | `0` | Max messages per batch; dispatches immediately when reached, `0` = unlimited |
| `group_enabled` | `true` | Whether to enable batching in group chats |
| `private_enabled` | `true` | Whether to enable batching in private chats |
| `flush_on_command` | `false` | Whether to flush the sender's buffer before executing a slash command; disabled by default so commands execute independently |
| `pre_send_seconds` | `0.0` | Speculative pre-send threshold (seconds). Active when `0 < pre_send_seconds < window_seconds`: after silence reaches this threshold, dispatches the current batch to the LLM early for lower latency (speculative pre-fire), while the batch still waits until `window_seconds` to formally close; if a new message arrives during speculation and the in-flight call has not yet sent a message, the in-flight call is cancelled and merged into the next invocation. `0` or `>= window_seconds` disables it |
| `allow_cancel_after_send` | `false` | Whether a new message may still cancel the in-flight speculative call after it has already sent a message to the user. Default `false` (safe: does not cancel, new message starts a new batch); enabling may cause duplicate replies |

When enabled, consecutive messages from the same sender within the window are merged into a single AI invocation with `<message>` blocks ordered chronologically and annotated with "current input batch" instructions, allowing the AI to handle the batch's intents together. In group chats, each `<message>` also carries `bot_trigger="mention|poke|none"` so a single `@bot` inside a batch does not mistakenly alter the addressee of other independent messages; `none` only means no explicit `@`/poke was detected—explicit forms of address or continuous follow-up replies are still judged by the model in context. Pokes always bypass and execute immediately; in group chats, a new `@bot` arriving while a buffer already exists is also processed individually right away (without interrupting the buffer); when an initial `@bot` opens a buffer, the resulting batch dispatches via `add_group_mention_request`. Config supports hot reload, and shutdown runs `flush_all` and waits for the queue to drain so buffered messages are never enqueued without executing. See [docs/message-batching.md](message-batching.md) for the full behavior matrix and design details.

---

### 4.10.3 `[automations]` Condition-Driven Automations

| Field | Default | Description | Constraints / Hot Reload |
|---|---:|---|---|
| `enabled` | `true` | Automation master switch | When disabled, stops matching new events and skips execution entrypoints; read dynamically on subsequent events |
| `max_nodes` | `30` | Max nodes per graph (including start and loop body) | Enforced on save; minimum 1 |
| `max_concurrent` | `16` | Global max concurrently running workflows | Minimum 1; supports hot reload—raising immediately admits waiting tasks, lowering lets running tasks finish naturally |
| `node_timeout_seconds` | `600.0` | Single-node timeout | Minimum 1 second; applies to subsequent workflows |
| `workflow_timeout_seconds` | `1200.0` | Whole-graph timeout | Must not be less than node timeout; applies to subsequent workflows |
| `blank_llm_max_iterations` | `100` | Tool-call iteration cap for `llm.blank` | Minimum 1; applies to subsequent workflows |
| `loop_max_iterations` | `25` | Loop iteration cap; nodes can narrow via `max_iterations` | Minimum 1, no built-in upper bound; applies to subsequent workflows |
| `default_cooldown_seconds` | `0` | Default cooldown seconds for event workflows | `0` means no cooldown; task-level config takes precedence |

Per-task `enabled=false` differs from the master switch: it immediately removes that task's APScheduler time job, and re-enabling validates the workflow before restoring the job. See [Condition-Driven Automations](automations.md) for graph structures, time formats, message snapshots, and template variables.

---

### 4.10.4 `[reply_judge]` Batched N-Reviewer Reply Judging & Silent Memory Extraction

| Field | Default | Minimum / Range | Description | Environment Variable |
|---|---:|---:|---|---|
| `enabled` | `false` | — | Shared master switch for both reply judging and silent memory extraction | `REPLY_JUDGE_ENABLED` |
| `mode` | `"off"` | `off` / `blacklist` / `allowlist` | Shared group allowlist/blacklist mode for reply judging and silent memory extraction (matches `[access]`; in `allowlist` mode, empty `allowed_group_ids` means unrestricted) | `REPLY_JUDGE_MODE` |
| `allowed_group_ids` | `[]` | — | Allowed group IDs for reply judging and silent memory extraction (empty = unrestricted) | `REPLY_JUDGE_ALLOWED_GROUP_IDS` |
| `blocked_group_ids` | `[]` | — | Blocked group IDs for reply judging and silent memory extraction (`blacklist` mode) | `REPLY_JUDGE_BLOCKED_GROUP_IDS` |
| `reviewer_count` | `2` | `1` | Total number of reviewers executed concurrently per `__reply_judge__` batch | `REPLY_JUDGE_REVIEWER_COUNT` |
| `silence_pass_percent` | `100.0` | `(0, 100]` | Percentage of **valid** votes required to suppress a reply (failed votes are excluded; all-fail fails open) | `REPLY_JUDGE_SILENCE_PASS_PERCENT` |
| `queue_interval_seconds` | `1.0` | — | Batch-dispatch interval (seconds) for the dedicated `__reply_judge__` queue (`<=0` dispatches immediately on arrival; the N reviewers inside a batch run concurrently) | `REPLY_JUDGE_QUEUE_INTERVAL` |
| `timeout_seconds` | `30.0` | `1.0` | Timeout in seconds for each reply-judge call | `REPLY_JUDGE_TIMEOUT_SECONDS` |
| `max_tool_iterations` | `2` | `0` | Maximum read-only tool-calling iterations for reply judging | `REPLY_JUDGE_MAX_TOOL_ITERATIONS` |
| `recent_messages_limit` | `12` | `0` | Maximum number of recent messages included in `<history_archive readonly="true">` for judging | `REPLY_JUDGE_RECENT_MESSAGES_LIMIT` |
| `silent_memory_queue_interval_seconds` | `1.0` | — | Dispatch interval (seconds) for the dedicated `__silent_memory__` queue (falls back to `[models.silent_memory].queue_interval_seconds` when unset) | `REPLY_JUDGE_SILENT_MEMORY_QUEUE_INTERVAL` |
| `silent_memory_timeout_seconds` | `45.0` | `1.0` | Timeout in seconds for silent memory extraction | `REPLY_JUDGE_SILENT_MEMORY_TIMEOUT_SECONDS` |
| `silent_memory_max_tool_iterations` | `3` | `0` | Maximum read-only tool-calling iterations for silent memory extraction | `REPLY_JUDGE_SILENT_MEMORY_MAX_TOOL_ITERATIONS` |

- **Trigger scope**: Applies only to ordinary group messages (after security checks and `MessageBatcher`, before the main `ai.ask()` call). Explicitly skips `@bot` mentions, pokes, private chats, and WebChat.
- **Dedicated batched queue (`__reply_judge__`)**: Requests are dispatched through the isolated `__reply_judge__` queue at `queue_interval_seconds` batch cadence. Queue waiting is bounded by a 60-second default timeout (failing open to the main reply on timeout while preserving cancellation); cancelled or timed-out bundles are skipped immediately without consuming pacing intervals. Within each dispatched batch, all `reviewer_count` reviewers execute concurrently (matching per-group `[[models.reply_judge.reviewers]]` first, then generic reviewers, then `[[models.reply_judge.group_models]]` / `[models.reply_judge]`).
- **Valid-vote silence arbitration & Fail-Open**: Failed, timed-out, or invalid reviewer votes are excluded before computing the share of "no reply" votes. The reply is suppressed only when the valid-vote silence percentage is `>= silence_pass_percent`. If **all** reviewers fail (zero valid votes), the pipeline fails open and proceeds to the main AI reply flow.
- **`count` sum validation**: Validated independently per scope (generic reviewers and each group's dedicated reviewers): when any entry in a scope specifies `count`, the sum for that scope (entries without `count` count as `1`) must strictly equal `reviewer_count`, or configuration loading, hot reload, and WebUI saves are rejected.
- **Silent memory extraction (`__silent_memory__`)**: Uses the same `enabled` switch; when the silence threshold is met, silent memory runs asynchronously through the isolated `__silent_memory__` queue (paced by `silent_memory_queue_interval_seconds`, falling back to `[models.silent_memory].queue_interval_seconds`) using `[models.silent_memory]` and `res/prompts/silent_memory.xml`.
- **`MessageBatcher` coordination & bucket dedup**: Reply judging and silent memory follow `MessageBatcher`'s native speculative pre-fire and `was_message_sent` cancellation semantics with no special exemptions. If a speculative silent pass commits memory before the batch window closes and a follow-up message from the same sender re-merges the bucket, the coordinator forwards the bucket's already-extracted memories to the next silent-memory or main-AI turn (via prompt injection and server-side exact-match dedup in `SilentMemoryService` / `end`) so earlier facts are not duplicated while new messages are still extracted.
- **Shared runtime & read-only tools**: Both agents share `src/Undefined/services/standalone_agent_runtime.py` (`READONLY_JUDGE_TOOL_NAMES` and `READONLY_SILENT_MEMORY_TOOL_NAMES`, 9 read-only tools across `cognitive.*`, `memory.list`, `messages.*`, and `group.*`).
- **Hot reload**: All `[reply_judge]` fields hot-apply without restarting (via `apply_runtime_config`).

---

### 4.10.5 `[message_polish]` Outbound Message Persona Polish

| Field | Default | Minimum | Description | Environment Variable |
|---|---:|---:|---|---|
| `enabled` | `false` | — | Independent master switch for outbound message persona polishing | `MESSAGE_POLISH_ENABLED` |
| `mode` | `"off"` | `off` / `blacklist` / `allowlist` | Session allowlist/blacklist mode for outbound message persona polishing (matches `[access]`; in `allowlist` mode, group and private lists apply independently and an empty dimension means unrestricted) | `MESSAGE_POLISH_MODE` |
| `allowed_group_ids` | `[]` | — | Allowed group IDs for polishing (empty = unrestricted for groups) | `MESSAGE_POLISH_ALLOWED_GROUP_IDS` |
| `blocked_group_ids` | `[]` | — | Blocked group IDs for polishing (`blacklist` mode) | `MESSAGE_POLISH_BLOCKED_GROUP_IDS` |
| `allowed_private_ids` | `[]` | — | Allowed private user IDs for polishing (empty = unrestricted for private chats) | `MESSAGE_POLISH_ALLOWED_PRIVATE_IDS` |
| `blocked_private_ids` | `[]` | — | Blocked private user IDs for polishing (`blacklist` mode) | `MESSAGE_POLISH_BLOCKED_PRIVATE_IDS` |
| `queue_interval_seconds` | `1.0` | — | Dispatch interval (seconds) for the dedicated `__message_polish__` queue (falls back to `[models.message_polish].queue_interval_seconds` when unset) | `MESSAGE_POLISH_QUEUE_INTERVAL` |
| `timeout_seconds` | `30.0` | `1.0` | Timeout in seconds for each polish call | `MESSAGE_POLISH_TIMEOUT_SECONDS` |
| `max_tool_iterations` | `2` | `0` | Maximum read-only tool-calling iterations for message polishing | `MESSAGE_POLISH_MAX_TOOL_ITERATIONS` |
| `recent_messages_limit` | `8` | `0` | Maximum number of recent messages included in `<history_archive readonly="true">` for polishing | `MESSAGE_POLISH_RECENT_MESSAGES_LIMIT` |

- **Dedicated queue (`__message_polish__`)**: Polishing requests run through the isolated `__message_polish__` queue paced by `queue_interval_seconds` (falling back to `[models.message_polish].queue_interval_seconds` when unset).
- **Coverage**: Applies to all AI-generated outbound messages (`send_message`, `send_private_message`, `ask_loop` fallback, and final plain-text outputs). Does **not** touch slash commands, keyword replies, repeats, or auto-extraction pipelines.
- **Anchor protection**: Code blocks, inline code, links, CQ codes, and attachment tags are replaced with protected placeholders (`⟦U_KEEP_*⟧`) during polishing and verified verbatim before sending, preventing factual or structural corruption.
- **Shared runtime & read-only tools**: Shares `src/Undefined/services/standalone_agent_runtime.py` (`READONLY_POLISH_TOOL_NAMES`, 3 read-only tools: `memory.list`, `group.get_member_info`, and `messages.get_recent_messages`).
- **Hot reload**: All `[message_polish]` fields hot-apply without restarting (via `apply_runtime_config`).

---

### 4.11 `[skills]` Skills System & Agent Intro

| Field | Default | Description |
|---|---:|---|
| `hot_reload` | `true` | Whether to enable skills hot reload |
| `hot_reload_interval` | `2.0` | Scan interval (seconds) |
| `hot_reload_debounce` | `0.5` | Debounce duration (seconds) |
| `intro_autogen_enabled` | `true` | Whether to auto-generate agent intros |
| `intro_autogen_queue_interval` | `1.0` | Dispatch interval for intro generation queue (`<=0` dispatches immediately on arrival) |
| `intro_autogen_max_tokens` | `8192` | Token cap for intro generation |
| `intro_hash_path` | `.cache/agent_intro_hashes.json` | Intro hash cache |
| `prefetch_tools` | `["get_current_time"]` | Tools pre-executed and injected into system prompt |
| `prefetch_tools_hide` | `true` | Whether to hide prefetched tools from the tool list after success; schema is retained on failure |
| `tool_search_enabled` | `false` | Whether to enable on-demand tool search for main AI; when off, keeps full tool declaration behavior |
| `tool_search_always_loaded` | `["send_message", "end"]` | Tool names always exposed to main AI when Tool Search is enabled |
| `tool_search_max_results` | `5` | Max matching tools loaded per search; values `< 1` are treated as `1` |

Additional notes:
- When `prefetch_tools` is unconfigured, `get_current_time` is injected by default.
- `hot_reload_interval/debounce` are also used by the config hot-reload watcher itself.
- `tool_search_*` support hot reload and affect only new `ask()` calls after reload; in-flight requests continue using the tool snapshot from creation time.
- See [Tool Search On-Demand Tool Loading](tool-search.md) for query syntax, multi-turn loading flow, and compatibility boundaries.

---

### 4.11.1 `[prompt.system_info]` Prompt System Info Injection

| Field | Default | Description |
|---|---:|---|
| `enabled` | `false` | Master switch. When enabled, injects host system info into the main model prompt; off by default so upgrades do not automatically expose local machine info to upstream models |
| `show_os` | `true` | Show OS, version, release, and architecture |
| `show_runtime` | `true` | Show Python and Undefined versions |
| `show_host` | `true` | Show hostname |
| `show_cpu` | `true` | Show CPU model, physical cores, and logical cores |
| `show_cpu_usage` | `true` | Show current total CPU utilization |
| `show_memory` | `true` | Show total, used, and utilization percentage of memory |
| `show_swap` | `true` | Show total, used, and utilization percentage of swap |
| `show_disks` | `true` | Show visible disk partitions, filesystems, capacity, and usage |
| `show_network` | `true` | Show non-loopback NIC addresses and cumulative network TX/RX; involves IP addresses—disable in public or shared deployments |
| `show_process` | `true` | Show Bot process PID, start time, uptime, RSS, and process CPU usage |
| `show_uptime` | `true` | Show system boot time and system uptime |

Collection prefers `psutil` and Python standard libraries (`platform/socket/os/time`), targeting cross-platform support across Windows, macOS, and Linux. Failure to collect an individual metric only omits that metric without interrupting prompt construction. This block belongs to dynamic context, placed after history/memory and before `【当前时间】` (current time).

Security boundary: sensitive data such as API keys, environment variables, CLI arguments, full config file contents, or user directory file listings are never injected. Hostnames, network addresses, disk mount points, and PIDs are operational info—confirm your current model provider and deployment context permit exposing them before enabling.

---

### 4.11.2 `[prompt.file_includes]` Main Prompt Local File Includes

This table maps five stable slots to local UTF-8 files, suitable for keeping the deployer's own identity, permissions, persona supplements, or other content that should not be committed to the repository. Information meant to be distributed with the project—such as open-source licenses or public repo URLs—should stay in the main prompt rather than local files:

```toml
[prompt.file_includes]
p0 = "config/prompts/creator.local.xml"
p1 = ""
p2 = ""
p3 = ""
summary = ""
```

| Field | Insertion Point | Default |
|---|---|---:|
| `p0` | Start of `<absolute_priority level="P0">` | `""` |
| `p1` | Start of `<core_rules level="P1">` | `""` |
| `p2` | Start of `<important_rules level="P2">` | `""` |
| `p3` | Start of `<optimization_rules level="P3">` | `""` |
| `summary` | Start of `<summary>` | `""` |

Each slot maps to a single file; an empty path disables it. Relative paths are resolved against the Bot's startup working directory, and `~` user-home expansion is supported. File contents are inserted verbatim into the current main system prompt with single-pass expansion—slot markers appearing inside included files are not recursively expanded.

Hot reload semantics: every main AI request checks the file path and nanosecond-resolution mtime; if mtime is unchanged, cached content is reused, and if changed, the file is re-read, so content edits require no restart. Changing paths uses the existing config hot-reload polling and debounce intervals. Requests already in progress use the snapshot captured at creation time. If a file is missing, invalid UTF-8, or temporarily unreadable, a warning is logged, the corresponding slot is cleared, and the request proceeds.

In source checkouts, naming private files `config/prompts/*.local.*` is recommended. That pattern is protected by both `.gitignore` and wheel/sdist build exclusion rules. This protection only prevents committing and packaging; inserted content is still sent to the configured model provider, so evaluate carefully before placing credentials, secrets, or data that must not leave the host.

---

### 4.12 `[search]` Search

| Field | Default | Description |
|---|---:|---|
| `priority` | `["ai_search", "deepseek_search", "firecrawl_search", "web_search"]` | `web_agent` search tool priority; disabled tools are hidden, while enabled tools are guided via prompts |
| `searxng_url` | `""` | SearXNG URL; empty disables the search wrapper |
| `ai_search_enabled` | `false` | Whether to expose `ai_search` (using the web-search model under `[models.search]`) in `web_agent`; hidden when off |
| `deepseek_search_enabled` | `false` | Whether to expose `deepseek_search` (DeepSeek web & image search, sharing `[search.deepseek].api_key`) in `web_agent`; editable in `priority` when enabled, hidden when off |
| `deepseek_fetch_enabled` | `false` | Whether to enable DeepSeek webpage fetching (Fetch API, sharing `[search.deepseek].api_key`); when enabled, `crawl_webpage` routes per `fetch_priority` with automatic fallback |
| `fetch_priority` | `"deepseek"` | Preferred webpage fetch engine when `deepseek_fetch_enabled` is true: `deepseek` (DeepSeek Fetch first, fallback to crawl4ai) or `crawl4ai` (crawl4ai first, fallback to DeepSeek Fetch) |
| `firecrawl_search_enabled` | `false` | Whether to expose `firecrawl_search` in `web_agent`; hidden when off |
| `use_proxy` | `false` | Whether search-related HTTP requests use the proxy configured in `[proxy]` |

#### `search.deepseek`

| Field | Default | Description |
|---|---:|---|
| `api_key` | `""` | DeepSeek API key (shared by Search and Fetch via `Authorization: Bearer`) |
| `base_url` | `"https://api.deepseek.com"` | DeepSeek API base URL (`/v1/tools/search` and `/v1/tools/fetch` are appended automatically) |
| `localization` | `""` | Optional IP address to prefer localized search results |

#### `search.firecrawl`

| Field | Default | Description |
|---|---:|---|
| `api_key` | `""` | Firecrawl API Key; uses keyless search when empty |
| `base_url` | `"https://api.firecrawl.dev"` | Firecrawl API base URL |

Additional notes:
- `searxng_url` supports hot reload; runtime rebuilds the search client.
- `ai_search_enabled`, `deepseek_search_enabled`, `deepseek_fetch_enabled`, `fetch_priority`, `search.deepseek.*`, `firecrawl_search_enabled`, `search.firecrawl.*`, and `priority` do not require client reconstruction; they update `web_agent` tool exposure, prompt priority, and `crawl_webpage` routing live.
- `deepseek_search` calls DeepSeek `POST /v1/tools/search`, supporting text search (`text`, with operators such as `site:`, `after:`, `before:`, `lang:`), text-to-image (`text_to_image`), and image-to-image (`image_to_image`, accepting either a URL or a session attachment UID auto-encoded as Base64). Image searches automatically register up to the first 5 matched images as session attachment UIDs (`<attachment uid="..."/>`).
- When `deepseek_fetch_enabled = true`, `crawl_webpage` routes first to the engine selected by `fetch_priority` (`deepseek` or `crawl4ai`) and falls back automatically to the other engine on failure. `deepseek_search_enabled` and `deepseek_fetch_enabled` can be toggled independently while sharing a single `[search.deepseek].api_key`.
- `firecrawl_search` calls Firecrawl `POST /v2/search`; sends `Authorization: Bearer` when `api_key` is set, or uses Firecrawl keyless when empty.

Search service deployment notes (both are optional; if not deployed, web search can still be served by other sub-tools—see [Overview of Self-Hosted Services to Deploy Alongside](deployment.md#4-self-hosted-companion-services-overview)):

- **SearXNG**: `searxng_url` must point to a working SearXNG instance—either deployed in one step via `uv run deploy up --with searxng`, or set up manually per [SearXNG Official Docs](https://docs.searxng.org/); if you already have an instance, enter its URL directly. When empty, the built-in `web_search` tool is unavailable (calls return "search feature not enabled"), while `ai_search`, `deepseek_search`, `firecrawl_search`, and `crawl_webpage` are unaffected.
- **Firecrawl**: **You can use `firecrawl_search` without self-hosting Firecrawl**. With `firecrawl_search_enabled = true`, there are three usage modes: (1) Official keyless (keep default `base_url`, leave `api_key` empty; subject to [official rate limits](https://docs.firecrawl.dev/rate-limits#keyless-no-api-key)); (2) Official + your own API Key (fill `api_key`, keep default `base_url`); (3) Self-hosted instance (point `base_url` to your instance; `api_key` can usually be empty; API contract remains `POST /v2/search`). `uv run deploy up` preserves existing tool switches, URLs, and keys when Firecrawl is not selected, rather than disabling the tool. See [Firecrawl Usage](docker-deploy.md#firecrawl-official-keyless-or-self-hosted-search) for examples; for self-hosting, refer to [Firecrawl Self-Host Docs](https://docs.firecrawl.dev/contributing/self-host) and note that its search backend may require separate setup (e.g., SearXNG).

---

### 4.13 `[proxy]` Proxy

| Field | Default | Description |
|---|---:|---|
| `http_proxy` | `""` | HTTP proxy URL |
| `https_proxy` | `""` | HTTPS proxy URL |

Environment variable fallback:
- If `http_proxy` / `https_proxy` are not set in TOML, `HTTP_PROXY` / `HTTPS_PROXY` are checked.

Notes:
- `[proxy]` only stores proxy addresses and no longer has a global enable switch.
- Whether to use the proxy is controlled independently by `use_proxy` in each feature or model section, all defaulting to `false`.
- Local Runtime API, WebUI, and Tauri local/intranet bridges do not go through this public proxy configuration.

---

### 4.14 `[network]` Network Request Defaults

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `request_timeout_seconds` | `30.0` | Default request timeout (seconds) | `<=0` falls back to `480.0` |
| `request_retries` | `0` | Default retry count | Clamped to `0..5` |

---

### 4.15 `[render]` HTML/Markdown Image Rendering

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `browser_max_concurrency` | `0` | Max concurrent rendering browser pages/contexts | When `<=0`, uses auto values: Linux=`1`, other platforms=`2` |
| `browser_executable_path` | `""` | Optional Chrome/Chromium executable path | When empty, prefers Playwright's bundled browser; falls back to system Chrome/Chromium if missing |
| `use_proxy` | `false` | Whether web crawling pipelines use the proxy configured in `[proxy]` | HTML/Markdown browser rendering is always offline and never uses a proxy |
| `long_image_default_width` | `900` | Upper width bound (px) when `layout=long` omits `width` | Clamped to `320..2048`; shrinks to content width when page layout itself is narrower |
| `long_image_default_padding` | `28` | Padding (px) when `layout=long` omits `padding` | Clamped to `0..160`, and guaranteed strictly less than half the width |

Notes:
- Browser path, concurrency, and long-image settings affect only `render.py`'s HTML/Markdown rendering pipeline; `use_proxy` continues to serve standalone web-crawling implementations such as `crawl_webpage`.
- The rendering browser currently uses a reused singleton, so `browser_max_concurrency` limits concurrent pages/contexts rather than browser processes.
- Explicit changes to `browser_executable_path` require restarting the Bot; fallback to the system browser only occurs when Playwright reports its bundled browser is missing—other launch errors surface directly.
- Config changes apply to subsequent new render requests; already-running render tasks are unaffected.
- `render.render_html` and `render.render_markdown` default to `layout=default`, preserving legacy visual output. Passing `layout=long` extends height automatically to fit content, captures in CSS pixels, and strips outer horizontal margins.
- Long-image width adapts to the page's own layout: probes explicit `html` width, `body` margin-box width and scrollWidth, and the maximum right edge of descendants; `html` with default `width: auto` does not impose a width floor, so a fixed-width `body` does not need `html` width set as well. If `page width + 2 * padding` is smaller than the target width, the viewport shrinks to that value (floor `320`); full-viewport responsive pages (including Markdown templates) retain the configured width.
- Valid ranges are `320..2048` for `width` and `0..160` for `padding`; both can only be used with `layout=long`. HTML long images support inline CSS, scripts, and `data:` / `blob:` assets; `BrowserContext` forces offline mode and aborts all network requests, so external images, fonts, stylesheets, and scripts will not load. `padding=0` can be used for full-bleed designs.

#### `[render.cache]` HTML Render Cache

Reuses rendered images by HTML content hash to avoid redundant rendering (benefits `help`, `profile`, `render_markdown`, etc. automatically).

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `enabled` | `true` | Whether to enable render cache | When off, every request captures a fresh screenshot via Playwright |
| `max_entries` | `50` | Max LRU entries | Clamped to `>=1`; evicts by `last_accessed_at` when exceeded |
| `max_size_mb` | `50` | Max total cache size (MB) | Clamped to `>=1`; evicts in LRU order until within limit |
| `flush_interval_seconds` | `2.0` | Minimum interval (seconds) between metadata disk flushes | Clamped to `>=0`; force-flushed on shutdown |

Notes:
- Metadata is written via `read_json` / `write_json` in `utils/io.py`, with file locking and atomic replacement.
- Cached images reside in `data/cache/render/html/`, with metadata in `_html_render_cache.json` in the same directory.
- Process shutdown (including Ctrl+C) calls `close_render_cache` to force-flush metadata so recent access timestamps are preserved.
- Config changes take effect on next startup. Runtime hot reload only affects newly constructed cache instances; the existing singleton retains startup parameters.

---

### 4.16 `[api_endpoints]` Third-Party API Base URLs

| Field | Default | Description |
|---|---:|---|
| `xxapi_base_url` | `https://v2.xxapi.cn` | XXAPI base URL |
| `xingzhige_base_url` | `https://api.xingzhige.com` | Xingzhige base URL |

Note: Trailing `/` is automatically stripped from these values.

### 4.16.1 `[image_gen]` Image Generation Tool

| Field | Default | Description |
|---|---:|---|
| `provider` | `"xingzhige"` | Image generation provider: `xingzhige` or `models` |
| `use_proxy` | `false` | Whether non-model provider requests and generated image downloads use the proxy in `[proxy]` |
| `xingzhige_size` | `"1:1"` | Default aspect ratio in Xingzhige mode |
| `openai_size` | `""` | OpenAI-compatible image size; empty string omits it |
| `openai_quality` | `""` | OpenAI-compatible image quality; empty string omits it |
| `openai_style` | `""` | OpenAI-compatible image style; empty string omits it |
| `openai_timeout` | `120.0` | OpenAI-compatible image generation request timeout (seconds) |

Note: When `provider="models"`, proxy usage for model requests is controlled by `[models.image_gen].use_proxy` / `[models.image_edit].use_proxy`; `[image_gen].use_proxy` only controls non-model HTTP requests made by the tool itself.

---

### 4.17 `[xxapi]` & `[weather]`

| Field | Default | Description |
|---|---:|---|
| `xxapi.api_token` | `""` | XXAPI token (obtain at https://xxapi.cn) |

Note: `weather.api_key` currently remains mainly as a legacy compatibility key.

---

### 4.18 `[token_usage]` Token Archiving

| Field | Default | Description |
|---|---:|---|
| `max_size_mb` | `5` | Archive primary file once it exceeds this size; `<=0` disables |
| `max_archives` | `30` | Max archive files retained; `<=0` means unlimited |
| `max_total_mb` | `0` | Max total archive size; `<=0` disables |
| `archive_prune_mode` | `"delete"` | Pruning mode: `delete` / `merge` / `none` |

Mode aliases:
- `delete` also accepts `prune/drop`
- `merge` also accepts `repack/lossless`
- `none` also accepts `keep/off/disable`

Every generative model invocation appends a record to `data/token_usage.jsonl` (including `duration_seconds`, token counts, `call_type`, etc.). Streaming calls additionally write optional fields `ttft_seconds` (time to first token) and `tokens_per_second` (`completion_tokens / (duration_seconds − ttft_seconds)`) when computable; non-streaming calls or calls lacking a first-token sample omit both fields rather than writing `null`. See [Model API & Compatibility Layer](model-compatibility.md#sdks--api-modes) for metric semantics.

---

### 4.19 `[mcp]`

| Field | Default | Description |
|---|---:|---|
| `config_path` | `config/mcp.json` | MCP configuration file path |

Can be used with `config/mcp.json.example`.

---

### 4.20 `[messages]` Message Tool Limits

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `use_proxy` | `false` | Whether network requests in message tools (such as URL file downloads) use the proxy in `[proxy]` | |
| `send_text_file_max_size_kb` | `512` | Max text file send size (KB) | `<=0` falls back to `512` |
| `send_url_file_max_size_mb` | `100` | Max URL file send size (MB), measured by HTTP-decompressed on-disk bytes | `<=0` falls back to `100` |

`Content-Length` during download preflight and integrity checks is compared against HTTP transfer bytes; compressed responses such as gzip still enforce the capacity limit against actual decoded file size.

---

### 4.20.1 `[lxmusic2api]` Music Service

`music.*` tools rely on a separately deployed [lxmusic2api](https://github.com/69gg/lxmusic2api) service for metadata and audio resolution. This service is not bundled with Undefined and is optional: when not deployed, the entire `music.*` toolset is hidden and all other features are unaffected. Follow the upstream repository instructions to deploy it, configure either a single custom source script or multiple scripts in its source directory, and verify its license and usage terms before configuring (see [Overview of Self-Hosted Services to Deploy Alongside](deployment.md#4-self-hosted-companion-services-overview)):

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `base_url` | `http://127.0.0.1:3000` | Root URL of the lxmusic2api service | Recommended without `/v1`; trailing `/` stripped automatically; accepts HTTP(S) URLs only |
| `api_key` | `""` | Bearer key matching lxmusic2api `[auth].api_key` | When empty, all `music.*` tools are hidden from the model tool list |

```toml
[lxmusic2api]
base_url = "http://127.0.0.1:3000"
api_key = "replace-with-your-key"
```

Configuration hot-reloads with `config.toml`: after changing `base_url` or `api_key`, subsequent tool calls and tool visibility immediately use the new values without restarting. Music tools follow the global `[access]` conversation access control without a separate user allowlist.

When a user explicitly asks to listen to, download, or send a song, the main AI first inspects the actual candidates returned by `music.search_songs` instead of hardcoding the first result, a fixed platform, or a fixed quality. User-specified artist, version, platform, format, or audio quality take priority; when unspecified, the AI picks the clearly identifiable original standard version based on title, artist, album, version tags, and `qualities`, choosing the highest quality actually offered by that candidate. Once matched clearly, it passes that candidate's `track_ref` to `music.get_audio` and then calls the message sending tool, without stopping at a candidate list or asking unnecessary follow-up questions; it only clarifies with the user when there are no results or when the original/target version cannot be reliably determined. This choice is made by the AI per search result; the backend never hardcodes song, platform, or quality.

`track_ref` is a short reference maintained by Undefined within a single AI task so full `Track` objects stay out of subsequent model tool parameters. It is not persisted to disk, introduces no extra config, and does not survive across user messages or restarts; if expired, simply search again. This mechanism changes only Undefined's model tool interface, not the lxmusic2api HTTP API.

Audio attachment mode is bounded by `[attachments].remote_download_max_size_mb`; when set to `0`, use `music.get_audio(delivery="url")` instead. URLs are short-lived direct links produced by upstream custom sources and may expire quickly. Upstream-managed downloaded files are retained for up to 24 hours and cleaned automatically; this integration does not expose download task lifecycle endpoints, and local attachments registered via streaming audio are still pruned per Undefined's `[attachments]` cache policy. Deployers should tune cache retention according to copyright, licenses, and local laws, and process only content they have the right to access.

When an audio attachment is registered, a music description for historical context only is stored—covering song identity, final platform/quality, media format, and fallback info; this behavior has no extra config knobs and does not alter the message body received by the user. Final platform and quality come from `X-LXMusic2API-*` response headers on newer lxmusic2api `/tracks/stream` responses. Undefined remains compatible with older servers: when those headers are missing or unverified, it still sends the audio and marks existing values as "selected/requested" rather than actual results. Upgrading lxmusic2api before Undefined is recommended so accurate fallback records are available immediately after deployment.

---

### 4.21 `[bilibili]` Auto Extraction

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `use_proxy` | `false` | Whether Bilibili API, short-link resolution, and video/danmaku requests use the proxy in `[proxy]` | |
| `auto_extract_enabled` | `false` | Whether to auto-extract Bilibili links / BV IDs | |
| `cookie` | `""` | Full Cookie string | Legacy field `sessdata` still supported (deprecated) |
| `prefer_quality` | `80` | Target video quality (80/64/32) | |
| `max_duration` | `600` | Max duration (seconds); `0` = unlimited | |
| `max_file_size` | `100` | Max file size (MB); `0` = unlimited | |
| `oversize_strategy` | `"downgrade"` | Oversize strategy | `downgrade/info` only; invalid falls back to `downgrade` |
| `danmaku_enabled` | `true` | Whether to include danmaku in auto-extracted merged forwards | |
| `danmaku_batch_size` | `100` | Danmaku count per inner danmaku merged forward | `<=0` falls back to `100` |
| `danmaku_max_count` | `0` | Max danmaku count to extract; `0` = unlimited | `<0` falls back to `0` |
| `auto_extract_group_ids` | `[]` | Feature-level group allowlist | Follows global access when empty |
| `auto_extract_private_ids` | `[]` | Feature-level private chat allowlist | Follows global access when empty |
| `opus_enabled` | `true` | Whether to process Bilibili article/dynamic (`opus`) links during auto-extraction | Still requires `auto_extract_enabled` to be on |
| `opus_max_items` | `3` | Max opus items auto-processed per message | `<=0` falls back to `3`, `>10` clamped to `10` |
| `opus_nested_depth` | `5` | Max recursion depth for nested opus/video cards in body | `<0` falls back to `0`, `>5` clamped to `5` |
| `opus_nested_max_cards` | `8` | Max nested cards expanded per opus item | `<0` falls back to `0`, `>20` clamped to `20` |

Auto-extraction behavior:
- When a Bilibili link, BV ID, or AV ID matches, auto-extraction sends one outer merged forward containing three fixed nodes: video info, video file or video status, and danmaku list.
- Danmaku are fetched in segments via Bilibili's protobuf endpoint; decoding logic is built in, requiring no `protoc` installation or extra generated protobuf code.
- The danmaku list node generates one inner merged forward per 100 danmaku items; each danmaku becomes a node inside that inner forward for per-item browsing in clients.
- Video downloading, quality, duration, and file size limits remain governed by this section; auto-extracted forward messages are written to history through the unified sender. Subsequent real-time AI context sees only `forward_...` UIDs and calls `messages.get_forward_msg` layer by layer when content is needed.

Article/Dynamic (`opus`) auto-extraction behavior:
- Matching `bilibili.com/opus/<id>`, `t.bilibili.com/<id>`, `b23.tv` short links, or QQ mini-program share cards sends one outer merged forward: **the first node is opus metadata** (cover, title, uploader, timestamp, views/likes/comments/reposts, original URL), and **the second is the body** (text and images interleaved in original order; when exceeding budget, nested `正文 1/N` nodes are placed inside the body node).
- The body is split at 1200 characters (`NODE_TEXT_BUDGET`) and 9 images per node, appending new content nodes (named e.g. `正文 1/12`) without truncation or dropped content; images always stay in their original positions.
- When the body exceeds single-node budget, all content nodes are tucked inside the nested content of a top-level `正文` (body) node: NapCat's packet mode copies all text from **top-level nodes** into the forward card's `news` preview, so putting an entire long article directly at top level bloats the card to tens of KB and causes QQ to reject it (`发送转发消息（res_id：… 失败`, retcode=1200); demoting one level decouples card size from body length. When within budget, a single top-level `正文` node is used, matching legacy layout.
- Opus cards and video cards inside the body each become **independent nested merged-forward nodes** (`嵌套图文: ...` / `嵌套视频: ...`), recursively expanded according to `opus_nested_depth` and `opus_nested_max_cards`; cards beyond limits degrade to a single `title — URL` text node without making extra requests. Other card types (links, products, livestreams, polls, etc.) render as a single `链接卡片` (link card) node.
- Nested videos actually download the video file, reusing `prefer_quality` / `max_duration` / `max_file_size` / `oversize_strategy` limits; when oversized or download fails, only the video info node is sent without affecting delivery of the entire forward.
- Opus details query `x/polymer/web-dynamic/v1/opus/detail` first, automatically falling back to `x/polymer/web-dynamic/v1/detail` (with WBI signing) on failure (including anti-bot blocks or legacy articles); both `modules` formats are handled by the parser.

---

### 4.21.1 `[douyin]` Auto Extraction

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `use_proxy` | `false` | Whether Douyin short-link resolution, share page, ttid registration, and video stream requests use the proxy in `[proxy]` | |
| `auto_extract_enabled` | `false` | Whether to auto-extract Douyin short links, long links, or `aweme_id` | |
| `max_duration` | `600` | Max duration (seconds); `0` = unlimited | `<0` falls back to `600` |
| `max_file_size` | `100` | Max file size (MB); `0` = unlimited | `<0` falls back to `100` |
| `prefer_ratios` | `["1080p","720p","540p","360p"]` | Resolution probing order | Invalid or empty list falls back to default order |
| `auto_extract_group_ids` | `[]` | Feature-level group allowlist | Follows global access when empty |
| `auto_extract_private_ids` | `[]` | Feature-level private chat allowlist | Follows global access when empty |
| `auto_extract_max_items` | `3` | Max videos auto-processed per message | `<=0` falls back to `3`, `>10` clamped to `10` |

Auto-extraction behavior:
- Matching `v.douyin.com/...`, `douyin.com/video/<id>`, or bare `aweme_id` sends a two-node merged forward: video info and video file or video status.
- The download pipeline parses `window._ROUTER_DATA` from Douyin's SSR share page, extracts the token from `video.play_addr`, and probes `aweme/v1/play/` in `prefer_ratios` order.
- Play endpoint probing uses a 2-byte Range GET and deduplicates identical files primarily by total length in `Content-Range` (falling back to `Content-Length` if missing), allowing selection of an actually downloadable tier even when guest share pages omit `bit_rate`.
- When exceeding duration or size limits, downloading is skipped and only the video info and status nodes are sent. When video content analysis is needed, `file_analysis_agent` can obtain the video attachment UID via `douyin_video(output_mode=uid)` before analyzing; for metadata only (title, author, duration, description), use `douyin_video(output_mode=info)`.

---

### 4.20.1 `[arxiv]` Auto Extraction

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `use_proxy` | `false` | Whether arXiv API and PDF downloads use the proxy in `[proxy]` | |
| `auto_extract_enabled` | `false` | Whether to auto-extract arXiv papers | |
| `max_file_size` | `100` | Max PDF size (MB); `0` = unlimited | `<0` falls back to `100` |
| `auto_extract_group_ids` | `[]` | Feature-level group allowlist | Follows global access when empty |
| `auto_extract_private_ids` | `[]` | Feature-level private chat allowlist | Follows global access when empty |
| `auto_extract_max_items` | `5` | Max papers auto-processed per message | `<=0` falls back to `5`, `>20` clamped to `20` |
| `author_preview_limit` | `20` | Max authors shown in the info message preview | `<=0` falls back to `20`, `>100` clamped to `100` |
| `summary_preview_chars` | `1000` | Max abstract characters shown in the info message preview | `<=0` falls back to `1000`, `>8000` clamped to `8000` |

Trigger rules:
- Directly triggered on `arxiv.org/abs/...`, `arxiv.org/pdf/...`, or `arXiv:<id>`.
- Bare new-style IDs trigger only when the keyword `arxiv` also appears in the message, avoiding false positives on ordinary number strings.
- If PDF download or upload fails, no extra failure notice is sent—only the paper info message is kept.
- Deduplicated per physical delivery target: concurrent requests for the same target share the in-flight send, and duplicate requests within one hour after completion are skipped. `qq:<QQ>`, `wechat:<QQ>`, and `group:<GroupID>` are tracked independently; requesting the same paper on both QQ and WeChat with the same logical QQ delivers to both endpoints.
- Auto-extraction still sends paper info and PDF by default; if the user asks to analyze an arXiv paper's contents, `file_analysis_agent` calls `arxiv_paper(output_mode=uid)` to fetch the PDF attachment UID for analysis; for metadata only (title, authors, abstract, URL), use `arxiv_paper(output_mode=info)`.
- If cancelled during PDF preflight, streaming download, or disk write, the task-specific working directory is cleaned up: network waits cancel immediately, while already-started file operations wait for the active thread to finish before cleaning up and propagating cancellation. Both send mode and attachment UID mode share this rule. This guarantee covers `asyncio` task cancellation, not all `BaseException` cases—if another process-level interrupt, forced event-loop stop, or hard kill happens during cleanup, the directory may still remain.

---

### 4.20.2 `[github]` Repository Auto Extraction

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `use_proxy` | `false` | Whether GitHub API requests and repo owner avatar downloads use the proxy in `[proxy]` | |
| `auto_extract_enabled` | `false` | Whether to auto-extract GitHub repo URLs or `owner/repo` repo IDs | |
| `request_timeout_seconds` | `10.0` | GitHub API request timeout (seconds), passed explicitly and not overridden by `[network].request_timeout_seconds` | `<=0` falls back to `10`, `>60` clamped to `60` |
| `request_retries` | `2` | GitHub API retry count; retries only network/timeout exceptions and `429`/`5xx` status codes | `<0` falls back to `0`, `>5` clamped to `5` |
| `auto_extract_group_ids` | `[]` | Feature-level group allowlist | Follows global access when empty |
| `auto_extract_private_ids` | `[]` | Feature-level private chat allowlist | Follows global access when empty |
| `auto_extract_max_items` | `3` | Max repositories auto-processed per message | `<=0` falls back to `3`, `>10` clamped to `10` |

Trigger rules:
- Triggered on `https://github.com/owner/repo`, `github.com/owner/repo`, or `git@github.com:owner/repo.git`.
- Bare `owner/repo` is tried once against the public API as a GitHub repo ID; failures are logged only and do not send error messages to the chat.
- Only public repositories are supported. The card renders as an image showing repo ID, owner avatar, description, stars, forks, issues, contributors, watchers, language, license, default branch, and last updated timestamp.
- GitHub API and owner avatar downloads do not use a proxy by default; when needed, set `[github].use_proxy = true` so both use `[proxy]`. Avatars are downloaded and passed as inline assets to the offline card renderer, so the browser makes no external network calls.
- Auto-extraction failure logs record exception type, `repr(exc)`, and traceback to aid debugging exceptions whose `str(exc)` is empty (such as proxy connection failures).

---

### 4.20.3 `[jm]` JM Auto Extraction

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `use_proxy` | `false` | Whether JM API and image downloads use the proxy in `[proxy]` | |
| `auto_extract_enabled` | `false` | Whether to auto-extract JM IDs or JM links | |
| `auto_extract_group_ids` | `[]` | Feature-level group allowlist | Follows global access when empty |
| `auto_extract_private_ids` | `[]` | Feature-level private chat allowlist | Follows global access when empty |
| `auto_extract_max_items` | `1` | Max JM IDs auto-processed per message | `<=0` falls back to `1`, `>5` clamped to `5` |
| `chapter_max_file_size` | `100` | Per-chapter PDF size limit (MB); exceeding skips only that chapter, `0` = unlimited | `<0` falls back to `100`; `[jm].max_file_size` is a deprecated key and no longer takes effect |
| `max_chapters` | `0` | Max chapters to download per album (one PDF per chapter); `0` = unlimited | `<0` falls back to `0` |
| `pdf_dpi` | `150.0` | PDF page resolution (DPI); all pages calculate physical dimensions uniformly from it | `<=0` falls back to `150` |
| `image_quality` | `95` | PDF page JPEG quality (1-100, chroma 4:4:4) | `<1` falls back to `95`, `>100` clamped to `100` |
| `download_concurrency` | `8` | Image download concurrency | `<1` falls back to `8`, `>32` clamped to `32` |
| `request_timeout` | `20.0` | API request timeout (seconds) | `<=0` falls back to `20`, `>120` clamped to `120` |
| `image_timeout` | `60.0` | Image download timeout (seconds) | `<=0` falls back to `60`, `>600` clamped to `600` |
| `session_dir` | `""` | jmcpy config directory (containing login session files) | Non-empty value takes priority; uses `JMCPY_HOME` when empty, or platform default when both are empty |

Trigger rules:
- Matches `JM` prefix followed by 5–8 digit IDs: `JM1114751`, `jm 1114751`, `jm:1114751`, `jm-1114751`; must have a word boundary before the prefix (`xxjm1234567` does not trigger) and no trailing digits (9+ digits are not truncated to 8).
- Matches URLs whose hostname contains `18comic` or `jmcomic`, extracting the ID from `/album/<id>`, `/photo/<id>`, or `?id=<id>`.
- Bare numbers do not trigger, preventing false positives on group IDs or timestamps; links inside QQ share cards (`json` segments) are also parsed.
- Malformed URLs only skip that link and continue parsing valid IDs in the same message or subsequent share cards.

Auto-extraction behavior:
- On match, sends one outer merged forward with two fixed nodes: **Album Info** (ID, title, author, chapter count, tags, views/likes, page count, zip size, skipped chapter count, description preview, ending with copyable `JM<ID>`) and **PDF Decryption Password** (randomly generated 8 characters per run, excluding look-alikes such as `0/O/1/l/I`, applied to all PDFs in the zip). The packaged zip **is not placed inside the forward**, but sent immediately afterward as a separate file message.
- Multi-chapter albums download all chapters sequentially (`max_chapters` can cap the count), **producing one AES-256 encrypted PDF per chapter** (all sharing the same password), then pack them into an **unencrypted** zip: `JM<ID> <Title>.zip` with entries `JM<ID> <Index>[ <Chapter Title>].pdf`, zero-padded so alphabetical order after extraction matches reading order. The zip itself has no password; the reader prompts for the password on each chapter PDF.
- When duplicate or missing server-side chapter numbers cause collisions, output directory and chapter PDF indices increment sequentially to remain unique and preserve reading order; `uid` mode also uses isolated chapter directories to avoid reusing images from a prior chapter sharing the same title. Chapter metadata in download results retains the original server-side index.
- Each page converts pixel dimensions to physical size uniformly using `pdf_dpi` (`page_width = pixel_width / DPI * 72`), without pixel scaling during download or assembly: pages in the PDF retain the source images' native resolution, so quality ceiling is determined by the images provided by the site.
- Each page undergoes only one lossy encoding pass: fetch raw server bytes (saved losslessly) → descramble → JPEG (`image_quality`, 4:4:4) → embedded directly as PDF image data without an extra re-encoding generation. Raise `image_quality` to `98`/`100` (roughly `+30%`/`+50%` larger) for higher fidelity; source image resolution itself cannot be raised via config.
- Per-chapter PDF limits check `chapter_max_file_size`: assembled bytes are accumulated after encoding (JPEG 4:4:4 / q95 may be larger than source WebP); exceeding the cap aborts that chapter without writing it to disk while packing the remaining chapters, and the info node notes `N 章未打包` (N chapters omitted). This is a **per-chapter** limit, so total zip size grows with chapter count without an aggregate cap; legacy key `[jm].max_file_size` is obsolete (falls back to default 100)—switch to `chapter_max_file_size`.
- Assembly runs chapter by chapter: a chapter's pages are freed once its PDF is written, leaving only completed chapter PDF bytes in memory awaiting zipping; peak memory ≈ one chapter's pages + completed chapter PDFs.
- The password appears only in the forward node; the summary written to history states only "password in forward node", so later AI turns know what was sent without echoing the password.
- Zip is kept out of the forward: files inside forward nodes fail to download in QQ clients (verified 2026-10-01), so sending the zip as a standalone file message after the forward ensures normal downloads; in group chats the same zip consequently appears in the group file list.
- When the forward itself is explicitly rejected, it falls back to two plain messages (info, password), and the zip is still sent separately; the password message is recorded in history only as "PDF解密密码已单独发送" (PDF decryption password sent separately) without repeating the summary. If the standalone file upload also fails, an additional notice "zip 上传失败" (zip upload failed) is sent and recorded in history (if forward delivery was uncertain, the notice avoids claiming info and password arrived). History summaries only note the file is "sent separately afterward", while a successful `send_group_file` appends its own `[文件] …` entry, allowing history to distinguish whether the file actually went out.
- On uncertain delivery (`delivery_uncertain`) or file transfer error (`file_transfer_error`), info/password and the forward **are not resent via fallback**: in both cases the forward may already have been delivered, and retrying with a different action would cause real duplicate messages (matching Bilibili sender semantics). The zip file is a separate message that has never been sent yet, so it still attempts standalone delivery; if the file delivery itself has an uncertain outcome, the error is raised directly without retrying.
- The fallback path sends the password as a plain message (when forwards fail, this is the only way the user can receive the password), so that message body also enters the local INFO log's content summary, whereas the forward-node path does not. Passwords never enter history summaries or user-visible plain text outside the forward card.
- If zero chapter PDFs succeed (all exceed per-chapter limit, or no pages downloaded), only two nodes—info and status notice—are sent, without password or file; the info omits zip size since no zip exists.
- When an album ID does not exist or the API is unavailable, sends a one-line `JM 提取失败：<原因>` (JM extraction failed: <reason>) and logs exception type and traceback; when IDs and links appear together, takes the first in message order, and malformed share card segments are skipped individually.
- Beyond auto-extraction, the `jm_book` tool lets the AI handle IDs on demand: `output_mode=send` (default, equivalent to auto-extraction), `uid` (downloads and **merges all chapters into a single unencrypted PDF** registered as an attachment UID for `file_analysis_agent` to inspect via `extract_pdf` / `describe_pdf_page`, without sending messages or zipping), and `info` (returns album metadata only without downloading).
- `info_agent`'s `jm_search` tool queries album lists with three `mode` options: `search` (keyword search; `target` narrows to site/title/author/tag/character, or pass a pure numeric ID directly), `browse` (category browsing without keywords), and `ranking` (daily/weekly/monthly charts using `time_range`, sorted by views). All three share `genre`, `page`, and `n` (default 5, max 20); `search` / `browse` also support `sort` (latest/views/images/likes/rating/comments) and `time_range`; `sub_genre` must be paired with `genre`, is supported only by the web endpoint, and returns the failure reason directly if blocked by anti-bot protection. Returns only ID, title, author, category, and update time without downloading or sending. Queries reuse the same `[jm]` config (proxy, `request_timeout`, `session_dir`) and are **unaffected** by `auto_extract_enabled` (which governs only the auto-extraction pipeline).
- Image downloading, descrambling, and PDF assembly run in a dedicated thread pool so the event loop is never blocked. Cancelling extraction stops awaiting without forcefully killing synchronous threads mid-write; once threads finish, the task directory is cleaned up even if the Bot's event loop has already closed, avoiding leftover raw images or unencrypted PDFs. Downloads themselves are bounded by `request_timeout` / `image_timeout` and jmcpy's multi-endpoint retries.
- Works without login by default; when jmcpy login is needed (e.g., account-gated content), save the session using jmcpy's own workflow and point `session_dir` to that directory, or set `JMCPY_HOME` while leaving `session_dir` empty. Directory values are trimmed; explicit `session_dir` takes precedence over the environment variable.
- Comply with local laws and target site terms of service, and process only content you are authorized to access.

---

Auto-extraction scheduling notes:
- Slash commands have higher priority than auto-processing pipelines; matching a command dispatches it directly and ends further processing for that turn without triggering auto-extraction or AI auto-reply. Command inputs and outputs are written to history so later AI turns can read them.
- Within a single message, auto-processing pipelines detect registered pipelines—such as Bilibili, Douyin, arXiv, GitHub, and JM—in parallel.
- When multiple pipelines match, all matched results are processed in parallel; normally a single message matches only one pipeline, so no manual priority order is maintained.
- Info messages, image cards, files, or video summaries sent by auto-extraction are written into message history via the unified sender, and local media/files are automatically registered as session attachment UIDs before entering AI auto-reply, allowing the AI to read the freshly extracted results.
- Pipeline implementations live in `src/Undefined/skills/pipelines/` and reload automatically per `[skills]` hot-reload settings. See the [Auto-Processing Pipeline Development Guide](pipelines.md) to build new pipelines.

---

### 4.22 `[code_delivery]` Code Delivery Agent

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `enabled` | `true` | Enable Code Delivery Agent | |
| `task_root` | `data/code_delivery` | Task root directory | |
| `docker_image` | `ubuntu:24.04` | Docker image | |
| `container_name_prefix` | `code_delivery_` | Container name prefix | |
| `container_name_suffix` | `_runner` | Container name suffix | |
| `default_command_timeout_seconds` | `0` | Default command timeout; `0` = unlimited | Internally falls back to 600s if field is missing |
| `max_command_output_chars` | `20000` | Command output truncation threshold | |
| `default_archive_format` | `zip` | Archive format | `zip/tar.gz` only; invalid falls back to `zip` |
| `max_archive_size_mb` | `200` | Max archive size | |
| `cleanup_on_finish` | `true` | Clean up containers and directories on task completion | |
| `cleanup_on_start` | `true` | Clean up leftover containers and directories on startup | |
| `llm_max_retries_per_request` | `5` | Consecutive LLM failure threshold (reserved) | |
| `notify_on_llm_failure` | `true` | Whether to notify on consecutive failures (reserved) | |
| `container_memory_limit` | `""` | Docker `--memory` | Empty means unlimited |
| `container_cpu_limit` | `""` | Docker `--cpus` | Empty means unlimited |
| `command_blacklist` | Built-in dangerous command list | Command blacklist (supports wildcards) | Runtime checks both `fnmatch` and substring matching |

---

### 4.23 `[webui]`

| Field | Default | Description |
|---|---:|---|
| `url` | `127.0.0.1` | WebUI listen address |
| `port` | `8787` | WebUI port (`1..65535`) |
| `password` | `changeme` | WebUI login password |
| `autostart_bot` | `false` | Whether WebUI auto-starts the bot process on launch |
| `check_updates` | `true` | Whether to check GitHub official releases in the background when opening WebUI |
| `stop_timeout_seconds` | `0` | Graceful stop deadline (seconds) for stopping the Bot; `0` waits for natural exit, positive integer force-kills after timeout |

Key behaviors:

- Default password `changeme` forbids login and must be changed first; explicitly writing `password = "changeme"` also keeps default-password mode active.
- When unconfigured or empty, falls back to the default password and marks "default-password mode".
- Changing `webui.url` / `webui.port` requires restarting the WebUI process to rebind the listen address and port.
- `webui.password` immediately refreshes Management's login password once the config loads successfully, without restarting WebUI.
- Login sessions are persisted in `data/cache/webui_sessions.json` and remain valid across WebUI restarts; changing `webui.password` (including direct file edits followed by a restart) invalidates all old sessions.
- `webui.autostart_bot` controls whether the bot auto-starts on the next WebUI launch; changing it does not immediately start or stop the running bot process.
- `check_updates` supports hot reload; disabling it only stops automatic checks on page load—manual checks on the Overview page remain available.
- `stop_timeout_seconds` supports hot reload: the next stop operation reads the new value, while an in-progress stop keeps the deadline from when it began. The Stop button, WebUI shutdown, and pre-update stop share this deadline; request cancellation also waits for child process cleanup to settle. Waiting naturally covers model calls, downloads, replies, and history flushing; if setting a positive integer, ensure it covers actual shutdown time because force-killing on timeout may skip pending disk flushes. Environment variable is `WEBUI_STOP_TIMEOUT_SECONDS`, with explicit TOML taking precedence.
- When `autostart_bot=true`, running `uv run Undefined-webui` automatically starts the bot process without clicking Start manually; it does not conflict with the post-update restart auto-recovery mechanism (`pending_bot_autostart` marker).
- `uv run deploy up` writes `autostart_bot = false` in both `container` and `host` modes so you can finish configuration and QQ login after deployment before clicking "Start Bot" in WebUI.
- Automatic update checks run asynchronously after WebUI authentication succeeds without blocking or interrupting the page. GitHub Release queries are cached in-process for 15 minutes; concurrent checks share a single in-flight task, and query failures do not trigger per-caller retries.
- Auto-update supports only official `origin`, local `main`, and a clean working tree; after confirmation, it fast-forwards precisely to the latest official Release tag rather than pulling unreleased `main` commits ahead of that tag.

---

### 4.24 `[weixin]` WeChat ClawBot / iLink Private Chat

| Field | Default | Description |
|---|---:|---|
| `enabled` | `false` | WeChat iLink master switch; makes no network connections when disabled |
| `state_dir` | `data/weixin` | Directory for sensitive credentials, cursors, bindings, quarantine, and audit state |
| `long_poll_timeout_seconds` | `35.0` | Single-message long-poll timeout |
| `stale_token_pause_seconds` | `3600.0` | Pause duration after token-invalidated notice |
| `retry_delay_seconds` | `2.0` | Retry interval for normal failures |
| `failure_backoff_seconds` | `30.0` | Backoff duration after consecutive failures |
| `failures_before_backoff` | `3` | Consecutive failure threshold before entering long backoff |
| `media_max_size_mb` | `100` | Single media size limit |
| `media_upload_attempts` | `3` | Max upload attempts on transient network or server errors; range `1..10` |
| `media_upload_concurrency` | `3` | Max concurrent media uploads within a single multi-item message; range `1..8` |
| `multi_item_messages_enabled` | `true` | Prefer iLink multi-item messages to emulate WeChat merged forwards |
| `multi_item_max_items` | `10` | Max items per multi-item message, range `1..20`; excess items split into ordered batches |
| `login_session_ttl_seconds` | `300.0` | QR login session TTL |
| `privileged_confirmation_ttl_seconds` | `300.0` | Admin identity secondary confirmation TTL |
| `pending_max_records` | `100` | Max quarantine records for unknown senders |
| `audit_max_records` | `1000` | Max account management audit records |

Key behaviors:
- Modifying this section requires restarting the main Bot process; QR code login can only be initiated explicitly from an authenticated management page or Runtime API.
- Each WeChat account binds to a logical QQ identity, sharing private chat permissions, history, cognitive memory, and model preferences; the physical reply target is `wechat:<logical QQ>`.
- `messages.send_voice` explicitly sends audio attachments as native voice messages; source audio such as WAV is normalized by FFmpeg and encoded to Tencent SILK, so `ffmpeg` must be available in `PATH` on the host. Ordinary attachment tags are not automatically converted to voice.
- iLink has no QQ merged-forward card protocol contract. With multi-item mode enabled by default, forward nodes are packed in order into one or more `sendmessage.item_list` requests; if upstream explicitly rejects that structure, it automatically falls back to item-by-item delivery, whereas uncertain failures like timeouts are never retried to prevent duplicate messages. Set `multi_item_messages_enabled=false` to force item-by-item mode.
- Unmatched senders are quarantined before entering commands, history, or AI; quarantine records do not store message bodies.
- `state_dir` contains login credentials and must not be committed to version control or exposed via static file serving.

See [WeChat iLink Integration](wechat-ilink.md) for details.

---

### 4.24.1 chiliarch Native Collaboration Channel

chiliarch has no primary config entries and reads no `CHILIARCH_*` environment variables. It activates automatically when the pairing database `data/chiliarch/client.db` exists and deactivates automatically when deleted; changes are also detected at runtime, independent of `api.enabled`. Pairing does not modify `config.toml`. See [chiliarch](chiliarch.md) for integration steps.

### 4.25 `[api]` Runtime API / OpenAPI

| Field | Default | Description |
|---|---:|---|
| `enabled` | `true` | Whether to enable main-process Runtime API |
| `host` | `127.0.0.1` | Runtime API listen address |
| `port` | `8788` | Runtime API port (`1..65535`) |
| `auth_key` | `changeme` | Header auth key (`X-Undefined-API-Key`) |
| `openapi_enabled` | `true` | Whether to expose `/openapi.json` |
| `tool_invoke_callback_use_proxy` | `false` | Whether Runtime tool-invoke callbacks to external URLs use the proxy in `[proxy]` |

Key behaviors:
- Runtime API runs only in the main `Undefined` process; WebUI calls it via a backend proxy.
- WebUI automatically reads `api.auth_key` from `config.toml` and forwards it without exposing the key in the frontend.
- Default key `changeme` is for initial development only; be sure to replace it in production.

See [docs/openapi.md](openapi.md) for details.

---

### 4.26 `[cognitive]` Cognitive Memory

### 4.26.1 Root Configuration

| Field | Default | Description |
|---|---:|---|
| `enabled` | `true` | Enable cognitive memory |
| `bot_name` | `Undefined` | Bot name used in historian rewriting |

### 4.26.2 `[cognitive.vector_store]`

| Field | Default | Description |
|---|---:|---|
| `path` | `data/cognitive/chromadb` | Chroma storage directory |
| `scheduler_foreground_burst` | `8` | Chroma foreground consecutive processing cap; once reached, yields one execution slot if maintenance/background tasks are pending. Restart required |

### 4.26.3 `[cognitive.query]`

| Field | Default | Description |
|---|---:|---|
| `auto_top_k` | `3` | Auto-injection retrieval count |
| `auto_scope_candidate_multiplier` | `2` | Per-scope candidate expansion multiplier during auto-injection (candidates ≈ `auto_top_k * multiplier`) |
| `auto_current_group_boost` | `1.15` | Extra weighting factor for current-group hits during group chat auto-retrieval |
| `auto_current_private_boost` | `1.25` | Extra weighting factor for current-private-chat hits during private chat auto-retrieval |
| `enable_rerank` | `true` | Whether to enable reranking for cognitive retrieval; multi-message batches during auto-injection retrieve per message first, then rerank with the full-batch query |
| `recent_end_summaries_inject_k` | `30` | Number of recent `end` summaries injected; `0` disables |
| `time_decay_enabled` | `true` | Whether to enable time-decay weighting |
| `time_decay_half_life_days_auto` | `14.0` | Half-life for auto-injection scenarios |
| `time_decay_half_life_days_tool` | `60.0` | Half-life for tool retrieval scenarios |
| `time_decay_boost` | `0.2` | Time weighting strength |
| `time_decay_min_similarity` | `0.35` | Similarity threshold for applying time weighting |
| `tool_default_top_k` | `12` | Default top-k for tool invocations |
| `profile_top_k` | `8` | Profile retrieval top-k |
| `rerank_candidate_multiplier` | `3` | Candidate multiplier (`top_k * multiplier`) |

### 4.26.4 `[cognitive.historian]`

| Field | Default | Description |
|---|---:|---|
| `recent_messages_inject_k` | `12` | Number of recent messages injected for the historian |
| `recent_message_line_max_len` | `240` | Max characters per recent message |
| `source_message_max_len` | `800` | Max characters for the current triggering message |
| `poll_interval_seconds` | `1.0` | Polling interval when no runnable stage is ready; minimum `0.1`s, woken early on stage completion |
| `stale_job_timeout_seconds` | `300.0` | Timeout threshold for recovering stale `processing` jobs at startup and polling; excludes currently active tasks, and unrecovered tasks still occupy entity order |
| `max_concurrency` | `4` | Max concurrently executing historian stages (min `1`); event processing and profiles for different entities can run concurrently, while waiting on the same entity does not consume slots; restart required |

### 4.26.5 `[cognitive.profile]`

| Field | Default | Description |
|---|---:|---|
| `path` | `data/cognitive/profiles` | Profile storage directory |
| `revision_keep` | `5` | Number of historical revisions retained |

### 4.26.6 `[cognitive.queue]`

| Field | Default | Description |
|---|---:|---|
| `path` | `data/cognitive/queues` | Queue directory |
| `failed_max_age_days` | `30` | Retention days for failed files |
| `failed_max_files` | `500` | Max number of failed files |
| `failed_cleanup_interval` | `100` | Trigger cleanup every N dispatched stages; `0` disables |
| `job_max_retries` | `3` | Cumulative auto-retry limit per job; stage transitions do not count, succeeded targets are not redone, and exhaustion marks the job failed and unblocks subsequent updates for the same entity |

---

### 4.27 `[memes]` Meme Library

The background queue recovers stale `processing` jobs older than 300 seconds on startup and during polling, excluding currently in-flight tasks; a quick restart after an abnormal exit also recovers once jobs expire. Graceful stop waits for in-flight tasks to finish; see [Meme Library](memes.md) for details.

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `enabled` | `true` | Whether to enable the global meme library | When off, disables auto-ingestion and `memes.*` tools |
| `query_default_mode` | `"hybrid"` | Default search mode: `keyword` / `semantic` / `hybrid` | Invalid values fall back to `hybrid` |
| `max_source_image_bytes` | `512000` | Max source image size (bytes) allowed for ingestion processing | `<=0` falls back to `512000` |
| `blob_dir` | `data/memes/blobs` | Original image persistence directory | Restart recommended on path change |
| `preview_dir` | `data/memes/previews` | Preview image directory (GIF first-frame extraction) | Restart recommended on path change |
| `db_path` | `data/memes/memes.sqlite3` | SQLite metadata path | Restart recommended on path change |
| `vector_store_path` | `data/memes/chromadb` | Chroma vector index directory | Restart recommended on path change |
| `queue_path` | `data/memes/queues` | Background job queue directory | Restart recommended on path change |
| `max_items` | `10000` | Max meme entries | `<=0` falls back to `10000` |
| `max_total_bytes` | `5368709120` | Max total disk usage for memes (bytes) | `<=0` falls back to `5368709120` |
| `allow_gif` | `true` | Whether to allow GIF ingestion | |
| `gif_analysis_mode` | `"grid"` | GIF animation analysis mode: `"grid"` (grid collage), `"multi"` (multi-image frames), `"first_frame"` (first frame only) | Invalid values fall back to `"grid"` |
| `gif_analysis_frames` | `6` | Number of frames sampled from a GIF for model recognition | `<=0` falls back to `6` |
| `auto_ingest_group` | `true` | Whether to automatically process group chat images | |
| `auto_ingest_private` | `true` | Whether to automatically process private chat images | |
| `keyword_top_k` | `30` | Keyword candidate retrieval count | `<=0` falls back to `30` |
| `semantic_top_k` | `30` | Semantic candidate retrieval count | `<=0` falls back to `30` |
| `rerank_top_k` | `20` | Rerank candidate count | `<=0` falls back to `20` |

Notes:
- Meme ingestion uses a two-stage LLM pipeline:
  1. Determine whether the image is a meme
  2. Generate plain-text description and tags for approved images
- If stage 1 fails, it is treated as "not a meme" and discarded (for network or rate-limit errors, the system automatically retries in the background).
- For GIF analysis, `"grid"` mode arranges sampled frames side-by-side in a grid image to reduce billing units, whereas `"multi"` mode passes each frame as an independent image to the multimodal LLM.
- Stage 2 does not perform OCR; vector storage and retrieval text use only plain-text `description + tags + aliases`.
- Identical image content is ingested serially by `SHA256` within a single process to avoid duplicate concurrent writes.
- If ingestion fails while writing source records or vector indices, written metadata and local files are rolled back to prevent orphaned records.
- Memes and regular images share the same image `uid` semantics. A `uid` returned by search can be passed either to `memes.send_meme_by_uid` or directly in `<attachment uid="..."/>`.
- Search modes:
  - `keyword`: runs only SQLite FTS / LIKE keyword search; whitespace-split Chinese and English keywords participate in FTS matching
  - `semantic`: runs only Chroma semantic search
  - `hybrid`: recalls from both keyword and semantic search, then merges and reranks per config
- Keyword search splits query terms on whitespace to build FTS phrases, so Chinese tags, aliases, or descriptive terms are also recalled via FTS.
- `query_default_mode` only affects the default when `memes.search_memes` omits `query_mode`.

### 4.28 `[naga]` Naga External Gateway Integration

> **⚠️ This feature is intended for advanced NagaAgent integration scenarios and is not recommended for general users.**

When enabled, allows NagaAgent to send callback messages to QQ groups/users through a binding approval mechanism. The shared secret consistently uses `Authorization: Bearer {naga.api_key}`, while `messages/send` and `unbind` additionally verify `bind_uuid + naga_id + delivery_signature`.

**Layered Switches**:

| Switch | Scope | Default |
|------|---------|--------|
| `[features].nagaagent_mode_enabled` | Process master gate: whether NagaAgent AI capabilities (prompts/tools) are enabled | `false` |
| `[naga].enabled` | Process master gate: external gateway integration (callback API, `/naga` command, binding management) | `false` |
| `[naga].mode` + group/private lists | Session-level policy: decides per group/private chat once master gates are open | `off` |

- External gateway **endpoint registration** takes effect only when `[api].enabled = true`, `[features].nagaagent_mode_enabled = true`, and `[naga].enabled = true` are all satisfied.
- If you only need NagaAgent's Q&A capabilities without external callback integration, enable `nagaagent_mode_enabled` alone.
- When `nagaagent_mode_enabled = false`, all Naga features are forcibly disabled regardless of `naga.enabled` or allow/block lists.
- The AI side (prompts / `naga_code_analysis_agent`) and external gateway (`/naga`, bindings, delivery) share the same `mode` lists.
- Session policy semantics align with `[access]`; see [access-control.md](access-control.md) for details.

| Field | Default | Description | Constraints / Fallback |
|---|---:|---|---|
| `enabled` | `false` | Whether to enable external gateway integration | Also requires `nagaagent_mode_enabled` |
| `api_url` | `""` | Naga server API URL | When empty, cannot submit bind requests / revoke sync remotely |
| `api_key` | `""` | Undefined ↔ Naga shared key | Callback endpoints authenticate via `Authorization: Bearer` |
| `use_proxy` | `false` | Whether external requests to the Naga server use the proxy in `[proxy]` | |
| `moderation_enabled` | `true` | Whether to enable moderation on outbound Naga messages | When disabled, `messages/send` skips moderation and returns `moderation.status=skipped_disabled` |
| `mode` | `"off"` | Session-level policy: `off` / `blacklist` / `allowlist` | Invalid values fall back to `off` |
| `allowed_group_ids` | `[]` | Group allowlist | Active in `allowlist` only; **empty = deny all groups** (fail closed, stricter than `[access]`) |
| `blocked_group_ids` | `[]` | Group blocklist | Active in `blacklist` only |
| `allowed_private_ids` | `[]` | Private chat allowlist | Active in `allowlist` only; **empty = deny all private chats** (fail closed) |
| `blocked_private_ids` | `[]` | Private chat blocklist | Active in `blacklist` only |

**Session Policy Rules**:
- `mode=off`: no list filtering; once master gates are open, all group/private chats can use the corresponding capabilities
- `mode=blacklist`: blocks only `blocked_group_ids` / `blocked_private_ids`
- `mode=allowlist`: permits only `allowed_*`; an empty list in a dimension **denies everything** in that dimension (fail closed)
- Private list check: if the caller identifies the current user as superadmin, the private list is bypassed (hardcoded in the current implementation, **not** controlled by `[access].superadmin_bypass_*`); group chats have no superadmin bypass
- Behavior on policy denial varies by entrypoint:
  - Slash command `/naga`: command is hidden and silently ignored (also omitted from `/help`), **without** returning an HTTP error
  - Runtime API `/api/v1/naga/*` (e.g., `messages/send`): HTTP 403 with error message `naga policy denied`
- `/api/v1/naga/*` endpoints are registered (process-wide) only when `api.enabled`, `nagaagent_mode_enabled`, and `naga.enabled` are all enabled
- When Runtime API is disabled, the `/naga` command is also hidden from `/help`

**Compatibility Migration**:
- Legacy field `allowed_groups` is still readable, merged into `allowed_group_ids`, and logs a deprecation warning
- If `mode` is not explicitly set while `allowed_groups` exists, automatically sets `mode=allowlist`
- Note: both legacy empty `allowed_groups` and current `allowlist` + empty `allowed_group_ids` deny all groups; to allow all, use `mode=off`

**Data Storage**: Binding data is persisted in `data/naga_bindings.json` with `chmod 600` automatically applied on Unix.

Changes to `naga.*` require restarting the process to take effect.

---

## 6. Hot Reload & Restart Boundaries

### 5.1 Watched Hot-Reload Targets
- `config.toml`
- `config.local.json`

### 5.2 Explicitly "Restart-Required" Fields
Changes to the following are logged as "restart required to take effect":

- `logging.level`
- `logging.file_path`
- `logging.max_size_mb`
- `logging.backup_count`
- `logging.tty_enabled`
- `onebot.ws_url`
- `onebot.token`
- `webui.url`
- `webui.port`
- `api.*` (`enabled/host/port/auth_key/openapi_enabled`)
- `memes.blob_dir`
- `memes.preview_dir`
- `memes.db_path`
- `memes.vector_store_path`
- `memes.queue_path`
- `naga.*` (`enabled/api_url/api_key/use_proxy/moderation_enabled/mode/allowed_group_ids/blocked_group_ids/allowed_private_ids/blocked_private_ids`)
- `models.embedding` / `models.embedding.features.*` / `models.rerank` (embedding and rerank runtimes are built at startup; hot reload only warns that a restart is required)

Management's WebUI settings take effect per [§4.23](#423-webui): password and update-check toggle hot-reload, while the autostart toggle controls the next startup. Bot runtime logs may still list `webui.password` / `webui.autostart_bot` under restart hints, which does not mean Management must restart to use the new password.

### 5.3 Explicitly "Hot-Applied" Fields

- `webui.password` / `webui.check_updates` / `webui.stop_timeout_seconds` (refreshes Management login password, update-check toggle, and graceful stop deadline for the next stop)
- `core.group_llm_queue_max_pending` (next normal group-chat LLM enqueue uses the new cap; keeps already accepted requests and retries)
- `onebot.file_send_mode` / `onebot.file_send_host` (new deliveries read a snapshot; in-progress deliveries and existing URL lifetimes are unchanged)
- Model dispatch intervals / model names / model pool changes (refreshes queue intervals)
- `models.search.model_name` / `models.search.queue_interval_seconds` (refreshes queue interval)
- Non-queue fields of `models.summary` / `models.historian` / `models.search` refresh AI runtime config without reconstructing chat, vision, or agent model clients; hot reloading `models.summary` rebuilds the summary service so `/summary`/`/sum` and `SummaryService` (e.g., `/bugfix`) immediately use the dedicated summary model config, while `summary_agent` invoked by main AI always uses `models.agent` (and the agent pool).
- `[reply_judge]` / `[message_polish]` (including their `mode` and allowlist/blacklist fields), `core.process_every_message_mode` / `process_every_message_allowed_group_ids` / `process_every_message_blocked_group_ids`, `group_models` across all 11 LLM models, `private_models` across the 9 private-chat-capable LLM models, and the model override sections (`models.reply_judge`, `models.reply_judge.reviewers`, `models.silent_memory`, `models.message_polish`, `models.naga`) hot-apply without restarting; changes to `queue_interval_seconds`, `model_name`, `group_models`, or `private_models` also refresh queue intervals.

#### Message Summary Model Routing (Commonly Confused)

| Entry Point | Model Config Used | Uses Agent / Tools? |
|------|----------------|---------------------|
| `/summary`, `/sum` slash commands | `[models.summary]`, falling back to `[models.agent]` when unconfigured | No: fetches history programmatically and calls summary model directly (queue `call_type=message_summary`) |
| Main AI invoking `summary_agent` | `[models.agent]` (and agent model pool) | Yes: Agent fetches via `fetch_messages` tool then summarizes |
| Paths using `SummaryService` such as `/bugfix` | Same as `/summary` (summary model) | No |

Therefore: **configuring `[models.summary]` alone affects only slash commands and `SummaryService`, and does not change `summary_agent` inside main AI conversations.** If you want in-conversation summarization to use a dedicated model as well, adjust `[models.agent]` or the model pool rather than only `[models.summary]`.
- `render.browser_max_concurrency` rebuilds the render concurrency semaphore once current render tasks become idle.
- `automations.max_concurrent` immediately adjusts the automation concurrency gate; lowering the cap does not cancel already-running workflows.
- `skills.intro_autogen_*` (refreshes agent intro generator config)
- `skills.tool_search_*` (refreshes on-demand tool loading config for subsequent new `ask()` calls of main AI)
- `lxmusic2api.base_url` / `lxmusic2api.api_key` (refreshes subsequent music requests and `music.*` tool visibility)
- `search.searxng_url` (refreshes search client)
- `search.priority` / `search.ai_search_enabled` / `search.deepseek_search_enabled` / `search.deepseek_fetch_enabled` / `search.fetch_priority` / `search.deepseek.*` / `search.firecrawl_search_enabled` / `search.firecrawl.*` update with runtime config for subsequent `web_agent` tool exposure, prompt priority, and `crawl_webpage` routing; no restart needed.
- `api.tool_invoke_callback_use_proxy` updates with runtime config for subsequent Runtime tool invoke callbacks.
- `use_proxy` in feature and model sections updates with runtime config; model requesters clear their client cache so subsequent requests select connectivity using the new toggle and `[proxy]` addresses.
- `skills.hot_reload*` (restarts the skills hot-reload task)
- `skills.hot_reload_interval/debounce` (restarts the config hot-reload watcher itself)

When the config watcher starts or restarts, it re-reads and applies the latest file before resuming polling; edits saved while switching watchers are also caught up and applied. An old watcher receiving a stop signal never initiates another reload, and rapid consecutive edits to watch intervals keep only a single watcher task using the latest parameters. On read failure, the last valid configuration is preserved and the watcher keeps running so saving a fixed file reloads cleanly.

### 5.4 Other Fields
- The `Config` object itself is updated.

### 5.5 Visibility of Hot-Reload Failures

TOML syntax errors, encoding errors, or read failures abort the reload attempt and retain the complete last valid configuration, including allowlists, Runtime API keys, and WebUI passwords; even deleting the loaded config file does not revert to defaults. Fixing and saving the file again restores normal reloading. `strict=False` only relaxes required-field validation and never allows a corrupted file to be loaded as an empty configuration.

A running WebUI refreshes settings directly from this validated `Config` snapshot without re-reading the file; even if the file is later corrupted or deleted by another process, the password will not reset to default. Standalone WebUI settings loading on first launch still permits showing the setup page with defaults, though logging in with the default password remains forbidden.

Hot reload applies updates in place field by field on the shared `Config` instance with no `await` in between, so readers on the same event loop never see a half-updated object in a single read; multiple reads across `await` points may fall before and after an update, so fetch all required fields in one read when a strictly consistent snapshot is needed.

The apply phase is isolated per step: an exception in one step does not abort subsequent steps; each failed step logs at `error` level (`热更新步骤失败` / hot-reload step failed), followed by a summary stating "hot reload did not fully take effect (runtime state out of sync with config.toml)". Asynchronous steps (skills hot reload, automation concurrency, config watcher restart) use strongly-referenced tracked background tasks whose exceptions also log at `error` level (`热更新后台任务失败` / hot-reload background task failed). Exceptions in config subscriber callbacks log the failed callback names while remaining callbacks proceed.

Failed sync callbacks, apply steps, and background tasks retain their pending changes. Saving the same config again after fixing the underlying cause retries them without needing to alter a field to another value first; old background failures already superseded by newer configs will not replay stale values. Therefore, if you see those apply-failure logs, fix the root cause and re-save the config—or restart the process if needed.
- Whether a given feature reflects changes "immediately" depends on whether the module reads config on every use or caches it at startup.
- For behaviors you are unsure about, check the logs after editing and restart the process if necessary.

---

## 7. Legacy & Hidden Compatibility Fields

- `models.<x>.deepseek_new_cot_support`: legacy thinking compatibility switch.
- `[core].keyword_reply_enabled`: legacy location; migrating to `[easter_egg]` is recommended.
- `[bilibili].sessdata`: legacy field; migrating to full `cookie` is recommended.
- `[proxy].use_proxy` / `USE_PROXY`: removed; use per-feature or per-model `use_proxy` instead (all default to `false`).
- `api_endpoints.jkyai_base_url`, `api_endpoints.seniverse_base_url`, `weather.api_key`: still supported in code, omitted from the template.

---

## 8. Environment Variable Fallbacks (Migration Guide)

Although writing everything into `config.toml` is recommended, environment variable fallbacks remain supported. Rules:

1. Environment variables are read **only when TOML / `from_mapping` does not provide the corresponding field**.
2. `[配置]` warnings may be logged when env fallback triggers; migrating to TOML is recommended.
3. The authoritative registry is maintained in `src/Undefined/config/env_registry.py`; keep this table synchronized when modifying the registry.

<!-- env-registry:begin -->

The following environment variables act as fallbacks when **the corresponding TOML field is missing**.
See `src/Undefined/config/env_registry.py` for the full registry.

#### `access`

| TOML Path | Environment Variable |
|-----------|----------|
| `access.allowed_group_ids` | `ALLOWED_GROUP_IDS` |
| `access.allowed_private_ids` | `ALLOWED_PRIVATE_IDS` |
| `access.blocked_group_ids` | `BLOCKED_GROUP_IDS` |
| `access.blocked_private_ids` | `BLOCKED_PRIVATE_IDS` |
| `access.mode` | `ACCESS_MODE` |

#### `api`

| TOML Path | Environment Variable |
|-----------|----------|
| `api.tool_invoke_callback_use_proxy` | `API_TOOL_INVOKE_CALLBACK_USE_PROXY` |

#### `api_endpoints`

| TOML Path | Environment Variable |
|-----------|----------|
| `api_endpoints.jkyai_base_url` | `JKYAI_BASE_URL` |
| `api_endpoints.xxapi_base_url` | `XXAPI_BASE_URL` |

#### `attachments`

| TOML Path | Environment Variable |
|-----------|----------|
| `attachments.use_proxy` | `ATTACHMENTS_USE_PROXY` |
| `attachments.remote_download_allow_private_origins` | `ATTACHMENTS_REMOTE_DOWNLOAD_ALLOW_PRIVATE_ORIGINS` |

#### `arxiv`

| TOML Path | Environment Variable |
|-----------|----------|
| `arxiv.use_proxy` | `ARXIV_USE_PROXY` |

#### `bilibili`

| TOML Path | Environment Variable |
|-----------|----------|
| `bilibili.use_proxy` | `BILIBILI_USE_PROXY` |

#### `core`

| TOML Path | Environment Variable |
|-----------|----------|
| `core.admin_qq` | `ADMIN_QQ` |
| `core.bot_qq` | `BOT_QQ` |
| `core.forward_proxy_qq` | `FORWARD_PROXY_QQ` |
| `core.process_every_message_allowed_group_ids` | `PROCESS_EVERY_MESSAGE_ALLOWED_GROUP_IDS` |
| `core.process_every_message_blocked_group_ids` | `PROCESS_EVERY_MESSAGE_BLOCKED_GROUP_IDS` |
| `core.process_every_message_mode` | `PROCESS_EVERY_MESSAGE_MODE` |
| `core.superadmin_qq` | `SUPERADMIN_QQ` |

#### `features`

| TOML Path | Environment Variable |
|-----------|----------|
| `features.pool_enabled` | `MODEL_POOL_ENABLED` |

#### `github`

| TOML Path | Environment Variable |
|-----------|----------|
| `github.use_proxy` | `GITHUB_USE_PROXY` |

#### `history`

| TOML Path | Environment Variable |
|-----------|----------|
| `history.max_records` | `HISTORY_MAX_RECORDS` |

#### `image_gen`

| TOML Path | Environment Variable |
|-----------|----------|
| `image_gen.provider` | `IMAGE_GEN_PROVIDER` |
| `image_gen.use_proxy` | `IMAGE_GEN_USE_PROXY` |

#### `jm`

| TOML Path | Environment Variable |
|-----------|----------|
| `jm.use_proxy` | `JM_USE_PROXY` |

#### `logging`

| TOML Path | Environment Variable |
|-----------|----------|
| `logging.backup_count` | `LOG_BACKUP_COUNT` |
| `logging.file_path` | `LOG_FILE_PATH` |
| `logging.level` | `LOG_LEVEL` |
| `logging.log_thinking` | `LOG_THINKING` |
| `logging.max_size_mb` | `LOG_MAX_SIZE_MB` |
| `logging.tty_enabled` | `LOG_TTY_ENABLED` |

#### `mcp`

| TOML Path | Environment Variable |
|-----------|----------|
| `mcp.config_path` | `MCP_CONFIG_PATH` |

#### `models.agent`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.agent.api_key` | `AGENT_MODEL_API_KEY` |
| `models.agent.api_mode` | `AGENT_MODEL_API_MODE` |
| `models.agent.api_url` | `AGENT_MODEL_API_URL` |
| `models.agent.context_window_tokens` | `AGENT_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.agent.max_tokens` | `AGENT_MODEL_MAX_TOKENS` |
| `models.agent.model_name` | `AGENT_MODEL_NAME` |
| `models.agent.prompt_cache_enabled` | `AGENT_MODEL_PROMPT_CACHE_ENABLED` |
| `models.agent.queue_interval_seconds` | `AGENT_MODEL_QUEUE_INTERVAL` |
| `models.agent.reasoning_effort` | `AGENT_MODEL_REASONING_EFFORT` |
| `models.agent.reasoning_enabled` | `AGENT_MODEL_REASONING_ENABLED` |
| `models.agent.stream_enabled` | `AGENT_MODEL_STREAM_ENABLED` |
| `models.agent.thinking_budget_tokens` | `AGENT_MODEL_THINKING_BUDGET_TOKENS` |
| `models.agent.thinking_enabled` | `AGENT_MODEL_THINKING_ENABLED` |
| `models.agent.thinking_include_budget` | `AGENT_MODEL_THINKING_INCLUDE_BUDGET` |
| `models.agent.thinking_param_enabled` | `AGENT_MODEL_THINKING_PARAM_ENABLED` |
| `models.agent.thinking_tool_call_compat` | `AGENT_MODEL_THINKING_TOOL_CALL_COMPAT` |
| `models.agent.use_proxy` | `AGENT_MODEL_USE_PROXY` |
| `models.agent.reasoning_content_replay` | `AGENT_MODEL_REASONING_CONTENT_REPLAY` |
| `models.agent.responses_force_stateless_replay` | `AGENT_MODEL_RESPONSES_FORCE_STATELESS_REPLAY` |
| `models.agent.responses_tool_choice_compat` | `AGENT_MODEL_RESPONSES_TOOL_CHOICE_COMPAT` |
| `models.agent.system_prompt_as_user` | `AGENT_MODEL_SYSTEM_PROMPT_AS_USER` |

#### `models.chat`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.chat.api_key` | `CHAT_MODEL_API_KEY` |
| `models.chat.api_mode` | `CHAT_MODEL_API_MODE` |
| `models.chat.api_url` | `CHAT_MODEL_API_URL` |
| `models.chat.context_window_tokens` | `CHAT_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.chat.max_tokens` | `CHAT_MODEL_MAX_TOKENS` |
| `models.chat.model_name` | `CHAT_MODEL_NAME` |
| `models.chat.prompt_cache_enabled` | `CHAT_MODEL_PROMPT_CACHE_ENABLED` |
| `models.chat.queue_interval_seconds` | `CHAT_MODEL_QUEUE_INTERVAL` |
| `models.chat.reasoning_effort` | `CHAT_MODEL_REASONING_EFFORT` |
| `models.chat.reasoning_enabled` | `CHAT_MODEL_REASONING_ENABLED` |
| `models.chat.stream_enabled` | `CHAT_MODEL_STREAM_ENABLED` |
| `models.chat.thinking_budget_tokens` | `CHAT_MODEL_THINKING_BUDGET_TOKENS` |
| `models.chat.thinking_enabled` | `CHAT_MODEL_THINKING_ENABLED` |
| `models.chat.thinking_include_budget` | `CHAT_MODEL_THINKING_INCLUDE_BUDGET` |
| `models.chat.thinking_param_enabled` | `CHAT_MODEL_THINKING_PARAM_ENABLED` |
| `models.chat.thinking_tool_call_compat` | `CHAT_MODEL_THINKING_TOOL_CALL_COMPAT` |
| `models.chat.use_proxy` | `CHAT_MODEL_USE_PROXY` |
| `models.chat.reasoning_content_replay` | `CHAT_MODEL_REASONING_CONTENT_REPLAY` |
| `models.chat.responses_force_stateless_replay` | `CHAT_MODEL_RESPONSES_FORCE_STATELESS_REPLAY` |
| `models.chat.responses_tool_choice_compat` | `CHAT_MODEL_RESPONSES_TOOL_CHOICE_COMPAT` |
| `models.chat.system_prompt_as_user` | `CHAT_MODEL_SYSTEM_PROMPT_AS_USER` |

#### `models.embedding`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.embedding.api_key` | `EMBEDDING_MODEL_API_KEY` |
| `models.embedding.api_url` | `EMBEDDING_MODEL_API_URL` |
| `models.embedding.context_window_tokens` | `EMBEDDING_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.embedding.model_name` | `EMBEDDING_MODEL_NAME` |
| `models.embedding.use_proxy` | `EMBEDDING_MODEL_USE_PROXY` |

#### `models.search`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.search.api_key` | `SEARCH_MODEL_API_KEY` |
| `models.search.api_mode` | `SEARCH_MODEL_API_MODE` |
| `models.search.api_url` | `SEARCH_MODEL_API_URL` |
| `models.search.context_window_tokens` | `SEARCH_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.search.max_tokens` | `SEARCH_MODEL_MAX_TOKENS` |
| `models.search.model_name` | `SEARCH_MODEL_NAME` |
| `models.search.prompt_cache_enabled` | `SEARCH_MODEL_PROMPT_CACHE_ENABLED` |
| `models.search.queue_interval_seconds` | `SEARCH_MODEL_QUEUE_INTERVAL` |
| `models.search.reasoning_content_replay` | `SEARCH_MODEL_REASONING_CONTENT_REPLAY` |
| `models.search.reasoning_effort` | `SEARCH_MODEL_REASONING_EFFORT` |
| `models.search.reasoning_enabled` | `SEARCH_MODEL_REASONING_ENABLED` |
| `models.search.responses_force_stateless_replay` | `SEARCH_MODEL_RESPONSES_FORCE_STATELESS_REPLAY` |
| `models.search.responses_tool_choice_compat` | `SEARCH_MODEL_RESPONSES_TOOL_CHOICE_COMPAT` |
| `models.search.stream_enabled` | `SEARCH_MODEL_STREAM_ENABLED` |
| `models.search.system_prompt_as_user` | `SEARCH_MODEL_SYSTEM_PROMPT_AS_USER` |
| `models.search.thinking_budget_tokens` | `SEARCH_MODEL_THINKING_BUDGET_TOKENS` |
| `models.search.thinking_enabled` | `SEARCH_MODEL_THINKING_ENABLED` |
| `models.search.thinking_include_budget` | `SEARCH_MODEL_THINKING_INCLUDE_BUDGET` |
| `models.search.thinking_param_enabled` | `SEARCH_MODEL_THINKING_PARAM_ENABLED` |
| `models.search.thinking_tool_call_compat` | `SEARCH_MODEL_THINKING_TOOL_CALL_COMPAT` |
| `models.search.use_proxy` | `SEARCH_MODEL_USE_PROXY` |

#### `models.historian`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.historian.use_proxy` | `HISTORIAN_MODEL_USE_PROXY` |
| `models.historian.reasoning_content_replay` | `HISTORIAN_MODEL_REASONING_CONTENT_REPLAY` |
| `models.historian.system_prompt_as_user` | `HISTORIAN_MODEL_SYSTEM_PROMPT_AS_USER` |
| `models.historian.thinking_param_enabled` | `HISTORIAN_MODEL_THINKING_PARAM_ENABLED` |

#### `models.image_edit`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.image_edit.use_proxy` | `IMAGE_EDIT_MODEL_USE_PROXY` |

#### `models.image_gen`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.image_gen.use_proxy` | `IMAGE_GEN_MODEL_USE_PROXY` |

#### `models.naga`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.naga.api_key` | `NAGA_MODEL_API_KEY` |
| `models.naga.api_mode` | `NAGA_MODEL_API_MODE` |
| `models.naga.api_url` | `NAGA_MODEL_API_URL` |
| `models.naga.context_window_tokens` | `NAGA_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.naga.max_tokens` | `NAGA_MODEL_MAX_TOKENS` |
| `models.naga.model_name` | `NAGA_MODEL_NAME` |
| `models.naga.prompt_cache_enabled` | `NAGA_MODEL_PROMPT_CACHE_ENABLED` |
| `models.naga.queue_interval_seconds` | `NAGA_MODEL_QUEUE_INTERVAL` |
| `models.naga.reasoning_effort` | `NAGA_MODEL_REASONING_EFFORT` |
| `models.naga.reasoning_enabled` | `NAGA_MODEL_REASONING_ENABLED` |
| `models.naga.stream_enabled` | `NAGA_MODEL_STREAM_ENABLED` |
| `models.naga.thinking_budget_tokens` | `NAGA_MODEL_THINKING_BUDGET_TOKENS` |
| `models.naga.thinking_enabled` | `NAGA_MODEL_THINKING_ENABLED` |
| `models.naga.thinking_include_budget` | `NAGA_MODEL_THINKING_INCLUDE_BUDGET` |
| `models.naga.thinking_param_enabled` | `NAGA_MODEL_THINKING_PARAM_ENABLED` |
| `models.naga.thinking_tool_call_compat` | `NAGA_MODEL_THINKING_TOOL_CALL_COMPAT` |
| `models.naga.use_proxy` | `NAGA_MODEL_USE_PROXY` |
| `models.naga.reasoning_content_replay` | `NAGA_MODEL_REASONING_CONTENT_REPLAY` |
| `models.naga.responses_force_stateless_replay` | `NAGA_MODEL_RESPONSES_FORCE_STATELESS_REPLAY` |
| `models.naga.responses_tool_choice_compat` | `NAGA_MODEL_RESPONSES_TOOL_CHOICE_COMPAT` |
| `models.naga.system_prompt_as_user` | `NAGA_MODEL_SYSTEM_PROMPT_AS_USER` |

#### `models.rerank`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.rerank.api_key` | `RERANK_MODEL_API_KEY` |
| `models.rerank.api_url` | `RERANK_MODEL_API_URL` |
| `models.rerank.context_window_tokens` | `RERANK_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.rerank.model_name` | `RERANK_MODEL_NAME` |
| `models.rerank.use_proxy` | `RERANK_MODEL_USE_PROXY` |

#### `models.security`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.security.api_key` | `SECURITY_MODEL_API_KEY` |
| `models.security.api_mode` | `SECURITY_MODEL_API_MODE` |
| `models.security.api_url` | `SECURITY_MODEL_API_URL` |
| `models.security.context_window_tokens` | `SECURITY_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.security.max_tokens` | `SECURITY_MODEL_MAX_TOKENS` |
| `models.security.model_name` | `SECURITY_MODEL_NAME` |
| `models.security.prompt_cache_enabled` | `SECURITY_MODEL_PROMPT_CACHE_ENABLED` |
| `models.security.queue_interval_seconds` | `SECURITY_MODEL_QUEUE_INTERVAL` |
| `models.security.reasoning_effort` | `SECURITY_MODEL_REASONING_EFFORT` |
| `models.security.reasoning_enabled` | `SECURITY_MODEL_REASONING_ENABLED` |
| `models.security.stream_enabled` | `SECURITY_MODEL_STREAM_ENABLED` |
| `models.security.thinking_budget_tokens` | `SECURITY_MODEL_THINKING_BUDGET_TOKENS` |
| `models.security.thinking_enabled` | `SECURITY_MODEL_THINKING_ENABLED` |
| `models.security.thinking_include_budget` | `SECURITY_MODEL_THINKING_INCLUDE_BUDGET` |
| `models.security.thinking_param_enabled` | `SECURITY_MODEL_THINKING_PARAM_ENABLED` |
| `models.security.thinking_tool_call_compat` | `SECURITY_MODEL_THINKING_TOOL_CALL_COMPAT` |
| `models.security.use_proxy` | `SECURITY_MODEL_USE_PROXY` |
| `models.security.reasoning_content_replay` | `SECURITY_MODEL_REASONING_CONTENT_REPLAY` |
| `models.security.responses_force_stateless_replay` | `SECURITY_MODEL_RESPONSES_FORCE_STATELESS_REPLAY` |
| `models.security.responses_tool_choice_compat` | `SECURITY_MODEL_RESPONSES_TOOL_CHOICE_COMPAT` |
| `models.security.system_prompt_as_user` | `SECURITY_MODEL_SYSTEM_PROMPT_AS_USER` |

#### `models.vision`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.vision.api_key` | `VISION_MODEL_API_KEY` |
| `models.vision.api_mode` | `VISION_MODEL_API_MODE` |
| `models.vision.api_url` | `VISION_MODEL_API_URL` |
| `models.vision.context_window_tokens` | `VISION_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.vision.max_tokens` | `VISION_MODEL_MAX_TOKENS` |
| `models.vision.model_name` | `VISION_MODEL_NAME` |
| `models.vision.prompt_cache_enabled` | `VISION_MODEL_PROMPT_CACHE_ENABLED` |
| `models.vision.queue_interval_seconds` | `VISION_MODEL_QUEUE_INTERVAL` |
| `models.vision.reasoning_effort` | `VISION_MODEL_REASONING_EFFORT` |
| `models.vision.reasoning_enabled` | `VISION_MODEL_REASONING_ENABLED` |
| `models.vision.stream_enabled` | `VISION_MODEL_STREAM_ENABLED` |
| `models.vision.thinking_budget_tokens` | `VISION_MODEL_THINKING_BUDGET_TOKENS` |
| `models.vision.thinking_enabled` | `VISION_MODEL_THINKING_ENABLED` |
| `models.vision.thinking_include_budget` | `VISION_MODEL_THINKING_INCLUDE_BUDGET` |
| `models.vision.thinking_param_enabled` | `VISION_MODEL_THINKING_PARAM_ENABLED` |
| `models.vision.thinking_tool_call_compat` | `VISION_MODEL_THINKING_TOOL_CALL_COMPAT` |
| `models.vision.use_proxy` | `VISION_MODEL_USE_PROXY` |
| `models.vision.reasoning_content_replay` | `VISION_MODEL_REASONING_CONTENT_REPLAY` |
| `models.vision.responses_force_stateless_replay` | `VISION_MODEL_RESPONSES_FORCE_STATELESS_REPLAY` |
| `models.vision.responses_tool_choice_compat` | `VISION_MODEL_RESPONSES_TOOL_CHOICE_COMPAT` |
| `models.vision.system_prompt_as_user` | `VISION_MODEL_SYSTEM_PROMPT_AS_USER` |

#### `models.summary`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.summary.use_proxy` | `SUMMARY_MODEL_USE_PROXY` |
| `models.summary.reasoning_content_replay` | `SUMMARY_MODEL_REASONING_CONTENT_REPLAY` |
| `models.summary.system_prompt_as_user` | `SUMMARY_MODEL_SYSTEM_PROMPT_AS_USER` |
| `models.summary.thinking_param_enabled` | `SUMMARY_MODEL_THINKING_PARAM_ENABLED` |

#### `message_polish`

| TOML Path | Environment Variable |
|-----------|----------|
| `message_polish.allowed_group_ids` | `MESSAGE_POLISH_ALLOWED_GROUP_IDS` |
| `message_polish.allowed_private_ids` | `MESSAGE_POLISH_ALLOWED_PRIVATE_IDS` |
| `message_polish.blocked_group_ids` | `MESSAGE_POLISH_BLOCKED_GROUP_IDS` |
| `message_polish.blocked_private_ids` | `MESSAGE_POLISH_BLOCKED_PRIVATE_IDS` |
| `message_polish.enabled` | `MESSAGE_POLISH_ENABLED` |
| `message_polish.max_tool_iterations` | `MESSAGE_POLISH_MAX_TOOL_ITERATIONS` |
| `message_polish.mode` | `MESSAGE_POLISH_MODE` |
| `message_polish.queue_interval_seconds` | `MESSAGE_POLISH_QUEUE_INTERVAL` |
| `message_polish.recent_messages_limit` | `MESSAGE_POLISH_RECENT_MESSAGES_LIMIT` |
| `message_polish.timeout_seconds` | `MESSAGE_POLISH_TIMEOUT_SECONDS` |

#### `models.message_polish`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.message_polish.api_key` | `MESSAGE_POLISH_MODEL_API_KEY` |
| `models.message_polish.api_mode` | `MESSAGE_POLISH_MODEL_API_MODE` |
| `models.message_polish.api_url` | `MESSAGE_POLISH_MODEL_API_URL` |
| `models.message_polish.context_window_tokens` | `MESSAGE_POLISH_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.message_polish.max_tokens` | `MESSAGE_POLISH_MODEL_MAX_TOKENS` |
| `models.message_polish.model_name` | `MESSAGE_POLISH_MODEL_NAME` |
| `models.message_polish.prompt_cache_enabled` | `MESSAGE_POLISH_MODEL_PROMPT_CACHE_ENABLED` |
| `models.message_polish.queue_interval_seconds` | `MESSAGE_POLISH_MODEL_QUEUE_INTERVAL` |
| `models.message_polish.reasoning_content_replay` | `MESSAGE_POLISH_MODEL_REASONING_CONTENT_REPLAY` |
| `models.message_polish.reasoning_effort` | `MESSAGE_POLISH_MODEL_REASONING_EFFORT` |
| `models.message_polish.reasoning_enabled` | `MESSAGE_POLISH_MODEL_REASONING_ENABLED` |
| `models.message_polish.responses_force_stateless_replay` | `MESSAGE_POLISH_MODEL_RESPONSES_FORCE_STATELESS_REPLAY` |
| `models.message_polish.responses_tool_choice_compat` | `MESSAGE_POLISH_MODEL_RESPONSES_TOOL_CHOICE_COMPAT` |
| `models.message_polish.stream_enabled` | `MESSAGE_POLISH_MODEL_STREAM_ENABLED` |
| `models.message_polish.system_prompt_as_user` | `MESSAGE_POLISH_MODEL_SYSTEM_PROMPT_AS_USER` |
| `models.message_polish.thinking_budget_tokens` | `MESSAGE_POLISH_MODEL_THINKING_BUDGET_TOKENS` |
| `models.message_polish.thinking_enabled` | `MESSAGE_POLISH_MODEL_THINKING_ENABLED` |
| `models.message_polish.thinking_include_budget` | `MESSAGE_POLISH_MODEL_THINKING_INCLUDE_BUDGET` |
| `models.message_polish.thinking_param_enabled` | `MESSAGE_POLISH_MODEL_THINKING_PARAM_ENABLED` |
| `models.message_polish.thinking_tool_call_compat` | `MESSAGE_POLISH_MODEL_THINKING_TOOL_CALL_COMPAT` |
| `models.message_polish.use_proxy` | `MESSAGE_POLISH_MODEL_USE_PROXY` |

#### `models.reply_judge`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.reply_judge.api_key` | `REPLY_JUDGE_MODEL_API_KEY` |
| `models.reply_judge.api_mode` | `REPLY_JUDGE_MODEL_API_MODE` |
| `models.reply_judge.api_url` | `REPLY_JUDGE_MODEL_API_URL` |
| `models.reply_judge.context_window_tokens` | `REPLY_JUDGE_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.reply_judge.max_tokens` | `REPLY_JUDGE_MODEL_MAX_TOKENS` |
| `models.reply_judge.model_name` | `REPLY_JUDGE_MODEL_NAME` |
| `models.reply_judge.prompt_cache_enabled` | `REPLY_JUDGE_MODEL_PROMPT_CACHE_ENABLED` |
| `models.reply_judge.queue_interval_seconds` | `REPLY_JUDGE_MODEL_QUEUE_INTERVAL` |
| `models.reply_judge.reasoning_content_replay` | `REPLY_JUDGE_MODEL_REASONING_CONTENT_REPLAY` |
| `models.reply_judge.reasoning_effort` | `REPLY_JUDGE_MODEL_REASONING_EFFORT` |
| `models.reply_judge.reasoning_enabled` | `REPLY_JUDGE_MODEL_REASONING_ENABLED` |
| `models.reply_judge.responses_force_stateless_replay` | `REPLY_JUDGE_MODEL_RESPONSES_FORCE_STATELESS_REPLAY` |
| `models.reply_judge.responses_tool_choice_compat` | `REPLY_JUDGE_MODEL_RESPONSES_TOOL_CHOICE_COMPAT` |
| `models.reply_judge.stream_enabled` | `REPLY_JUDGE_MODEL_STREAM_ENABLED` |
| `models.reply_judge.system_prompt_as_user` | `REPLY_JUDGE_MODEL_SYSTEM_PROMPT_AS_USER` |
| `models.reply_judge.thinking_budget_tokens` | `REPLY_JUDGE_MODEL_THINKING_BUDGET_TOKENS` |
| `models.reply_judge.thinking_enabled` | `REPLY_JUDGE_MODEL_THINKING_ENABLED` |
| `models.reply_judge.thinking_include_budget` | `REPLY_JUDGE_MODEL_THINKING_INCLUDE_BUDGET` |
| `models.reply_judge.thinking_param_enabled` | `REPLY_JUDGE_MODEL_THINKING_PARAM_ENABLED` |
| `models.reply_judge.thinking_tool_call_compat` | `REPLY_JUDGE_MODEL_THINKING_TOOL_CALL_COMPAT` |
| `models.reply_judge.use_proxy` | `REPLY_JUDGE_MODEL_USE_PROXY` |

#### `models.silent_memory`

| TOML Path | Environment Variable |
|-----------|----------|
| `models.silent_memory.api_key` | `SILENT_MEMORY_MODEL_API_KEY` |
| `models.silent_memory.api_mode` | `SILENT_MEMORY_MODEL_API_MODE` |
| `models.silent_memory.api_url` | `SILENT_MEMORY_MODEL_API_URL` |
| `models.silent_memory.context_window_tokens` | `SILENT_MEMORY_MODEL_CONTEXT_WINDOW_TOKENS` |
| `models.silent_memory.max_tokens` | `SILENT_MEMORY_MODEL_MAX_TOKENS` |
| `models.silent_memory.model_name` | `SILENT_MEMORY_MODEL_NAME` |
| `models.silent_memory.prompt_cache_enabled` | `SILENT_MEMORY_MODEL_PROMPT_CACHE_ENABLED` |
| `models.silent_memory.queue_interval_seconds` | `SILENT_MEMORY_MODEL_QUEUE_INTERVAL` |
| `models.silent_memory.reasoning_content_replay` | `SILENT_MEMORY_MODEL_REASONING_CONTENT_REPLAY` |
| `models.silent_memory.reasoning_effort` | `SILENT_MEMORY_MODEL_REASONING_EFFORT` |
| `models.silent_memory.reasoning_enabled` | `SILENT_MEMORY_MODEL_REASONING_ENABLED` |
| `models.silent_memory.responses_force_stateless_replay` | `SILENT_MEMORY_MODEL_RESPONSES_FORCE_STATELESS_REPLAY` |
| `models.silent_memory.responses_tool_choice_compat` | `SILENT_MEMORY_MODEL_RESPONSES_TOOL_CHOICE_COMPAT` |
| `models.silent_memory.stream_enabled` | `SILENT_MEMORY_MODEL_STREAM_ENABLED` |
| `models.silent_memory.system_prompt_as_user` | `SILENT_MEMORY_MODEL_SYSTEM_PROMPT_AS_USER` |
| `models.silent_memory.thinking_budget_tokens` | `SILENT_MEMORY_MODEL_THINKING_BUDGET_TOKENS` |
| `models.silent_memory.thinking_enabled` | `SILENT_MEMORY_MODEL_THINKING_ENABLED` |
| `models.silent_memory.thinking_include_budget` | `SILENT_MEMORY_MODEL_THINKING_INCLUDE_BUDGET` |
| `models.silent_memory.thinking_param_enabled` | `SILENT_MEMORY_MODEL_THINKING_PARAM_ENABLED` |
| `models.silent_memory.thinking_tool_call_compat` | `SILENT_MEMORY_MODEL_THINKING_TOOL_CALL_COMPAT` |
| `models.silent_memory.use_proxy` | `SILENT_MEMORY_MODEL_USE_PROXY` |

#### `reply_judge`

| TOML Path | Environment Variable |
|-----------|----------|
| `reply_judge.allowed_group_ids` | `REPLY_JUDGE_ALLOWED_GROUP_IDS` |
| `reply_judge.blocked_group_ids` | `REPLY_JUDGE_BLOCKED_GROUP_IDS` |
| `reply_judge.enabled` | `REPLY_JUDGE_ENABLED` |
| `reply_judge.max_tool_iterations` | `REPLY_JUDGE_MAX_TOOL_ITERATIONS` |
| `reply_judge.mode` | `REPLY_JUDGE_MODE` |
| `reply_judge.queue_interval_seconds` | `REPLY_JUDGE_QUEUE_INTERVAL` |
| `reply_judge.recent_messages_limit` | `REPLY_JUDGE_RECENT_MESSAGES_LIMIT` |
| `reply_judge.reviewer_count` | `REPLY_JUDGE_REVIEWER_COUNT` |
| `reply_judge.silence_pass_percent` | `REPLY_JUDGE_SILENCE_PASS_PERCENT` |
| `reply_judge.silent_memory_max_tool_iterations` | `REPLY_JUDGE_SILENT_MEMORY_MAX_TOOL_ITERATIONS` |
| `reply_judge.silent_memory_queue_interval_seconds` | `REPLY_JUDGE_SILENT_MEMORY_QUEUE_INTERVAL` |
| `reply_judge.silent_memory_timeout_seconds` | `REPLY_JUDGE_SILENT_MEMORY_TIMEOUT_SECONDS` |
| `reply_judge.timeout_seconds` | `REPLY_JUDGE_TIMEOUT_SECONDS` |

#### `messages`

| TOML Path | Environment Variable |
|-----------|----------|
| `messages.use_proxy` | `MESSAGES_USE_PROXY` |

#### `lxmusic2api`

| TOML Path | Environment Variable |
|-----------|----------|
| `lxmusic2api.api_key` | `LXMUSIC2API_API_KEY` |
| `lxmusic2api.base_url` | `LXMUSIC2API_BASE_URL` |

#### `naga`

| TOML Path | Environment Variable |
|-----------|----------|
| `naga.use_proxy` | `NAGA_USE_PROXY` |

#### `onebot`

| TOML Path | Environment Variable |
|-----------|----------|
| `onebot.token` | `ONEBOT_TOKEN` |
| `onebot.file_send_mode` | `ONEBOT_FILE_SEND_MODE` |
| `onebot.file_send_host` | `ONEBOT_FILE_SEND_HOST` |
| `onebot.ws_url` | `ONEBOT_WS_URL` |

#### `render`

| TOML Path | Environment Variable |
|-----------|----------|
| `render.browser_executable_path` | `RENDER_BROWSER_EXECUTABLE_PATH` |
| `render.long_image_default_padding` | `RENDER_LONG_IMAGE_DEFAULT_PADDING` |
| `render.long_image_default_width` | `RENDER_LONG_IMAGE_DEFAULT_WIDTH` |
| `render.use_proxy` | `RENDER_USE_PROXY` |

#### `search`

| TOML Path | Environment Variable |
|-----------|----------|
| `search.ai_search_enabled` | `AI_SEARCH_ENABLED` |
| `search.deepseek_search_enabled` | `DEEPSEEK_SEARCH_ENABLED` |
| `search.deepseek_fetch_enabled` | `DEEPSEEK_FETCH_ENABLED` |
| `search.fetch_priority` | `SEARCH_FETCH_PRIORITY` |
| `search.deepseek.api_key` | `DEEPSEEK_SEARCH_API_KEY` |
| `search.deepseek.base_url` | `DEEPSEEK_SEARCH_BASE_URL` |
| `search.deepseek.localization` | `DEEPSEEK_SEARCH_LOCALIZATION` |
| `search.use_proxy` | `SEARCH_USE_PROXY` |
| `search.priority` | `SEARCH_PRIORITY` |
| `search.searxng_url` | `SEARXNG_URL` |
| `search.firecrawl_search_enabled` | `FIRECRAWL_SEARCH_ENABLED` |
| `search.firecrawl.api_key` | `FIRECRAWL_API_KEY` |
| `search.firecrawl.base_url` | `FIRECRAWL_BASE_URL` |

#### `skills`

| TOML Path | Environment Variable |
|-----------|----------|
| `skills.hot_reload` | `SKILLS_HOT_RELOAD` |
| `skills.intro_hash_path` | `AGENT_INTRO_HASH_PATH` |
| `skills.prefetch_tools_hide` | `PREFETCH_TOOLS_HIDE` |
| `skills.tool_search_always_loaded` | `TOOL_SEARCH_ALWAYS_LOADED` |
| `skills.tool_search_enabled` | `TOOL_SEARCH_ENABLED` |
| `skills.tool_search_max_results` | `TOOL_SEARCH_MAX_RESULTS` |

#### `token_usage`

| TOML Path | Environment Variable |
|-----------|----------|
| `token_usage.max_archives` | `TOKEN_USAGE_MAX_ARCHIVES` |
| `token_usage.max_size_mb` | `TOKEN_USAGE_MAX_SIZE_MB` |
| `token_usage.max_total_mb` | `TOKEN_USAGE_MAX_TOTAL_MB` |

#### `tools`

| TOML Path | Environment Variable |
|-----------|----------|
| `tools.description_max_len` | `TOOLS_DESCRIPTION_MAX_LEN` |
| `tools.dot_delimiter` | `TOOLS_DOT_DELIMITER` |
| `tools.sanitize_verbose` | `TOOLS_SANITIZE_VERBOSE` |

#### `weather`

| TOML Path | Environment Variable |
|-----------|----------|
| `weather.api_key` | `WEATHER_API_KEY` |

#### `webui`

| TOML Path | Environment Variable |
|-----------|----------|
| `webui.stop_timeout_seconds` | `WEBUI_STOP_TIMEOUT_SECONDS` |

#### `xxapi`

| TOML Path | Environment Variable |
|-----------|----------|
| `xxapi.api_token` | `XXAPI_API_TOKEN` |

#### Fallback / Compatibility Environment Variables

The following variables are not in the primary registry but are still read during parsing:

| Environment Variable | Mapped TOML Path |
|----------|----------------|
| `EASTER_EGG_AGENT_CALL_MESSAGE_MODE` | `easter_egg.agent_call_message_enabled` |
| `EASTER_EGG_CALL_MESSAGE_MODE` | `easter_egg.agent_call_message_enabled` |
| `HTTPS_PROXY` | `proxy.https_proxy` |
| `HTTP_PROXY` | `proxy.http_proxy` |

<!-- env-registry:end -->

Recommendations:

1. Migrate long-term settings into `config.toml`.
2. Reserve environment variables for temporary overrides, CI secrets, or injecting sensitive items in library-embedding scenarios.

## 9. Production Operations Recommendations

1. Change `webui.password` on first deployment to exit default-password mode.
2. Explicitly configure `access.mode` instead of relying on legacy behavior.
3. Verify embedding/rerank settings are complete before enabling `knowledge`/`cognitive`.
4. If using model pools, confirm `features.pool_enabled=true` first.
5. Restart directly after modifying `onebot`, `logging`, or `webui`.
6. Watch `[配置]` warnings in startup logs and address "auto fallback" notices first.
