<p align="center">
  <a href="openapi.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="openapi.zh-CN.md">简体中文</a></sub>
</p>

# Runtime API / OpenAPI Guide

This document describes the Runtime API (including OpenAPI documentation) exposed by the Undefined main process, and how the WebUI / App safely calls it via the Management API proxy or native clients.

> Boundary of responsibilities:
>
> - **Management API**: Configuration, logs, Bot start/stop, bootstrap probes, remote management entrypoint
> - **Runtime API**: Main process runtime capabilities (probes, memory, cognition, AI Chat, meme library)
>
> For control-plane endpoints, also refer to the [Management API Documentation](management-api.md). For integrating native chat clients, refer to [Undefined Chat](undefined-chat.md).

## 1. Configuration

Use `[api]` in `config.toml`:

```toml
[api]
enabled = true
host = "127.0.0.1"
port = 8788
auth_key = "changeme"
openapi_enabled = true

# Tool invocation API
tool_invoke_enabled = false
tool_invoke_expose = "tools+toolsets"
tool_invoke_allowlist = []
tool_invoke_denylist = []
tool_invoke_timeout = 120
tool_invoke_callback_timeout = 10
```

- `enabled`: Whether to start the Runtime API.
- `host` / `port`: Bind address and port.
- `auth_key`: API authentication key (request header `X-Undefined-API-Key`).
- `openapi_enabled`: Whether to expose `/openapi.json`.
- `tool_invoke_enabled`: Whether to enable the Tool Invocation API (disabled by default; must be explicitly enabled).
- `tool_invoke_expose`: Scope of exposed tools (`tools` / `toolsets` / `tools+toolsets` / `agents` / `all`).
- `tool_invoke_allowlist`: Tool allowlist (overrides the `expose` rule when non-empty).
- `tool_invoke_denylist`: Tool denylist (always takes highest precedence).
- `tool_invoke_timeout`: Timeout per invocation (seconds).
- `tool_invoke_callback_timeout`: Timeout for callback requests (seconds).

Defaults:

- `enabled = true`
- `host = 127.0.0.1`
- `port = 8788`
- `auth_key = changeme`
- `openapi_enabled = true`
- `tool_invoke_enabled = false`
- `tool_invoke_expose = tools+toolsets`
- `tool_invoke_allowlist = []`
- `tool_invoke_denylist = []`
- `tool_invoke_timeout = 120`
- `tool_invoke_callback_timeout = 10`

Change `auth_key` immediately and never expose this port directly to the public internet.

## 2. Authentication Rules

- Except for `/api/v1/naga/*` and the single-file-token GET/HEAD download routes described below, all `/api/*` routes require the request header:

```http
X-Undefined-API-Key: <your_key>
```

- `health` and `openapi.json` do not require this header (used only for liveness checks and documentation discovery).

## 3. OpenAPI Specification

- Endpoint: `GET /openapi.json`
- Returns `404` if `openapi_enabled = false`.

Example:

```bash
curl http://127.0.0.1:8788/openapi.json
```

## 4. Core Endpoints

### OneBot Temporary File Download

```text
GET  /api/v1/onebot/files/{file_id}?token=...
HEAD /api/v1/onebot/files/{file_id}?token=...
```

Download links are generated only when `[onebot].file_send_mode = "url"` registers a local file internally within the process; there is no public upload endpoint or arbitrary local path parameter. Each ID corresponds to an independent random token scoped strictly to that file; `X-Undefined-API-Key` cannot substitute for this token, nor can this token be used to call any other Runtime API. This route does not borrow from or expand the WebChat attachment scope.

Supports GET, HEAD, Range (`206`), and repeated reads within the validity window. Missing or invalid tokens return `401`, missing or expired files return `404`, and invalid Range requests return `416`. Both the link and its isolated copy are retained for 16 minutes; once expired, new reads are rejected and the copy is deleted after any in-progress downloads finish. Cleaning up the source file at the business layer or switching the send mode does not revoke the link early. Graceful shutdown cleans up the current instance's cache; startup only reclaims expired legacy cache files named by this module in `data/cache/onebot_files`.

The service reuses the actual listening port of Runtime. `onebot.file_send_host` is only used to construct a URL reachable by the protocol client and does not change the bind address; binding is still controlled by `[api].host`. File URL tokens and Stream chunk contents are never written to Bot request logs or Runtime access logs, and reverse proxies should also strip or hide query strings.

### Health Check

- `GET /health`

Returns running status, version, and timestamp.

### Probes

- `GET /api/v1/probes/internal`: In-process internal probe.
- `GET /api/v1/probes/external`: External dependency probe.

#### Internal Probe Response Fields

| Field | Type | Description |
|---|---|---|
| `timestamp` | `string` | ISO timestamp |
| `version` | `string` | Undefined version |
| `python` | `string` | Python version (e.g., `3.12.4`) |
| `platform` | `string` | Operating system (e.g., `Linux`) |
| `uptime_seconds` | `float` | Process uptime (seconds) |
| `onebot` | `object` | OneBot connection status (`connected`, `running`, `ws_url`, etc.) |
| `queues` | `object` | Request queue snapshot (`processor_count`, `inflight_count`, `totals` breakdown by priority; lanes include `superadmin`, `group_superadmin`, `private`, `group_mention`, `group_normal`, `background`, and `retry` indicates pending LLM retry requests in each lane) |
| `message_batcher` | `object` | Message batcher snapshot (`config` includes `enabled`/`window_seconds`/`pre_send_seconds`/`speculative_enabled`/`strategy`/`max_window_seconds`/`max_messages_per_batch`/`group_enabled`/`private_enabled`/`allow_cancel_after_send`/`shutdown`; `pending_buckets` is the current number of buffered buckets; `buckets[]` lists `scope`/`sender_id`/`count`/`elapsed_seconds`/`phase` (`typing`/`speculating`/`finalizing`)/`has_inflight`/`has_speculative_dispatch` for each bucket) |
| `memory` | `object` | Long-term memory (`count`: number of entries) |
| `cognitive` | `object` | Cognitive service (`enabled`, `queue`) |
| `scheduler` | `object` | Automations summary (`available`, `count`, `running`; identical to `automations`) |
| `automations` | `object` | Automations summary identical to `scheduler` |
| `api` | `object` | Runtime API configuration (`enabled`, `host`, `port`, `openapi_enabled`) |
| `skills` | `object` | Skill statistics containing `tools`, `toolsets`, `agents`, `pipelines`, `commands`, and `anthropic_skills` sub-objects |
| `models` | `object` | Model configurations; generative models include `model_name`, redacted `api_url`, canonical `api_mode` (`openai.chat_completions` / `openai.responses` / `anthropic.messages`), `thinking_enabled`, `thinking_param_enabled`, `thinking_tool_call_compat`, `reasoning_content_replay`, `system_prompt_as_user`, `responses_tool_choice_compat`, `responses_force_stateless_replay`, `prompt_cache_enabled`, `reasoning_enabled`, and `reasoning_effort` |

