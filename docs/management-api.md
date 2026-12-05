<p align="center">
  <a href="management-api.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="management-api.zh-CN.md">简体中文</a></sub>
</p>

# Management API & Remote Management

This document describes the **Management API** exposed by `Undefined-webui`. It provides control-plane capabilities: login, token refresh, configuration editing, log reading, Bot start/stop, bootstrap probes, and proxied access to the main process's Runtime API.

> At a glance:
>
> - **Management API**: The management entrypoint for the WebUI / desktop client / Android App
> - **Runtime API**: Runtime capabilities and integrations exposed by the main bot process
>
> When configuration is missing, corrupted, or the main process cannot start, rely on the Management API first for recovery.

## 1. Recommended Entrypoint

Run the following first:

```bash
uv run Undefined-webui
```

Then:

1. Open the WebUI in your browser
2. Log in and change the password (on first use)
3. Edit, save, and validate the configuration
4. Start the Bot directly from the console
5. For remote management, connect the desktop client or Android App to the same Management API address

> For details on each WebUI page and its operations, see the [WebUI User Guide](webui-guide.md).

## 2. Authentication Model

The Management API supports two authentication mechanisms:

- **Cookie Session**: Continued support for the browser WebUI
- **Bearer Token**: Recommended for the desktop client / Android App

### Login

- `POST /api/v1/management/auth/login`

Request body:

```json
{
  "password": "your-webui-password"
}
```

Successful response:

```json
{
  "success": true,
  "access_token": "...",
  "refresh_token": "...",
  "expires_in": 900,
  "refresh_expires_in": 2592000,
  "access_token_expires_at": 1741420800000
}
```

For backward compatibility, browsers also receive a session cookie.

Login state is persisted to `data/cache/webui_sessions.json` and remains valid across console process restarts:

- The access token is valid for 15 minutes; clients should call refresh before it expires.
- Both the refresh token and cookie session are valid for 30 days; each refresh rotates the token and resets the timer, immediately invalidating the old refresh token.
- Active sessions automatically renew when less than half of their remaining lifetime is left; frontend tokens are stored in browser `localStorage`, so closing the browser or restarting the console does not require logging in again.
- Changing the management password (including directly editing `config.toml` and restarting) invalidates all existing sessions.

### Refresh Token

- `POST /api/v1/management/auth/refresh`

Request body:

```json
{
  "refresh_token": "..."
}
```

### Query Session

Concurrent WebUI requests share the same refresh token rotation; a late refresh response from an old session will neither overwrite a newly logged-in token nor clear the new session. Browser Cookie Session authentication remains compatible.

- `GET /api/v1/management/auth/session`

Returns whether the client is currently authenticated, whether the default password is still in use, whether the configuration file exists, and the control-plane capabilities.

### Logout

- `POST /api/v1/management/auth/logout`

Revokes the current bearer token / refresh token / cookie session.

## 3. Bootstrap & Capabilities Probes

### Bootstrap probe

- `GET /api/v1/management/probes/bootstrap`

Describes whether the current instance is ready to be repaired or started. Typical fields:

- `config_exists`
- `toml_valid`
- `config_valid`
- `validation_error`
- `using_default_password`
- `runtime_enabled`
- `runtime_reachable`
- `advice`

Useful for the WebUI and App home screen to determine directly:

- Whether configuration needs to be completed first
- Whether the password needs to be changed first
- Whether the Runtime simply has not been started yet
- Whether the user can directly click "Start Bot"

### Capabilities probe

- `GET /api/v1/management/probes/capabilities`

Tells the client which capabilities the current control plane supports, such as:

- Token authentication (`capabilities.auth` returns `access_token_ttl_seconds` and `refresh_token_ttl_seconds`)
- Bootstrap probe
- Runtime proxy
- Config read/write/validate
- Logs read/stream
- Bot start/stop/update-restart
- Desktop / Android client support

## 4. Configuration Endpoints

- `GET /api/v1/management/config`
- `POST /api/v1/management/config`
- `GET /api/v1/management/config/summary`
- `POST /api/v1/management/config/patch`
- `POST /api/v1/management/config/validate`
- `POST /api/v1/management/config/sync-template`

