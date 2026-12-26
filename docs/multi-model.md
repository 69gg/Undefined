<p align="center">
  <a href="multi-model.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="" /></a>
</p>

# Multi-Model Pool

## Overview

- **Chat Model Pool (Private Chat)**: Automatically switches via round-robin/random, or lets users pick a specific model in private chat using `选X`
- **Agent Model Pool**: Automatically assigns models by strategy (round-robin/random) without user intervention

> Manual Chat model switching and private-chat pool rotation are supported only in private chat. To assign a dedicated full-parameter model to specific groups (all 11 LLM roles), use `[[models.<kind>.group_models]]`; to assign one to specific private chats (the 9 private-chat-capable LLM roles), use `[[models.<kind>.private_models]]` (precedence: dedicated `group_models`/`private_models` > `/compare` preference & default `pool` > primary model); see [configuration.md §4.4.9.1](configuration.md#4410-per-group-full-parameter-model-overrides-modelskindgroup_models) and [§4.4.9.2](configuration.md#4492-per-private-chat-full-parameter-model-overrides-modelskindprivate_models).

## Configuration Methods

### Method 1: WebUI

Start `uv run Undefined-webui`, log in, and go to the Configuration Editor page:

- **Global Switch**: Set `features` → `pool_enabled` to `true`
- **Chat Model Pool**: `models` → `chat` → `pool`, set `enabled` and `strategy`, and add/remove entries in the `models` list
- **Agent Model Pool**: `models` → `agent` → `pool`, same as above

Every edit auto-saves and hot-reloads without restarting.

### Method 2: Edit `config.toml` Directly

## Configuration

### 1. Global Switch

```toml
[features]
pool_enabled = true  # Default false; must be enabled explicitly
```

### 2. Chat Model Pool

```toml
[models.chat.pool]
enabled = true
strategy = "round_robin"  # "default" | "round_robin" | "random"

[[models.chat.pool.models]]
model_name = "claude-sonnet-4-20250514"
api_url = "https://api.anthropic.com/v1"
api_key = "sk-ant-xxx"
api_mode = "anthropic.messages"
thinking_param_enabled = true
thinking_enabled = true
thinking_include_budget = false  # adaptive thinking
reasoning_content_replay = true
# Other fields (max_tokens, thinking_param_enabled, reasoning_*, stream_enabled, etc.) are optional and inherit from the primary model when omitted
# Anthropic Messages requires max_tokens to be a positive integer

[[models.chat.pool.models]]
model_name = "deepseek-chat"
api_url = "https://api.deepseek.com/v1"
api_key = "sk-ds-xxx"
api_mode = "openai.chat_completions"
```

### 3. Agent Model Pool

```toml
[models.agent.pool]
enabled = true
strategy = "round_robin"  # "default" | "round_robin" | "random"

[[models.agent.pool.models]]
model_name = "claude-sonnet-4-20250514"
api_url = "https://api.anthropic.com/v1"
api_key = "sk-ant-xxx"
api_mode = "anthropic.messages"
reasoning_content_replay = true
```

`thinking_param_enabled` defaults to `true`. Setting it to `false` on a pool entry only suppresses automatically sending top-level `thinking` based on `thinking_enabled`; it does not disable `reasoning_effort`, nor does it override an explicit `thinking` parameter provided by the caller.

### `strategy` Options

| Value | Behavior |
|-------|----------|
| `default` | Uses only the primary model, ignoring models in the pool |
| `round_robin` | Cycles through pool models sequentially |
| `random` | Randomly picks a pool model on each request |

> Only `model_name` is required in `pool.models`; all other fields inherit from the primary model configuration when omitted. Each entry can independently configure `api_mode`, full `thinking_*` / `reasoning_*`, `reasoning_content_replay`, Responses compatibility flags, `stream_enabled`, and `request_params`.

`max_tokens` is also inherited or overridden per entry. In OpenAI mode, explicitly setting `0` or a negative value preserves that value and omits the token limit field from actual requests; Anthropic Messages requires a positive integer and raises an error before sending if non-positive.

## Private Chat Usage

### Automatic Rotation

Once `strategy = "round_robin"` or `"random"` is configured, private chat requests automatically rotate across pool models without any user action.

### Manual Model Selection (Private Chat)

1. Send `/compare <question>` or `/pk <question>` in private chat, and the bot concurrently queries all models and returns numbered results:

```
你: /compare 写一首关于春天的诗

bot:
正在向 3 个模型发送问题，请稍候...

问题: 写一首关于春天的诗

【1】gpt-4o
春风拂面暖如酥...

【2】claude-sonnet-4-20250514
春日融融暖意浓...

【3】deepseek-chat
春回大地万象新...

回复「选X」可切换到该模型并继续对话
```

2. Reply `选2` within 5 minutes, and subsequent private chat turns stick to model #2.

3. Preferences are persisted in `data/model_preferences.json` and preserved across restarts.

## Switch Hierarchy

```
features.pool_enabled        ← Global master switch (when false, completely inactive)
  └─ models.chat.pool.enabled   ← Chat model pool switch
  └─ models.agent.pool.enabled  ← Agent model pool switch
```

## Notes

- Different models use separate queues and do not interfere with one another
- Token usage is tracked across all models
- The `选X` selection state expires after 5 minutes
- Group chats do not participate in private-chat pool rotation or `选X`; use `[[models.<kind>.group_models]]` and `[[models.<kind>.private_models]]` separately to configure dedicated per-group and per-private-chat models (a matching `private_models` entry always overrides `/compare` preferences and the default pool; non-matching chats fall back to standard behavior)
- Both the primary model and pool models share the main Chat response parsing chain; for tolerance rules when SDKs, CoT, or providers place tool calls inside ordinary `content`, see [Model API & Compatibility Layer](model-compatibility.md).

## Code Structure

| File | Responsibility |
|------|----------------|
| `config/models.py` | `ModelPool` and `ModelPoolEntry` dataclasses |
| `config/loader.py` | Parses pool config, inheriting omitted fields from the primary model |
| `ai/model_selector.py` | Pure selection logic: strategies, preference storage, compare state |
| `services/model_pool.py` | Private chat interaction service: `/compare`, `选X`, `select_chat_config` |
| `services/coordinator/` | Holds `ModelPoolService`, selects models during private queue dispatch |
| `handlers.py` | Delegates private messages to `model_pool.handle_private_message()` |
| `skills/agents/runner.py` | Calls `model_selector.select_agent_config()` during Agent execution |
| `utils/queue_intervals.py` | Registers queue dispatch intervals for pool models |