Each category under `skills` provides a lightweight summary: `tools` is the master table of currently callable tools, `toolsets` breaks out toolset tools under `skills/toolsets/`, `agents` corresponds to `skills/agents/`, `pipelines` corresponds to `skills/pipelines/`, `commands` corresponds to `skills/commands/`, and `anthropic_skills` corresponds to global Anthropic Skills. Standard registry sub-object structure:

```json
{
  "count": 12,
  "loaded": 12,
  "items": [
    { "name": "get_time", "loaded": true, "calls": 5, "success": 5, "failure": 0 }
  ]
}
```

`toolsets` additionally includes `categories[]` for grouping by toolset category; `commands` additionally includes total counts of `aliases` and `subcommands`; `pipelines` additionally includes `hot_reload` to observe whether the pipeline hot-reload watcher is running.

`models` sub-object structure (URLs are redacted to preserve only scheme + host; embedding/rerank models return only `model_name` and `api_url`):

```json
{
  "chat_model": {
    "model_name": "claude-sonnet-4-20250514",
    "api_url": "https://api.example.com/...",
    "api_mode": "openai.responses",
    "thinking_enabled": false,
    "thinking_param_enabled": true,
    "thinking_tool_call_compat": true,
    "reasoning_content_replay": true,
    "system_prompt_as_user": false,
    "responses_tool_choice_compat": false,
    "responses_force_stateless_replay": false,
    "reasoning_enabled": true,
    "reasoning_effort": "high"
  },
  "embedding_model": { "model_name": "text-embedding-3-small", "api_url": "https://api.example.com/..." }
}
```

Note: `thinking_param_enabled` is enabled by default and only controls the top-level `thinking` parameter automatically generated from `thinking_enabled`; it does not affect effort or explicit caller overrides. `reasoning_content_replay` is enabled by default; when disabled, plaintext, summary, signature, or encrypted reasoning material is not sent upstream. `responses_tool_choice_compat` and `responses_force_stateless_replay` are normally kept `false` and should only be enabled when an `openai.responses`-compatible gateway does not support official object-form `tool_choice` or stateful turn continuation.

#### External Probe Response Fields

| Field | Type | Description |
|---|---|---|
| `ok` | `bool` | Whether all probe results returned `status=ok` |
| `timestamp` | `string` | ISO timestamp |
| `results` | `array` | List of check results per endpoint |

Individual check result:

| Field | Type | Description |
|---|---|---|
| `name` | `string` | Endpoint name (e.g., `chat_model`, `onebot_ws`) |
| `status` | `string` | `ok` / `error` / `skipped` |
| `model_name` | `string` | Associated model name (HTTP endpoints) |
| `url` | `string` | Redacted probe URL (HTTP endpoints) |
| `http_status` | `int` | HTTP response status code (only when `ok`) |
| `latency_ms` | `float` | Response latency in milliseconds (only when `ok`) |
| `error` | `string` | Error message (only when `error`) |
| `reason` | `string` | Skip reason (only when `skipped`, e.g., `empty_url`) |
| `host` / `port` | `string` / `int` | Host and port for WebSocket endpoints |

Note: HTTP probes here are "reachability/connectivity probes." As long as an HTTP response is received, it is recorded as `status=ok`; the actual service health should be interpreted together with `http_status`.
When Naga integration is disabled, `naga_model` appears in the results with `status=skipped` and `reason=naga_integration_disabled`.

### Long-Term Memory

- `GET /api/v1/memory`
- Query parameters:
  - `q`: Keyword filter (optional)
  - `top_k`: Maximum number of entries to return (optional, positive integer)
  - `time_from` / `time_to`: ISO time-range filter (optional)

- `POST /api/v1/memory`: Create a memory with `{"fact":"..."}`. Returns `201` on success; duplicate content returns the UUID of the already-committed record.
- `PATCH /api/v1/memory/{uuid}`: Update a memory with `{"fact":"..."}`. Returns `200` on success.
- `DELETE /api/v1/memory/{uuid}`: Delete a memory. Returns `200` on success; nonexistent UUID returns `404`.

Create, update, and delete operations serialize and persist atomically to disk first before publishing the in-memory state; persistence failures return `500` and preserve the original record so the caller can retry once the fault is resolved. Cancelling while waiting for the commit lock makes no changes; cancelling after the actual write has begun waits for both the file and in-memory commits to finish. The storage format remains backward-compatible.

Time filtering accepts ISO timestamps with `Z`, explicit UTC offsets, or no timezone. Timezone-naive query timestamps and naive `created_at` values in legacy records are both interpreted in the Bot host system's local timezone (using the offset on that date) and converted to UTC before comparison; offset-aware timestamps are compared at their actual instant. Both bounds are inclusive; if start is later than end, the bounds are swapped automatically. Invalid query timestamps return `400`, and records with unparseable creation timestamps are skipped when time filtering is active. `created_at` in responses preserves the original stored string.

### Meme Library

- `GET /api/v1/memes`
  - Query parameters:
    - `q`: General query term or list keyword filter (optional)
    - `query_mode`: `keyword` / `semantic` / `hybrid`
    - `keyword_query`: Separate keyword query term (optional)
    - `semantic_query`: Separate semantic query term (optional)
    - `top_k`: Number of retrieval candidates; prioritized for retrieval when query terms are provided
    - `enabled`: `true/false` (optional)
    - `animated`: `true/false` (optional)
    - `pinned`: `true/false` (optional)
    - `sort`: `updated_at` / `use_count` / `created_at`
    - `page` / `page_size`
- `GET /api/v1/memes/stats`
- `GET /api/v1/memes/{uid}`
- `GET /api/v1/memes/{uid}/blob`
- `GET /api/v1/memes/{uid}/preview`
- `PATCH /api/v1/memes/{uid}`
- `DELETE /api/v1/memes/{uid}`
- `POST /api/v1/memes/{uid}/reanalyze`
- `POST /api/v1/memes/{uid}/reindex`

Notes:
- Meme library entries use unified image `uid`s, consistent with regular image `<attachment uid="..."/>` semantics.
- Ingestion text and vector indexing use only plain-text `description + tags + aliases`, without relying on OCR.
- Background reanalysis uses a two-stage LLM pipeline: classify first, then describe.
- Entries can still be edited or deleted during reanalysis; before committing results, edit revision and record identity are checked and stale results are discarded, including "not a meme" deletion verdicts from older tasks. Old analyses will never overwrite manual edits, resurrect deleted entries, or affect a newly ingested record with the same UID.
- Usage counts incremented by sending memes do not invalidate an analysis; the analysis updates only generated fields and preserves the latest count. Final record and vector writes finalize serially per entry, and cancellation waits for any started writes to complete. Temporary files from multi-frame GIF reanalysis are cleaned up independently per task.