Notes:

- `config`: Read / overwrite the full raw configuration text
- `summary`: Read the structured configuration summary and comment mappings
- `patch`: Apply incremental updates by path
- `validate`: Perform TOML syntax validation first, followed by strict configuration validation
- `sync-template`: Sync newly added fields/comments from `config.toml.example` into the current configuration

Full saves, PATCH updates, history restores, template syncs, and password updates share the same file read-modify-write lock, persisting atomically to disk before updating the runtime configuration on the main event loop. Request cancellation waits for disk writes and runtime updates to converge; password updates simultaneously refresh management settings and revoke old session tokens. History listing and restore reads are serialized with backup pruning; attempting to restore a pruned backup returns `404`.

WebUI history restore checks both the HTTP status and `success` in the response; on failure, it displays the server error and preserves the current form and history panel without falsely reporting restore success or reloading and overwriting unsaved edits.

## 5. Logs, System & Bot Control

### Logs

- `GET /api/v1/management/logs`
- `GET /api/v1/management/logs/files`
- `GET /api/v1/management/logs/stream`

`logs` and `logs/stream` accept a `lines` query parameter, returning the last 1000 lines by default, with a valid range of `1..10000`.

### System Information

- `GET /api/v1/management/system`

### Bot Control

- `GET /api/v1/management/status`
- `POST /api/v1/management/bot/start`
- `POST /api/v1/management/bot/stop`
- `POST /api/v1/management/update-restart`

## 6. Runtime Proxy

The Management API uniformly proxies runtime capabilities to the main process's Runtime API so clients only need to connect to a single entrypoint:

- `GET /api/v1/management/runtime/meta`
- `GET /api/v1/management/runtime/openapi`
- `GET /api/v1/management/runtime/probes/internal`
- `GET /api/v1/management/runtime/probes/external`
- `GET /api/v1/management/runtime/memory`
- `GET /api/v1/management/runtime/automations/catalog`
- `POST /api/v1/management/runtime/automations/validate`
- `GET /api/v1/management/runtime/automations`
- `POST /api/v1/management/runtime/automations`
- `GET /api/v1/management/runtime/automations/{task_id}`
- `PATCH /api/v1/management/runtime/automations/{task_id}`
- `DELETE /api/v1/management/runtime/automations/{task_id}`
- `GET /api/v1/management/runtime/weixin`
- `POST /api/v1/management/runtime/weixin/login`
- `GET /api/v1/management/runtime/weixin/login/{session_id}`
- `GET /api/v1/management/runtime/weixin/login/{session_id}/qr.png`
- `POST /api/v1/management/runtime/weixin/login/{session_id}/refresh`
- `POST /api/v1/management/runtime/weixin/login/{session_id}/verify`
- `DELETE /api/v1/management/runtime/weixin/login/{session_id}`
- `PATCH /api/v1/management/runtime/weixin/accounts/{alias}`
- `DELETE /api/v1/management/runtime/weixin/accounts/{alias}`
- `GET /api/v1/management/runtime/weixin/pending`
- `DELETE /api/v1/management/runtime/weixin/pending/{record_id}`
- `GET /api/v1/management/runtime/weixin/audit`
- `GET /api/v1/management/runtime/cognitive/events`
- `GET /api/v1/management/runtime/cognitive/profiles`
- `GET /api/v1/management/runtime/cognitive/profile/{entity_type}/{entity_id}`
- `GET /api/v1/management/runtime/commands`
- `GET /api/v1/management/runtime/commands/{command_name}`
- `GET /api/v1/management/runtime/chat/conversations`
- `POST /api/v1/management/runtime/chat/conversations`
- `PATCH /api/v1/management/runtime/chat/conversations/{conversation_id}`
- `DELETE /api/v1/management/runtime/chat/conversations/{conversation_id}`
- `POST /api/v1/management/runtime/chat`
- `GET /api/v1/management/runtime/chat/history`
- `DELETE /api/v1/management/runtime/chat/history`
- `GET /api/v1/management/runtime/chat/attachments/capabilities`
- `POST /api/v1/management/runtime/chat/attachments`
- `GET /api/v1/management/runtime/chat/attachments/{attachment_id}`
- `GET /api/v1/management/runtime/chat/attachments/{attachment_id}/preview`
- `POST /api/v1/management/runtime/chat/jobs`
- `POST /api/v1/management/runtime/chat/files`
- `GET /api/v1/management/runtime/chat/jobs/active`
- `GET /api/v1/management/runtime/chat/jobs/{job_id}`
- `GET /api/v1/management/runtime/chat/jobs/{job_id}/events`
- `POST /api/v1/management/runtime/chat/jobs/{job_id}/cancel`

