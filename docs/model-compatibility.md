<p align="center">
  <a href="model-compatibility.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="model-compatibility.zh-CN.md">简体中文</a></sub>
</p>

# Model API & Compatibility Layer

This document explains how Undefined adapts across model SDKs, API modes, CoT / reasoning carriers, multi-turn tool calling, and fallback parsing when a model mistakenly serializes tool calls into plain text. Configuration fields and default values remain governed by [Configuration & Hot Reload](configuration.md#44-models-model-configuration-overview).

## Processing Pipeline & Responsibility Boundaries

Main Chat requests pass through the following layers in order:

```text
Model Configuration
  → ModelRequester / Request Payload Builder
  → OpenAI or Anthropic SDK
  → Transport Response Normalization
  → AIClient ask_loop
  → Native or Recovered tool_calls
  → ToolManager Execution & History Write-back
```

- `src/Undefined/ai/llm/` handles SDK clients, request parameters, stream aggregation, outbound message sanitization, and thinking extraction.
- `src/Undefined/ai/transports/` handles request structure conversion, response normalization, and reasoning carrier replay for Chat Completions, Responses, and Anthropic Messages.
- `src/Undefined/ai/client/ask_loop.py` handles main Chat multi-turn decisions, tool visibility validation, tool execution, and corrective retries when tool calls are missing.
- `src/Undefined/utils/tool_calls.py` is strictly responsible for parsing supported text tool-call envelopes and does not execute tools directly.

All modes ultimately normalize into the `choices[].message` structure consumed by the main loop. Provider-native tool calls, reasoning carriers, and transport state are preserved whenever possible to avoid maintaining separate business execution chains per SDK.

## SDKs & API Modes

| `api_mode` | SDK Entrypoint | Primary Adaptation |
|---|---|---|
| `openai.chat_completions` | `AsyncOpenAI.chat.completions.create(...)` | Uses `messages` / `tool_calls`; supports reasoning fields such as `reasoning_content`, `reasoning_details`, `reasoning`, `encrypted_content`, and `thinking` |
| `openai.responses` | `AsyncOpenAI.responses.create(...)` | Converts between `input`, `instructions`, `function_call`, `function_call_output`, and internal messages; supports `previous_response_id` incremental continuation and stateless replay |
| `anthropic.messages` | `AsyncAnthropic.messages.create(...)` / `messages.stream(...)` | Converts top-level `system`, images, `tool_use` / `tool_result`, and `thinking` / `redacted_thinking` blocks, and validates Anthropic's token and thinking constraints |

Common rules:

- In OpenAI modes, `max_tokens <= 0` omits the output limit; Anthropic Messages requires `max_tokens` to be a positive integer.
- `thinking_param_enabled` only controls the top-level `thinking` field auto-generated from `thinking_enabled`; it does not disable `reasoning_effort`, nor does it override an explicitly passed `thinking` parameter from the caller.
- `reasoning_enabled` and `reasoning_effort` map according to the active API Mode: Chat uses top-level `reasoning_effort`, Responses merges into `reasoning.effort`, and Anthropic uses `output_config.effort`.
- `system_prompt_as_user` applies only to Chat Completions; it merges `system` / `developer` content into the first `user` message for compatibility with providers that reject system roles.
- Responses uses the official object-typed `tool_choice` by default. Enable `responses_tool_choice_compat` to downgrade to the string `"required"` only when a compatible gateway explicitly does not support the object form.
- Responses defaults to `previous_response_id + function_call_output` incremental continuation; `responses_force_stateless_replay` forces full history replay. If missing prior tool-call state is detected upstream, the runtime can also automatically fall back to stateless replay.
- When streaming is enabled, each of the three modes uses its respective SDK streaming interface and aggregates chunks into a unified response; it falls back to non-streaming only on explicit streaming parameter incompatibility or unimplemented SDK support.
- Streaming calls additionally measure **TTFT** (Time to First Token: from request initiation to the first meaningful output delta) and **TPS** (`completion_tokens / (total_elapsed - TTFT)`), logged in `[API响应]` and, when computable, persisted to `data/token_usage.jsonl` as optional `ttft_seconds` / `tokens_per_second` fields. Non-streaming calls record only total elapsed time and neither compute nor persist TTFT/TPS.
- OpenAI modes can generate a `prompt_cache_key` stably isolated by model, call type, and session scope; Anthropic does not send this field, and its caching extensions are configured via `request_params.cache_control`.

For exact fields, default values, and `request_params` reserved-field rules, see [Common Generative Model Fields](configuration.md#441-common-fields-for-generative-models).

## CoT & Reasoning Carrier Continuation

Undefined separates "whether to ask the model to think" from "whether to replay existing reasoning carriers on the next turn" into independent capabilities:

| Config | Purpose |
|---|---|
| `thinking_enabled` / `thinking_param_enabled` | Controls whether legacy or provider-compatible `thinking` request parameters are automatically constructed |
| `reasoning_enabled` / `reasoning_effort` | Controls the effort parameter for the current API Mode, unaffected by `thinking_param_enabled` |
| `thinking_include_budget` / `thinking_budget_tokens` | Controls manual thinking budget; Anthropic adaptive thinking does not send a manual budget |
| `thinking_tool_call_compat` | Retains a compatible human-readable `reasoning_content` in local history for logging and legacy history fallback |
| `reasoning_content_replay` | Replays native reasoning structures upstream; when disabled, strips plaintext, summary, signature, ciphertext, and redacted thinking carriers |

Each transport preserves different native carriers:

- Chat Completions prioritizes replaying the original `reasoning_content`, `reasoning_details`, `reasoning`, `encrypted_content`, or `thinking` fields; it falls back to readable `reasoning_content` only when legacy history lacks raw carriers.
- Responses replays reasoning output items in their original order and requests/replays `reasoning.encrypted_content` when needed. Stateless replay replays valid message, function call, function output, and reasoning items together.
- Anthropic Messages replays `thinking`, `redacted_thinking`, `text`, and `tool_use` blocks in their original order; when reasoning replay is disabled, only thinking-class blocks are filtered without breaking the tool-call structure.

If an upstream provider returns `400 Validation: Unsupported parameter(s): thinking`, set `thinking_param_enabled=false` for that model; this will not affect `reasoning_effort`. For fuller migration guidance, see [Chain-of-Thought Continuation Migration Notes](configuration.md#thinking-chain-continuation-migration-notes).

## Text Tool Call Fallback Parsing

Some models or compatible gateways occasionally fail to return structured `tool_calls` and instead serialize calls into plain `assistant.content`. The main Chat loop recognizes the strictly bounded complete text envelopes below, converts them into native `tool_calls`, and feeds them back into the same execution chain.

This mechanism is independent of API Mode, CoT, and multi-model pool switches. It currently applies only to the main Chat loop; sub-agents still require providers to return native structured tool calls.

### Consecutive JSON Objects

Supports the `tool` field format:

```text
{"tool":"send_message","arguments":{"message":"Working on it"}}
{"tool":"end","arguments":{"memo":"Responded","observations":[]}}
```

The `tool` format also supports flattening tool parameters directly at the top level:

```text
{"tool":"end","memo":"","observations":[]}
```

In the flattened form, all top-level fields other than `tool` are treated as tool arguments. A single envelope cannot use both `arguments` and flattened parameters at the same time to avoid parameter precedence ambiguity.

Also supports the native function field-name format:

```text
{"name":"music.search_songs","arguments":{"query":"君往何处 m2u","limit":5}}
{"name":"end","arguments":{"memo":"Search for m2u's 君往何处","observations":[]}}
```

Also supports the `function` + `parameters` field format emitted by some models:

```text
{"function":"end","parameters":{"memo":"Responded","observations":[]}}
```

JSON objects may appear singly or consecutively separated by whitespace; `tool` nested-argument form, flattened-argument form, `name` envelopes, and `function` envelopes may be mixed. `arguments` / `parameters` may be an object or a JSON string encoding that object; the `name` form requires `arguments` to be explicitly provided, and the `function` form requires `parameters` to be explicitly provided, so ordinary JSON is not misclassified as a tool call. A `function` envelope may contain only those two fields.

### `tool_calls` JSON Envelope

Also supports placing one or more shorthand calls inside a top-level `tool_calls` array:

```text
{"tool_calls":[
  {"name":"send_message","arguments":{"message":"Working on it"}},
  {"id":"call_1","name":"end","arguments":{"memo":"Responded","observations":[]}}
]}
```

The top-level object must contain `tool_calls` and nothing else, and the array must be non-empty; each item must include `name` and `arguments`, and may optionally include `id`. When `id` is present, it must be a non-empty string with no leading or trailing whitespace and is preserved verbatim; when omitted, `call_txt_*` is automatically generated; duplicate `id` values within the same envelope are rejected to prevent parallel tool results from crossing wires. `arguments` may likewise be an object or a JSON string encoding that object. Multiple array items are restored in their original order into a single native `tool_calls` list and follow standard parallel tool execution rules; this envelope cannot be mixed with other consecutive JSON objects.

### `tool` Tags

```text
<tool name="end" parameters="{\"memo\":\"Silent handling\",\"observations\":[]}"></tool>

<tool name="send_message" params='{"message":"Working on it"}' />
<tool name="end" params='{"memo":"Responded","observations":[]}' />
```

Tags support empty paired forms or self-closing forms; the parameter attribute name can be `params`, `parameters`, or `arguments`. Markdown code fences are allowed around the complete envelope.

### `tool_execution` / `tool_call` Tags

```text
<tool_execution>
<tool_call name="music-_-search_songs" arguments='{"query":"克罗地亚狂想曲 Maksim","limit":10}'>
</tool_call>
</tool_execution>
```

The outer `tool_execution` tag may contain one or more `tool_call` tags. `tool_call` supports empty paired tags or self-closing tags, with `name` required and `arguments` defaulting to `{}`. Tool names use the API name actually seen by the model and are mapped back to internal names by the existing mapping layer.

### `function_calls` / `invoke` / `arguments` Tags

```text
<function_calls>
<invoke name="music.search_songs">
<arguments>
{"query":"童话镇 暗杠","limit":5}
</arguments>
</invoke>
</function_calls>
```

The outer `function_calls` tag may contain one or more `invoke` tags. Each `invoke` accepts only a required `name` attribute and a single `arguments` child tag; the `arguments` content must be a JSON object. Multiple calls are converted in order into a single native `tool_calls` list.

### `function=...` / `parameter=...` Tags

```text
<function=end>
<parameter=memo>
Silently handle this message
</parameter>
<parameter=observations>
["Observation 1", "Observation 2"]
</parameter>
</function>
```

A single response may contain one or more `function` blocks in sequence, which are restored into the same group of native parallel calls. Function and parameter names use the unquoted `=name` syntax; if a parameter value is valid complete JSON, it is restored as the corresponding object, array, string, boolean, number, or `null`, and otherwise treated as a plain string with leading and trailing whitespace trimmed. Empty function parameters restore as `{}`, and empty parameter values restore as an empty string. Duplicate parameter names, malformed JSON arrays/objects/strings, unknown inner text, missing closing tags, and plain text outside the envelope are all rejected and routed to the existing corrective retry without permissive guesswork that could alter call semantics.

### Conversion & Execution Boundaries

- Structured `tool_calls` returned natively by the provider always take precedence and are never merged with text-recovered results.
- The text must consist strictly of one supported envelope structure; no explanatory prose may appear before, after, or between calls.
- Each recovered call receives a distinct call ID and follows the existing tool-name mapping, argument parsing, permission checks, lifecycle events, and execution path.
- Ordinary tools continue to execute concurrently under existing rules; when `end` appears in the same turn as other tools, `end` is rejected for that turn so the model can decide whether to end on the next turn after the remaining results are fed back.
- After successful conversion, the original text envelope is not written back to the conversation context; the system stores standard `assistant.tool_calls` and the corresponding `role=tool` results. If the same response also carries Responses reasoning items or Anthropic `thinking` / `redacted_thinking` blocks, only the message/text item carrying the text envelope is removed, while signatures and encrypted reasoning carriers are preserved in their original order and replayed on the next turn alongside the recovered native function calls.
- Even if a recovered tool is currently unavailable, it is still written into history as a native call paired with a rejection result so the model can re-decide on the next turn.
- After recovering text tool calls in Responses mode, the next turn forces stateless replay so synthetic call IDs do not mismatch upstream response state.

### Tool Search & Permission Boundaries

Text recovery cannot bypass the tool projection of the current request. Every tool name must belong to the schema actually exposed to the model on that turn after session permission filtering; unloaded deferred tools must first be loaded via `tool_search` and executed only on a subsequent turn once their schemas are present. For loading lifecycle and query rules, see [Tool Search On-Demand Tool Loading](tool-search.md).

### Retries, Fallbacks & Logging on Parse Failure

Empty responses and "missing tool call" correction follow two separate paths. When the model returns neither native nor recoverable `tool_calls`, and the actual `assistant.content` is empty or contains only spaces/newlines, the turn is treated as an LLM request failure: the system rolls back the turn's messages and transport state, retries the exact same request using `[core].ai_request_max_retries`, appends no empty assistant message, and injects no corrective prompt. Even if `reasoning_content` is non-empty, as long as both actual content and tool calls are empty, it still counts as an empty response.

When a suspected tool envelope is detected but cannot be safely parsed, the system executes none of its calls and falls back to the normal "missing tool call" correction flow:

1. Keep that turn's raw `assistant.content` in context.
2. Append the generic corrective prompt and issue the next model request.
3. Once `[core].missing_tool_call_retries` is exhausted, return the response verbatim as plain text fallback or send it via the active send callback.

On successful recovery, the `[工具调用兼容]` log records only the call count and tool names, never the full argument payload. On parse failure, it logs the failure reason and content length; if the turn then enters corrective retry, the `[AI回复未调用工具]` warning logs the full raw response as `raw_content=repr(...)`. Blank responses instead route to the `[chat.pre_tool_retry]` request-failure log and never appear as "missing tool call". When the retry limit is reached and no further turn will run, no extra "entering next retry" log is emitted.

These formats are strictly server-side fault-tolerance rules and are never injected into system prompts, tool descriptions, or missing-tool-call corrective prompts. Because corrective retry logs contain full model responses, deployments should protect and rotate log files at the same sensitivity level as conversation data.

## Common Compatibility Issues

| Symptom | Check First |
|---|---|
| `Unsupported parameter(s): thinking` | Set `thinking_param_enabled=false` for that model; do not disable `effort` if still needed |
| Responses gateway returns 500 on object-typed `tool_choice` | Confirm gateway incompatibility, then try `responses_tool_choice_compat=true` |
| Responses continuation reports prior tool call not found | Try `responses_force_stateless_replay=true` and verify upstream preserves `previous_response_id` state completely |
| Model returns only a text tool envelope | Verify the format is within this page's supported scope, no plain text is mixed in, and the tool is exposed on the current turn |
| Tool recovered successfully but execution was rejected | Check session permissions and Tool Search loading turns; text fallback cannot bypass schema visibility |

Related documentation:

- [Configuration & Hot Reload](configuration.md)
- [Tool Search On-Demand Tool Loading](tool-search.md)
- [Multi-Model Pool](multi-model.md)
- [Undefined Detailed Architecture](../ARCHITECTURE.md)