### Automations

- `GET /api/v1/automations/catalog`
- `POST /api/v1/automations/validate`
- `GET /api/v1/automations`
- `POST /api/v1/automations`
- `GET /api/v1/automations/{task_id}`
- `PATCH /api/v1/automations/{task_id}`
- `DELETE /api/v1/automations/{task_id}`

`GET /api/v1/automations` returns:

```json
{
  "count": 1,
  "items": [
    {
      "task_id": "task_daily_report",
      "task_name": "每日摘要",
      "start_kind": "cron",
      "enabled": true,
      "consume_ai_loop": true,
      "auto_send_final": true,
      "address": "group:123456",
      "nodes": [
        {"id": "start", "type": "start", "kind": "cron", "cron": "0 9 * * *"},
        {"id": "main", "type": "llm.main", "prompt": "总结昨天群里的待办。", "emit": true, "store_output": true, "output_var": "summary"}
      ],
      "edges": [{"from": "start", "to": "main"}],
      "ui": {"zoom": 1, "pan": {"x": 40, "y": 40}, "positions": {"start": {"x": 0, "y": 0}}},
      "next_run_time": "2026-06-07T09:00:00+08:00"
    }
  ]
}
```

Either shorthand creation or a full graph may be submitted; `PATCH` submits only the fields to modify, or can use `patch_nodes` to update individual nodes. Shorthand example:

```json
{
  "task_id": "task_daily_review",
  "task_name": "每日复盘",
  "kind": "cron",
  "cron": "0 9 * * *",
  "prompt": "请总结昨天的待办，并提醒我今天优先处理前三项。",
  "address": "wechat:12345678"
}
```

- New IDs allow only letters, digits, `_`, `.`, `:`, and `-`, up to 96 characters.
- `POST /api/v1/automations/validate` validates the full graph without saving, returning `{ "ok": true, "issues": [{ "path": "start.channels", "message": "..." }] }`. Validation covers 5-field cron expressions, zero-padded `HH:MM`, ISO datetimes, clock windows, positive integer `max_executions`, node IDs / runtime required fields, branch option/case outgoing edges, and reachability from `start`. Creation, updates, and re-enabling use the same rules; invalid configurations return `400` and do not create an APScheduler job. Explicitly submitting `nodes: []` is rejected as an empty graph and is not expanded into the default shorthand.
- `catalog` additionally returns `node_type_meta` and lists of `tools` / `toolsets` / `agents` names for canvas node palettes and inspector dropdowns.
- Tool and `llm.*` nodes support `store_output` (default `true`) and `output_var`; when enabled, downstream nodes can read that node's output via `{{name}}`.
- `llm.blank` / `llm.agent` / `llm.main` support `extract_vars` (`[{ "name", "description" }]`), injecting an `extract_<name>` tool for the model to write extra variables. `branch.llm` does not support this.
- When `consume_ai_loop=false`, event workflows execute in the background without blocking or waiting for the main AI.
- Normal message workflows can use `trigger.message_id` / `message_ids` / `attachments` / `message_content` / `reply_context` / `queue_lane` / `batch_scope` / `batched_count` / `current_input_is_batched`; these represent the single current message prior to entering `MessageBatcher`.
- `PATCH {"enabled": false}` removes the scheduled job and sets `next_run_time=null`; re-enabling validates first before restoring the job.
- `PATCH` can use `max_executions: null` / `cooldown_seconds: null` to clear existing limits; explicitly submitting `address` discards old `target_id` / `target_type` after full-payload or `merge` merging and recomputes compatibility fields from the canonical address; submitting `address: null` clears the target.
- Tasks may include `ui` (node coordinates, zoom, pan), which is ignored at runtime.
- Canonical delivery addresses are recommended for `address`: `qq:<QQ_ID>`, `group:<GROUP_ID>`, or `wechat:<LOGICAL_QQ_ID>`.
- All `/api/v1/automations*` routes use Runtime API `X-Undefined-API-Key` authentication.
- Legacy `scheduled_tasks.json` is converted once to the new format only on startup when `automations.json` does not yet exist; the old file is neither deleted nor dual-written.

### chiliarch Native Channel

- `GET /api/v1/chiliarch/status`: Local channel status, regular user identity, runtime capacity, and active session count.
- Uses standard `X-Undefined-API-Key` Runtime authentication; does not return pairing credentials or private state contents.
- `mailbox_ready` indicates the local mailbox is ready, and `transport_attempt` indicates the currently attempted transport; neither guarantees platform network connectivity.
- `supports_task_workdir` is always `false`. The channel itself does not depend on `api.enabled`, whereas this endpoint requires Runtime API to be enabled.

For installation, pairing, and native tools, see [chiliarch Integration](chiliarch.md).

### WeChat ClawBot / iLink

- `GET /api/v1/weixin`: Service status, account connection states, and media capabilities.
- `POST /api/v1/weixin/login`: Create a QR code login session. Body is `{"alias":"primary","qq_id":12345678}`; first submission with an administrator identity returns `409`, a warning, and a `confirmation_token`, and resubmitting the same parameters together with the token proceeds.
- `GET /api/v1/weixin/login/{session_id}`: Poll scan, verification code, confirmation, or expiration status.
- `GET /api/v1/weixin/login/{session_id}/qr.png`: QR code PNG with no-cache response headers.
- `POST /api/v1/weixin/login/{session_id}/refresh`: Refresh the QR code.
- `POST /api/v1/weixin/login/{session_id}/verify`: Submit `{"code":"123456"}`.
- `DELETE /api/v1/weixin/login/{session_id}`: Cancel an incomplete login session.
- `PATCH /api/v1/weixin/accounts/{alias}`: Submit `{"enabled":false}` to enable/disable an account, or `{"qq_id":12345678}` to rebind its logical identity; rebinding to a high-privilege identity likewise requires secondary confirmation.
- `DELETE /api/v1/weixin/accounts/{alias}`: Stop the account and delete local binding credentials.
- `GET /api/v1/weixin/pending` / `DELETE /api/v1/weixin/pending/{record_id}`: View or dismiss unknown-source quarantine records.
- `GET /api/v1/weixin/audit?limit=100`: Read recent account management audit entries.

Public responses never return the iLink token, account ID, peer ID, or raw QR code payload. All endpoints follow Runtime API Key authentication; the WebUI uses the Management proxy. For identity mapping, security boundaries, and media limits, see [WeChat iLink Integration](wechat-ilink.md).

### Cognitive Memory Search / Profiles

- `GET /api/v1/cognitive/events?q=...`
  - Additional supported parameters: `target_user_id`, `target_group_id`, `sender_id`, `request_type`, `top_k`, `time_from`, `time_to`
- `GET /api/v1/cognitive/profiles?q=...`
  - Additional supported parameters: `entity_type`, `top_k`