All Runtime proxy endpoints first verify the Management session / access token, then the WebUI backend injects `X-Undefined-API-Key`; the browser never has access to the Runtime `[api].auth_key`.

### `runtime/commands`

Proxies the Runtime slash-command REST resource for the WebChat `/` autocomplete palette and management command browsing.

- Parameters:
  - `scope`: Defaults to `webui`; also accepts `private` / `group`.
  - `q`, `include_hidden`, `include_unavailable`, `sender_id`, `user_id`, `group_id`: Passed through verbatim to Runtime.
- Validation:
  - Management login session or access token must be valid.
  - The backend injects `X-Undefined-API-Key`.
- Responses:
  - `200`: Commands, aliases, subcommands, usage, permissions, and availability in the current scope.
  - Runtime authentication or configuration errors pass through their corresponding error status codes.

```http
GET /api/v1/management/runtime/commands?scope=webui&q=help
```

### `runtime/chat/conversations`

Manages multiple WebChat conversations, supporting listing, creating, renaming, and deleting.

- Parameters / Body:
  - `GET`: No required parameters.
  - `POST`: Optional `{"title":"..."}`.
  - `PATCH`: Requires `{"title":"..."}`.
  - `DELETE`: Uses path parameter `conversation_id`.
- Validation:
  - Conversation deletion shares a serialization boundary with accepting new jobs; returns `409` if a WebChat job is currently running or finalizing history to disk, and creating a new job on a deleted conversation returns `404`.
  - Creating, renaming, clearing, migrating legacy history, and updating titles publish to the cache only after atomic disk persistence succeeds; deletion revokes the cache entry and title task only after the file is removed. Disk errors preserve the previous successful state; failed legacy history migration does not write the completion marker and can be retried after storage recovers. If a request is cancelled after writing begins, it waits for the persistent operation and cache update to converge before releasing the conversation lock.
- Responses:
  - `200` / `201`: Conversation list or conversation object.
  - `404`: Conversation does not exist.
  - `409`: A WebChat job is still blocking conversation deletion.

```json
{
  "conversation": {
    "id": "legacy-system-42",
    "title": "新对话",
    "virtual_user_id": 42
  }
}
```

### `runtime/chat`, `runtime/chat/history`, `runtime/chat/jobs`, `runtime/chat/jobs/active`

Proxies WebChat message sending, history pagination, background job creation, and active job queries; `conversation_id` is passed through verbatim in the body or query string.

- Parameters / Body:
  - `conversation_id`: Optional; uses the Runtime default compatibility conversation when omitted.
  - `POST runtime/chat`: `message` is required, `stream` is optional.
  - `GET runtime/chat/history`: `limit`, `before`, `conversation_id`.
  - `DELETE runtime/chat/history`: `conversation_id`.
  - `POST runtime/chat/jobs`: `message` is required, supporting a plain string or structured `{text, attachment_ids, references}`; `conversation_id` is optional.
  - `GET runtime/chat/jobs/active`: `conversation_id` is optional.
- Validation:
  - Runtime verifies whether `conversation_id` exists.
  - Even with `stream=false`, `POST runtime/chat` creates and waits for a Runtime WebChat job; sending again while the same conversation is running or finalizing history passes through `409`, while different conversations can run concurrently.
  - When deleting history, if the target conversation still has a job running or finalizing history, `409` is passed through.