- `GET /api/v1/cognitive/profile/{entity_type}/{entity_id}`

Note: These endpoints are only available when `cognitive.enabled = true`; otherwise an error is returned.

### Slash Command Metadata

- `GET /api/v1/commands`
- `GET /api/v1/commands/{command_name}`

Query parameters:

- `scope`: `webui` / `private` / `group`, defaults to `webui`. `webui` filters according to the actual execution path of WebChat virtual private chat: the identity remains `system#42`, while the permission subject uses `superadmin_qq` from the configuration.
- `q`: Filter by command name, alias, description, usage, and subcommands (optional).
- `include_hidden`: Whether to include commands with `show_in_help=false`, defaults to `false`.
- `include_unavailable`: Whether to return commands unavailable under the current scope/permission, annotating the reason in `unavailable_reason`; defaults to `false`.
- `sender_id` / `user_id` / `group_id`: When `scope=private` or `scope=group`, optionally specifies the identity used for permission and visibility policy evaluation.

The response contains `commands[]`. Command entries provide `name`, `trigger`, `description`, `usage`, `example`, `permission`, `allow_in_private`, `aliases`, `alias_triggers`, `subcommands[]`, `inference`, `available`, and `unavailable_reason`; subcommand entries provide `name`, `trigger`, `description`, `args`, `usage`, `permission`, `allow_in_private`, `available`, and `unavailable_reason`. The WebUI `/` autocomplete palette uses `GET /api/v1/commands?scope=webui`, ensuring displayed entries match actual WebChat command dispatch.

### WebUI AI Chat Guide

- [WebUI AI Chat (Special Private Chat)](#webui-ai-chat-special-private-chat)
- [Event types](#event-types)
- [WebUI AI Chat Conversations](#webui-ai-chat-conversations)
- [WebUI AI Chat History](#webui-ai-chat-history)
- [WebUI AI Chat Jobs](#webui-ai-chat-jobs)
- [Schemas / Appendix](#schemas--appendix)

Undefined Chat uses the exact same set of Runtime Chat endpoints as its authoritative contract. Clients can access the Runtime API directly, with Tauri handling API Key injection, secure storage, SSE subscription, JSON fallback, uploads/downloads, and HTML preview isolation; local drafts or frontend caches must never be treated as the source of truth for conversations or history.

### WebUI AI Chat (Special Private Chat)

- `POST /api/v1/chat`
- Body:

```json
{
  "message": "你好",
  "conversation_id": "legacy-system-42",
  "stream": false
}
```

- `stream = false` returns synchronous JSON, but the backend still creates a WebChat job and waits for its completion; sending again while the same conversation is running or finalizing history to disk returns `409`, while different conversations can run concurrently.
- When `stream = true`, Runtime creates a WebChat job and streams SSE over the legacy endpoint; the WebUI uses the job query endpoints by default to resume events.
- `conversation_id` is optional; when omitted, the compatibility default conversation `legacy-system-42` is used, and passing a nonexistent conversation ID returns `404`.
#### Event types

- `meta`: Session metadata.
- `stage`: Current top-level AI processing stage, used by the WebUI to display real-time status and total elapsed time next to the `AI` badge; payload has the form `{"job_id":"...","stage":"waiting_model","elapsed_ms":1234,"detail":"..."}`.
- `agent_stage`: Current internal stage of a specific Agent; payload includes `webchat_call_id`, `stage`, `stage_elapsed_ms`, `elapsed_ms`, and `agent_name`. In-flight queries may return a current snapshot with `transient=true`; such snapshots are not written to history.
- `tool_start` / `tool_end`: Tool execution start and end.
- `agent_start` / `agent_end`: Agent invocation start and end.
- `requires_action`: Reserved for future Human-in-the-loop authorization, parameter supplementation, or confirmation actions; sensitive fields in the payload are masked, and the payload is preserved in job events and history `webchat.events`.
- `message`: Final AI/command output segment.
- `done`: Final summary (identical in structure to the non-streaming JSON response).
- `error`: Job failure or cancellation.

#### Lifecycle / Display Conventions

- WebChat does not emit model token-level text deltas or tool argument deltas; message body text is displayed via `message` events, and tools are displayed strictly via lifecycle events.
- `stage`, `agent_stage`, `webchat.calls`, `webchat.timeline`, `current_tool_calls`, and `duration_ms` are display-only metadata and are not injected as AI-context into subsequent turns.
- Tool end event payloads include `duration_ms` whenever available. In-flight job snapshots return still-running tools / Agents and their backend-computed `duration_ms` in `current_tool_calls`.
- A job snapshot's `current_timeline` contains the complete display timeline up to `last_seq` (message bodies, completed and running calls, and embedded Agent timelines); after accepting the snapshot, the client resumes events from that sequence number. Only the SSE/JSON incremental event replay buffer is capped at the latest 1,000 items—full display snapshots and history do not truncate earlier content because of it.
- The WebUI polls every 0.5 seconds; between polls, local time is temporarily incremented for display and recalibrated against the Runtime value on the next poll.
- Concurrent tools emit end events in order of actual completion, while LLM tool message backfilling preserves the original order required by the model.
- Tool / Agent event payloads are enriched by the backend with call-chain fields: `webchat_call_id`, `parent_webchat_call_id`, `depth`, and `agent_path`.
- Tool / Agent event payloads are enriched by the backend with `status`, typically `running`, `done`, `error`, or `cancelled`. If any calls remain unclosed when a job fails or is cancelled, history metadata fills in their failed/cancelled terminal state during unified persistence.
- When expanding a tool / Agent call block in the WebUI, `arguments_preview` and `result_preview` generated by Runtime are displayed in separate Input / Output sections. Previews recursively mask common sensitive fields and truncate by length; previews are not a security boundary, so tool implementations should still avoid writing full credentials into result text.
- Tool event payloads may carry `ui_hint`: `webchat_private_send` indicates that the same WebChat private reply has already been displayed via a `message` event; `webchat_end` indicates `end` succeeded so the tool block can hide duplicate success output.

Behavioral conventions:

- Fixed virtual private chat identity from the AI's perspective: `system` (`id = 42`). Multiple conversations only isolate WebChat history files and frontend lists; they do not alter `RequestContext`, `sender_id`, `user_id`, permissions, or the user identity seen by the AI.
- Permission perspective: `superadmin`.
- If the input starts with `/`, it is dispatched as a private chat command (subject to each command's `allow_in_private` availability policy).
- WebChat conversations are persisted in `data/webchat/conversations/<conversation_id>.json`, one JSON file per conversation. Deleting a conversation deletes its corresponding JSON file; no single global conversations JSON is written.
- Conversation creation, renaming, clearing, legacy history migration, title state, and title generation update the visible cache only after persistent writes succeed; disk write failures preserve the last successful state. Failed deletions also preserve the conversation and title task so they can be retried. Cancelling a request after a persistent operation has started waits for file and cache commits to converge before releasing the conversation lock.
- On first load, legacy `data/history/private_42.json` or in-memory records from the legacy history manager are automatically migrated to `legacy-system-42`, and a migration marker is written to `data/webchat/legacy_private_42_migrated.json`. If migration fails to write to disk, the completion marker is not written so it can be retried after storage recovers. As long as the marker exists, migration will not run again; even if the migrated conversation is deleted, it will not be restored from the legacy file again.

### WebUI AI Chat Conversations

- `GET /api/v1/chat/conversations`: List WebChat conversations; response includes `conversations`, `active_job`, `default_conversation_id`, and `virtual_user_id`.
- `POST /api/v1/chat/conversations`: Create a new conversation with optional body `{"title":"..."}`. When no title is provided, a temporary title is used initially.
- `PATCH /api/v1/chat/conversations/{conversation_id}`: Rename a conversation with body `{"title":"..."}`. Manual titles are marked as `manual` and will not be overwritten by automatic title generation later.
- `DELETE /api/v1/chat/conversations/{conversation_id}`: Delete the conversation JSON. Shares a serialization boundary with accepting new jobs; returns `409` if the target conversation has a WebChat job running or finalizing history to disk, and creating a new job for a deleted conversation returns `404`.

Conversation titles are maintained by the backend. After the first user message is written, the first several characters of the initial prompt are used as a temporary title; once the conversation has both its first question and first answer, the backend invokes the title-generation model with "first question + first answer" to produce a formal title. Title generation includes state and content-hash checks to prevent stale titles from overwriting newer content during concurrent replies, manual renames, or history changes.

### WebUI AI Chat History

- `GET /api/v1/chat/history?conversation_id=<id>&limit=50&before=<cursor>`
- Paginates the virtual private chat `system#42` history for the specified WebChat conversation. Returns the latest page by default, with `conversation_id/items/has_more/next_before/total` in the response; to load older history, pass the previously returned `next_before` back as `before`. When `conversation_id` is omitted, the default compatibility conversation is read.
- For replies produced by a WebChat job, the Bot history item may include `webchat` display metadata. See the collapsible block below for a full example and [Schemas / Appendix](#schemas--appendix) for field schemas.

<details>
<summary>Expand full history example</summary>

```json
{
  "role": "bot",
  "content": "最终回复文本，可为空",
  "timestamp": "2026-05-30 12:00:00",
  "webchat": {
    "display_only": true,
    "job_id": "9c1...",
    "mode": "chat",
    "status": "done",
    "created_at": 1780123200.0,
    "finished_at": 1780123201.5,
    "duration_ms": 1500,
    "timeline": [
      {
        "type": "call",
        "seq": 2,
        "call": {
          "webchat_call_id": "call_agent",
          "name": "web_agent",
          "is_agent": true,
          "status": "done",
          "duration_ms": 900,
          "children": [
            {
              "webchat_call_id": "call_agent/call_search",
              "parent_webchat_call_id": "call_agent",
              "name": "search",
              "is_agent": false,
              "status": "done",
              "result_preview": "摘要",
              "duration_ms": 420,
              "children": []
            }
          ]
        }
      },
      {
        "type": "message",
        "seq": 4,
        "content": "中间回复文本",
        "elapsed_ms": 860
      }
    ],
    "calls": [
      {
        "webchat_call_id": "call_agent",
        "parent_webchat_call_id": "",
        "tool_call_id": "call_agent",
        "name": "web_agent",
        "is_agent": true,
        "status": "done",
        "duration_ms": 900,
        "children": [
          {
            "webchat_call_id": "call_agent/call_search",
            "parent_webchat_call_id": "call_agent",
            "tool_call_id": "call_search",
            "name": "search",
            "is_agent": false,
            "status": "done",
            "result_preview": "摘要",
            "duration_ms": 420,
            "children": []
          }
        ]
      }
    ],
    "events": [
      {
        "seq": 2,
        "event": "tool_start",
        "payload": {
          "job_id": "9c1...",
          "tool_call_id": "call_1",
          "name": "search",
          "arguments_preview": "{\"q\":\"test\"}",
          "is_agent": false
        }
      },
      {
        "seq": 4,
        "event": "message",
        "payload": {
          "job_id": "9c1...",
          "content": "中间回复文本"
        }
      },
      {
        "seq": 5,
        "event": "tool_end",
        "payload": {
          "job_id": "9c1...",
          "tool_call_id": "call_1",
          "name": "search",
          "ok": true,
          "duration_ms": 420,
          "result_preview": "摘要",
          "is_agent": false
        }
      }
    ]
  }
}
```

</details>

`webchat.timeline` is the authoritative display sequence generated by the backend, interleaving top-level tool / Agent call nodes and message segments by `seq`; after a page refresh, the frontend prioritizes it to faithfully render the same AI bubble. `webchat.calls` is the call tree aggregated by the backend from lifecycle events, containing each tool / Agent's input preview, output preview, status, duration, `children`, and intra-node `timeline`; intra-node `timeline` restores the true chronological order of "sub-tools / sub-Agents / message text" inside an Agent, while Agent stages are restored only as summary status lines. `webchat.events` preserves the raw lifecycle / message events for legacy history compatibility and diagnostics, and is never injected as AI conversation context for later turns. If a job produces no message text but has tool events, the history API still returns that Bot item with `content` set to an empty string.
- `DELETE /api/v1/chat/history?conversation_id=<id>`
- Clears only the `system#42` chat history of the specified WebChat conversation without deleting long-term memory, cognitive memory, profiles, or other WebChat conversations.
- Returns `409` if the target conversation has a WebChat job running or finalizing history to disk, preventing old jobs from writing back into cleared history.

### WebUI AI Chat Jobs

- `POST /api/v1/chat/jobs`: Create a background job. Supports both the legacy body `{"message":"...","conversation_id":"..."}` and the structured body `{"message":{"text":"...","attachment_ids":["..."],"references":[{"message_id":"...","quote":"..."}]},"conversation_id":"..."}`; `conversation_id` is optional. When retrying the last plain-text user message after cancellation, `reuse_previous_user_message: true` can be passed; Runtime requires the last visible user history entry to match the current text identically and skips writing a duplicate user history entry.
- WebChat jobs are single-flight per conversation; creating a new job while the target conversation already has a job running or finalizing history to disk returns `409`. Different conversations can run concurrently. The compatible non-streaming `POST /api/v1/chat` uses the same per-conversation job lock and simply waits for completion to return a synchronous result.
- Once Runtime begins shutting down, new job and sync/SSE chat requests return `503`; any history writes that had already entered the creation phase converge first before those jobs are cancelled and finalized. If pre-writing history for a structured message fails, the unstarted job is rolled back with nothing appended to cache or disk, allowing a normal retry once storage recovers. If cancellation occurs after the atomic history write has already committed, that user history entry is preserved without leaving behind an unstarted active job.
- Attachments are uploaded first via `POST /api/v1/chat/attachments` using multipart, with Runtime returning attachment metadata; when sending a message, pass only the Runtime-generated `attachment_ids`. Clients must not concatenate local file contents, download URLs, or temporary cache paths into `message.text`.
- Quoted content is submitted via structured `references`. Runtime writes references into history metadata and generates AI-visible context as needed; clients must not concatenate quote blocks into the final history as the source of truth.
- `GET /api/v1/chat/jobs/active?conversation_id=<id>`: Returns the compatibility field `job` and active `jobs[]`. When omitted, `jobs[]` includes all running WebChat jobs and `job` is the latest active job; when `conversation_id` is provided, only the active job for the target conversation is returned.
- `GET /api/v1/chat/jobs/{job_id}`: Query job status, last event sequence number, and aggregated output.
- `GET /api/v1/chat/jobs/{job_id}/events?after=<seq>&conversation_id=<id>`: Query incremental events after `seq`; returns JSON by default. `conversation_id` is optional; when provided, it must match the conversation owning the job, otherwise `404` is returned to prevent accidental cross-conversation resumption after refresh, disconnect, or switching clients.
- `GET /api/v1/chat/jobs/{job_id}/events?after=<seq>&format=json` or request header `Accept: application/json`: Explicit JSON query. Response includes:

```json
{
  "job": {
    "job_id": "9c1...",
    "status": "running",
    "last_seq": 5,
    "elapsed_ms": 2400,
    "duration_ms": null,
    "current_stage": "waiting_tools",
    "current_stage_elapsed_ms": 1200,
    "current_agent_stages": [
      {
        "job_id": "9c1...",
        "webchat_call_id": "call_agent",
        "agent_name": "web_agent",
        "stage": "waiting_model",
        "stage_elapsed_ms": 900,
        "elapsed_ms": 2400,
        "transient": true
      }
    ],
    "current_tool_calls": [
      {
        "job_id": "9c1...",
        "webchat_call_id": "call_agent",
        "name": "web_agent",
        "status": "running",
        "is_agent": true,
        "started_at": 1760000000.0,
        "duration_ms": 2400,
        "current_stage": "waiting_model",
        "current_stage_elapsed_ms": 900
      }
    ]
  },
  "after": 5,
  "last_seq": 5,
  "events": [
    {
      "seq": 5,
      "event": "agent_stage",
      "payload": {
        "webchat_call_id": "call_agent",
        "stage": "waiting_model",
        "stage_elapsed_ms": 900,
        "transient": true
      }
    }
  ]
}
```

`events` contains only persistent events after `after` plus the current running stage snapshot. Snapshots reuse the current `last_seq` so clients can resume polling by `job_id + seq` after a refresh or disconnect, without advancing the sequence number or writing duplicates into history.

Terminal events `done`, `error`, or `cancelled` may be published before history persistence and job finalization finish. Clients should continue polling the job until the snapshot reports `history_finalized = true`, and only then reload history and release the conversation send lock; this field becomes `true` only once history is complete and the job has released its lock on the conversation, matching the threshold at which Runtime accepts the next job. Both the detail endpoint and the JSON events endpoint use the same completion signal.

Runtime maintains events, top-level stages, Agent stages, and duration snapshots under the same job condition lock, so JSON queries and compatible SSE streams always observe a consistent job state.
- `GET /api/v1/chat/jobs/{job_id}/events?after=<seq>` with request header `Accept: text/event-stream`: Compatible SSE subscription; SSE frames include `id: <seq>`, and keep-alive comment frames are sent during prolonged periods without events.
- `POST /api/v1/chat/jobs/{job_id}/cancel`: Cancel a running job.

Unfinished jobs are not recovered after a Runtime API process restart; already-persisted chat history remains readable via the history endpoint.

### Schemas / Appendix

#### `webchat.events`

```json
[
  {
    "seq": 5,
    "event": "tool_end",
    "payload": {
      "job_id": "9c1...",
      "tool_call_id": "call_1",
      "webchat_call_id": "call_1",
      "parent_webchat_call_id": "",
      "name": "search",
      "status": "done",
      "duration_ms": 420,
      "arguments_preview": "{\"q\":\"test\"}",
      "result_preview": "摘要"
    }
  }
]
```

#### `webchat.calls`

```json
[
  {
    "webchat_call_id": "call_agent",
    "parent_webchat_call_id": "",
    "name": "web_agent",
    "is_agent": true,
    "status": "done",
    "duration_ms": 900,
    "children": []
  }
]
```

#### History Response

```json
{
  "conversation_id": "legacy-system-42",
  "items": [
    {
      "role": "bot",
      "content": "最终回复文本",
      "webchat": {
        "display_only": true,
        "duration_ms": 1500,
        "timeline": [],
        "calls": [],
        "events": []
      }
    }
  ],
  "has_more": false,
  "next_before": null,
  "total": 1
}
```

### Tool Invocation API

Requires `tool_invoke_enabled = true` to be explicitly enabled in configuration. When disabled, all tool invocation endpoints return `403`.

#### List Available Tools

- `GET /api/v1/tools`

Returns the list of available tools after three-layer filtering via `expose` / `allowlist` / `denylist`, with each item formatted as an OpenAI function calling schema.

Example response:

```json
{
  "count": 5,
  "tools": [
    {
      "type": "function",
      "function": {
        "name": "get_current_time",
        "description": "获取当前系统时间",
        "parameters": { "type": "object", "properties": { ... } }
      }
    }
  ]
}
```

#### Invoke a Specific Tool

- `POST /api/v1/tools/invoke`

Request body:

```json
{
  "tool_name": "automation.create",
  "args": { "kind": "cron", "cron": "0 9 * * *", "prompt": "..." },
  "context": {
    "request_type": "group",
    "group_id": 123456,
    "user_id": 789,
    "sender_id": 789
  },
  "callback": {
    "enabled": true,
    "url": "https://example.com/callback",
    "headers": { "X-Secret": "xxx" }
  }
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `tool_name` | Yes | Full tool name (must be in the filtered available list) |
| `args` | Yes | Tool arguments (JSON object) |
| `context` | No | Request context; defaults to a virtual context with `request_type="api"` when omitted |
| `callback` | No | Callback configuration; when enabled, executes asynchronously and POSTs the result to the webhook URL |

`context` subfields:

| Subfield | Type | Description |
|----------|------|-------------|
| `request_type` | `string` | Request source type, defaults to `"api"`; may also be `"group"` or `"private"` to simulate group/private chat context |
| `group_id` | `int` | Group ID (used when `request_type="group"`) |
| `user_id` | `int` | User QQ ID (used by tools to query history/profiles, etc.) |
| `sender_id` | `int` | Sender QQ ID (used for permission checks) |

`callback` subfields:

| Subfield | Type | Required | Description |
|----------|------|----------|-------------|
| `enabled` | `bool` | Yes | Whether callback is enabled |
| `url` | `string` | Yes (when `enabled=true`) | Webhook URL (supports HTTP and HTTPS) |
| `headers` | `object` | No | Custom callback request headers (key-value pairs) |

**Synchronous response** (without callback):

```json
{
  "ok": true,
  "request_id": "uuid",
  "tool_name": "get_current_time",
  "result": "2026-03-13T12:00:00+08:00",
  "duration_ms": 15.2
}
```

**Asynchronous response** (with callback enabled):

```json
{
  "ok": true,
  "request_id": "uuid",
  "tool_name": "get_current_time",
  "status": "accepted"
}
```

Body POSTed by callback to the webhook URL:

```json
{
  "request_id": "uuid",
  "tool_name": "get_current_time",
  "ok": true,
  "result": "...",
  "duration_ms": 15.2,
  "error": null
}
```

**Error response** (tool execution failure or timeout):

```json
{
  "ok": false,
  "request_id": "uuid",
  "tool_name": "get_current_time",
  "error": "Execution timed out after 120s",
  "duration_ms": 120001.5
}
```

#### Error Status Codes

| Status Code | Meaning |
|-------------|---------|
| `400` | Malformed request body (missing `tool_name`, `args` is not an object, invalid callback URL, etc.) |
| `401` | Authentication failed (missing or mismatched `X-Undefined-API-Key`) |
| `403` | Tool invocation API is disabled (`tool_invoke_enabled = false`) |
| `404` | Specified tool is not in the available list (filtered out by `denylist` / `expose`) |

#### Tool Filtering Logic

Filtering precedence: `denylist` > `allowlist` > `expose`.

- When `denylist` is non-empty, matching entries are excluded first.
- When `allowlist` is non-empty, only matching entries are kept (`expose` is ignored).
- Otherwise, filter by `expose` scope:
  - `tools`: Base tools only (names without `.`)
  - `toolsets`: Toolset tools only (names containing `.` and not prefixed with `mcp.`)
  - `tools+toolsets`: Base tools + toolsets (default)
  - `agents`: Agents only
  - `all`: All tools (excluding `anthropic_skills`)

#### Callback URL Requirements

- Supports HTTP and HTTPS (the scheme must be `http://` or `https://`; other protocols such as `ftp://` are rejected).
- Direct private/loopback/link-local IP literals are rejected (e.g., `127.0.0.1`, `10.x`, `192.168.x`, `::1`); domain names pass validation.
- Callback timeout is controlled independently by `tool_invoke_callback_timeout`.
- Callback failures do not affect the execution result of the tool invocation; only a log entry `[ToolInvoke] 回调失败` is recorded.

## 5. cURL Examples

```bash
API="http://127.0.0.1:8788"
KEY="changeme"

curl -H "X-Undefined-API-Key: $KEY" "$API/api/v1/probes/internal"
curl -H "X-Undefined-API-Key: $KEY" "$API/api/v1/memory?q=偏好"
curl -H "X-Undefined-API-Key: $KEY" "$API/api/v1/cognitive/profiles?q=user"
curl -H "X-Undefined-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"message":"/help"}' \
  "$API/api/v1/chat"

curl -N -H "X-Undefined-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -H "Accept: text/event-stream" \
  -d '{"message":"你好","stream":true}' \
  "$API/api/v1/chat"

JOB_ID="$(curl -s -H "X-Undefined-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"message":"你好"}' \
  "$API/api/v1/chat/jobs" | jq -r .job_id)"
curl -H "X-Undefined-API-Key: $KEY" \
  "$API/api/v1/chat/jobs/$JOB_ID/events?after=0&format=json"

curl -N -H "X-Undefined-API-Key: $KEY" \
  -H "Accept: text/event-stream" \
  "$API/api/v1/chat/jobs/$JOB_ID/events?after=0"

# List available tools (requires tool_invoke_enabled = true)
curl -H "X-Undefined-API-Key: $KEY" "$API/api/v1/tools"

# Invoke tool synchronously
curl -X POST -H "X-Undefined-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"tool_name":"get_current_time","args":{"format":"iso"}}' \
  "$API/api/v1/tools/invoke"

# Asynchronous invocation with callback
curl -X POST -H "X-Undefined-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"tool_name":"get_current_time","args":{},"callback":{"enabled":true,"url":"https://webhook.site/xxx"}}' \
  "$API/api/v1/tools/invoke"
```

## 6. WebUI Proxy Calls (Recommended)

The WebUI does not expose `auth_key` directly to the frontend; instead, it proxies requests through the backend to the main process Runtime API:

- `GET /api/runtime/probes/internal`
- `GET /api/runtime/probes/external`
- `GET /api/runtime/memory`
- `GET /api/runtime/automations/catalog`
- `POST /api/runtime/automations/validate`
- `GET /api/runtime/automations`
- `POST /api/runtime/automations`
- `GET /api/runtime/automations/{task_id}`
- `PATCH /api/runtime/automations/{task_id}`
- `DELETE /api/runtime/automations/{task_id}`
- `GET /api/runtime/cognitive/events`
- `GET /api/runtime/cognitive/profiles`
- `GET /api/runtime/cognitive/profile/{entity_type}/{entity_id}`
- `GET /api/runtime/commands`
- `GET /api/runtime/commands/{command_name}`
- `GET /api/runtime/chat/conversations`
- `POST /api/runtime/chat/conversations`
- `PATCH /api/runtime/chat/conversations/{conversation_id}`
- `DELETE /api/runtime/chat/conversations/{conversation_id}`
- `POST /api/runtime/chat`
- `GET /api/runtime/chat/history`
- `DELETE /api/runtime/chat/history`
- `GET /api/runtime/chat/attachments/capabilities`
- `POST /api/runtime/chat/attachments`
- `GET /api/runtime/chat/attachments/{attachment_id}`
- `GET /api/runtime/chat/attachments/{attachment_id}/preview`
- `POST /api/runtime/chat/jobs`
- `GET /api/runtime/chat/jobs/active`
- `GET /api/runtime/chat/jobs/{job_id}`
- `GET /api/runtime/chat/jobs/{job_id}/events`
- `POST /api/runtime/chat/jobs/{job_id}/cancel`
- `POST /api/runtime/chat/files` (legacy WebUI browser file-cache compatibility path; new clients should use `chat/attachments`)
- `GET /api/runtime/openapi`
- `GET /api/runtime/tools`
- `POST /api/runtime/tools/invoke`

### Auth / Header Injection

The WebUI backend first verifies the WebUI login session, then automatically reads `[api].auth_key` from `config.toml` and injects `X-Undefined-API-Key`. The frontend holds only the WebUI login session and is never directly exposed to the Runtime API key.

### Command Proxy

`/api/runtime/commands` proxies the slash-command REST resource.

- The WebChat input box `/` autocomplete defaults to requesting `scope=webui`.
- Query parameters such as `q`, `include_hidden`, and `include_unavailable` are passed through verbatim.

### Conversation Handling

`/api/runtime/chat/conversations` proxies WebChat multi-conversation management.

- `GET/POST/PATCH/DELETE /api/runtime/chat/conversations...` manages conversation JSON files.
- `/api/runtime/chat`, `/api/runtime/chat/history`, `/api/runtime/chat/jobs`, and `/api/runtime/chat/jobs/active` pass `conversation_id` through.
- When `conversation_id` is omitted, the Runtime default compatibility conversation is used.
- When deleting a conversation or clearing history, an in-flight or finalizing WebChat job on the target conversation causes `409`.

### File Uploads

Undefined Chat native clients use the Runtime attachment endpoints directly; the WebUI proxy layer should prioritize passing through these endpoints:

- `GET /api/runtime/chat/attachments/capabilities`
- `POST /api/runtime/chat/attachments`
- `GET /api/runtime/chat/attachments/{attachment_id}`
- `GET /api/runtime/chat/attachments/{attachment_id}/preview`

Uploads use `multipart/form-data` with field name `file`. Runtime returns `attachment.id`, `name`, `size`, `media_type`, `kind`, `download_url`, and optional `preview_url`; when sending a message, place these IDs in structured `message.attachment_ids`. Quoted content is placed in structured `message.references`, which Runtime writes into history metadata.

When rendering UID attachment images in the WebUI browser, use the proxy path `/api/runtime/chat/attachments/{attachment_id}/preview` rather than placing the `/api/v1/chat/attachments/...` path returned by Runtime directly into `<img>`. Regular external Markdown images are still rendered directly as clickable preview images according to the safe URL allowlist.

### Event / Query Behavior

`/api/runtime/chat/jobs/{job_id}/events` proxies WebChat job event resumption.

- Defaults to returning incremental JSON queries.
- Passes through Runtime SSE and keep-alive when `Accept: text/event-stream` is set.
- When `conversation_id` is provided, it must match the conversation owning the job.
- `after` is used for incremental resumption by `seq`.
- The chat proxy timeout is calculated from the current chat model queue budget.

## 7. Troubleshooting

- Returns `401 Unauthorized`:
  - `auth_key` is incorrect or the request header is missing.
- Returns `503 Runtime API disabled`:
  - `[api].enabled = false`.
- WebUI shows `Runtime API unreachable`:
  - The main process has not been started, or the listening address/port configuration does not match.
- `openapi.json` returns `404`:
  - `[api].openapi_enabled = false`.
- `/api/v1/tools` or `/api/v1/tools/invoke` returns `403`:
  - `[api].tool_invoke_enabled = false`; it must be explicitly set to `true` in configuration.
- `/api/v1/tools/invoke` returns `404` (`Tool not available`):
  - The tool is excluded by `denylist` or falls outside `allowlist` / `expose`.
  - Use `GET /api/v1/tools` to inspect the list of tools currently available.
- Callback request fails (logged as `[ToolInvoke] 回调失败`):
  - Check whether the callback URL is reachable and its TLS certificate is valid.
  - Adjust the timeout via `tool_invoke_callback_timeout`.

## 8. Naga Integration Endpoints

Naga integration endpoints are registered only when all of the following conditions are met simultaneously:

- `[api].enabled = true`
- `[features].nagaagent_mode_enabled = true`
- `[naga].enabled = true`

These endpoints **bypass the main API Key middleware** and uniformly authenticate using `Authorization: Bearer {config.[naga].api_key}`.

### Current Endpoints

| Path | Purpose |
|------|---------|
| `POST /api/v1/naga/bind/callback` | Naga asynchronously confirms the binding result for a `bind_uuid` |
| `POST /api/v1/naga/messages/send` | Naga sends a message to the "bound QQ + bound group" after signature verification |
| `POST /api/v1/naga/unbind` | Naga actively revokes an existing binding |

### Protocol Notes

- The binding flow is driven by `bind_uuid` rather than the earlier scoped token.
- The send flow verifies signatures using the triple `bind_uuid + naga_id + delivery_signature`.
- The send flow supports a caller-supplied `uuid` as an idempotency key; duplicate requests with the same key directly reuse the first result.
- After successful delivery, failures persisting usage counts or other statistics are only logged; the actual delivery result is still returned and the `uuid` idempotent result is preserved so retries with the same key will not re-send. Statistics may remain temporarily unpersisted after that persistence failure.
- Confirmed delivery results commit idempotency state first before saving usage statistics; cancelling a request during finalization waits for this commit and delivery lease release before propagating cancellation, so retries with the same key still reuse the confirmed result. This protected section does not cover moderation or actual sending and never turns an unconfirmed delivery into a success.
- Failure cleanup of `uuid` after an abnormal request exit is the responsibility of the first request, and cancellation during cleanup also waits for in-progress state release; failure or cancellation of a duplicate request ends only its own wait without cancelling the shared result or cleaning up state owned by another request.
- `target.qq_id` / `target.group_id` must be explicitly provided and must equal the bound targets.
- `target.mode` supports `private` / `group` / `both`.
- `message.format` supports `text` / `markdown` / `html`.
- Content moderation runs once before sending; if risk is detected, `403` is returned; if the moderation model errors or times out, it fails open and returns `moderation.status=error_allowed` in the response.
- If `config.[naga].moderation_enabled = false`, moderation is skipped directly and `moderation.status=skipped_disabled` is returned.
- `markdown` / `html` messages attempt to render as images first; if rendering fails, they fall back to plain text delivery and return `render_fallback=true` in the response.
- When `mode=both`, as long as at least one of private or group delivery succeeds, the endpoint still returns `200`, with `sent_private` / `sent_group` indicating the actual delivery outcomes.
- Successful responses additionally return `partial_success` and `delivery_status`: `false` / `full_success` on full success, and `true` / `partial_success` on partial success.

### Typical Error Codes

| Status Code | Meaning |
|-------------|---------|
| `400` | Malformed request body or missing required fields |
| `401` | Missing `Authorization` or incorrect shared key |
| `403` | `bind_uuid` / `delivery_signature` / target mismatch, group not on allowlist, or blocked by moderation |
| `404` | Pending record required by `bind/callback` does not exist |
| `409` | State conflict, e.g., binding generation mismatch or request already finalized with another result |
| `502` | Delivery to all targets failed |
| `503` | Naga integration not ready |

### Further Reading

For complete request bodies, response bodies, and bidirectional invocation conventions, see:

- [docs/naga_integration_contract.md](naga_integration_contract.md)