- Responses:
  - `200` / `202`: Chat result, history page, job snapshot, or active job.
  - `404`: Conversation does not exist.
  - `409`: A job is currently running or history has not finished persisting to disk.
- Metadata semantics:
  - `webchat.duration_ms`, `webchat.events`, `webchat.timeline`, `current_timeline`, `current_tool_calls`, and `stage` / `agent_stage` are **display-only**, used to restore tool / Agent display blocks, stages, and durations after a page refresh.
  - A job snapshot's `current_timeline` contains the complete response text and nested calls up to `last_seq`; after accepting it, the client resumes streaming from `last_seq`. The incremental replay buffer retains the most recent 1,000 events, while full display snapshots and history are not truncated by this limit.
  - This WebChat display metadata is not **AI-context** and is never injected into subsequent AI conversation context.
  - Tool / Agent input and output previews are uniformly sanitized and truncated by Runtime.

```json
{
  "message": {
    "text": "你好",
    "attachment_ids": ["att_123"],
    "references": [{"source_message_id": "msg_1", "selected_text": "引用"}]
  },
  "conversation_id": "legacy-system-42"
}
```

### `runtime/chat/attachments`

Proxies the Runtime native attachment endpoints. Undefined Chat native clients use the same set of endpoints directly against Runtime; the WebUI browser client accesses them through the Management proxy so the browser never touches the Runtime API Key.

- Parameters / Body:
  - `GET runtime/chat/attachments/capabilities`: Returns upload size limits and the multipart field name.
  - `POST runtime/chat/attachments`: `multipart/form-data` field `file` is required.
  - `GET runtime/chat/attachments/{attachment_id}`: Downloads the attachment.
  - `GET runtime/chat/attachments/{attachment_id}/preview`: Previews previewable attachments.
- Validation:
  - Management login session or access token must be valid.
  - Runtime attachment size limits return `413`.
- Responses:
  - `201`: `{ "attachment": {"id": "...", "name": "...", "size": 123, "media_type": "...", "kind": "..."} }`.
  - `400`: Missing `file` field or invalid multipart body.
  - `413`: File exceeds size limit.

```http
POST /api/v1/management/runtime/chat/attachments
Content-Type: multipart/form-data
```

```json
{
  "attachment": {
    "id": "att_123",
    "name": "report.pdf",
    "size": 2048,
    "media_type": "application/pdf",
    "kind": "file"
  }
}
```

When sending a message, include only the IDs returned by Runtime in the structured message:

```json
{
  "message": {
    "text": "分析附件",
    "attachment_ids": ["att_123"],
    "references": []
  }
}
```

`runtime/chat/files` is retained as a legacy compatibility path for browser file caching in older WebUI versions; new clients and new WebChat features should use `runtime/chat/attachments`. Its `runtime/chat/file?id=...` download response supports gzip negotiation, and compressible text / HTML files preserve their MIME type, UTF-8 charset, and attachment download headers.

When rendering `<attachment uid="..."/>` / `<pic uid="..."/>` images in the embedded WebUI chat, `/api/v1/chat/attachments/{uid}/preview` returned by Runtime is normalized to the Management proxy path `/api/runtime/chat/attachments/{uid}/preview` so the browser never calls the Runtime API directly. Regular Markdown images (such as `![Image #1](https://...)`) are still rendered by the frontend safe renderer as clickable preview `<img>` elements, and the browser loads HTTP/HTTPS images directly without going through the attachment proxy. WebUI CSP `img-src` allows HTTP/HTTPS origins, while scripts and API requests remain restricted by the existing `script-src` / `connect-src` rules.

### `runtime/chat/jobs/{job_id}/events`

Resumes WebChat job events by `conversation_id + job_id + seq`, supporting both incremental JSON polling and compatible SSE.

The WebUI also verifies request identity on each poll; when switching conversations and re-attaching to the same job, stale responses will neither append duplicate message text nor overwrite the current retry state. After sending a new message, late history responses initiated before the send also cannot clear the current user message or live reply.

- Parameters:
  - `conversation_id`: Optional; if provided, must match the conversation that owns the job.
  - `after`: Returns events with a `seq` greater than this value.
  - `format=json`: Explicit JSON query.
  - `Accept: text/event-stream`: Passes through Runtime WebChat SSE.
- Validation:
  - Returns `404` when `conversation_id` does not match, preventing accidental cross-conversation resumption.
- Responses:
  - Default JSON: Persistent events, current top-level `stage` snapshot, current `agent_stage` snapshot, `current_tool_calls`, duration fields, and `job.history_finalized`. Terminal states `done` / `error` / `cancelled` may be published before history finalization completes; the WebUI keeps the send lock and continues polling until `history_finalized=true`, then refreshes authoritative history and releases the job only after refresh succeeds; if refresh fails, it keeps the send lock and retries via the existing polling loop.
  - SSE: Event frames and keep-alive comments are passed through from Runtime.

```json
{
  "job": {
    "job_id": "9c1...",
    "status": "running",
    "current_stage": "waiting_tools",
    "current_tool_calls": []
  },
  "after": 4,
  "last_seq": 5,
  "events": [
    { "seq": 5, "event": "stage", "payload": { "stage": "waiting_tools" } }
  ]
}
```

```text
id: 5
event: stage
data: {"stage":"waiting_tools"}
```

The automations proxy powers the WebUI "Automations" page. The Management API verifies the WebUI login session first, then injects the Runtime API `X-Undefined-API-Key` header server-side; the browser frontend never touches `[api].auth_key`.

The WeChat proxy powers the WebUI "WeChat Integration" page, covering status, QR code login, verification codes, account enable/disable/rebind/unbind, unknown-source quarantine, and audit logs. The QR code endpoint is proxied as a binary response while preserving no-cache semantics; other endpoints are proxied as JSON. Both iLink credentials and the Runtime API Key remain strictly server-side; see [WeChat iLink Integration](wechat-ilink.md) for details.

In addition, the Management API proxies the meme library management endpoints:

- `GET /api/v1/management/memes`
- `GET /api/v1/management/memes/stats`
- `GET /api/v1/management/memes/{uid}`
- `GET /api/v1/management/memes/{uid}/blob`
- `GET /api/v1/management/memes/{uid}/preview`
- `PATCH /api/v1/management/memes/{uid}`
- `DELETE /api/v1/management/memes/{uid}`
- `POST /api/v1/management/memes/{uid}/reanalyze`
- `POST /api/v1/management/memes/{uid}/reindex`

Notes:
- `GET /api/v1/management/memes` supports:
  - `q`: List keyword filter
  - `query_mode`: `keyword` / `semantic` / `hybrid`
  - `keyword_query`: Separate keyword query term (optional)
  - `semantic_query`: Separate semantic query term (optional)
  - `top_k`: Number of retrieval candidates; prioritized for retrieval when query mode is active
  - `enabled`: `true/false`
  - `animated`: `true/false`
  - `pinned`: `true/false`
  - `sort`: `updated_at` / `use_count` / `created_at`
  - `page` / `page_size`
- "Reanalyze" on the management page re-runs the two-stage LLM pipeline:
  1. Determine whether the image is a meme
  2. Generate plain-text description and tags
- "Reindex" on the management page rebuilds only the vector index without re-running classification.
- Entries can still be edited or deleted during reanalysis; stale results are discarded after checking the edit revision and record identity, including deletion verdicts from older tasks. This will never overwrite manual edits, resurrect deleted entries, or affect a newly ingested record with the same UID. Analysis preserves the latest usage count; record and index writes that have already started still finish cleanly upon cancellation.

## 7. When to Use

Recommended scenarios for using the Management API:

- Initial deployment when `config.toml` has not been completed yet
- Corrupted configuration preventing the main process from starting
- Remotely modifying configuration, viewing logs, or restarting the Bot
- Sharing a unified management entrypoint across desktop and Android Apps

If you only need runtime capabilities of the main process and third-party integrations, see the [Runtime API / OpenAPI Guide](openapi.md).
