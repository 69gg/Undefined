<p align="center">
  <a href="wechat-ilink.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="wechat-ilink.zh-CN.md">简体中文</a></sub>
</p>

# WeChat ClawBot / iLink Private Chat Integration

Undefined can receive and send WeChat private messages via the WeChat ClawBot iLink interface. This integration does not depend on OneBot online status and does not require installing OpenClaw or a WeChat plugin; the Undefined main process directly manages iLink account login, long polling, and outbound delivery lifecycles.

> This is an unofficial compatibility layer implemented from publicly observable payloads and network protocol behavior, not an official stable SDK provided by Tencent. Upstream protocols, anti-abuse controls, or availability may change. Before enabling it for the first time, review account and Terms-of-Service risks on your own and validate with a non-critical account first.

## Identity and Routing

Each WeChat account is bound to a "logical QQ ID". The logical identity governs permissions, private chat history, cognitive memory, and model preferences; the physical channel determines only whether replies are delivered over QQ or WeChat.

For example, once a WeChat account is bound to logical QQ `12345678`:

- `sender_id` in AI inputs remains `12345678`.
- Inbound WeChat messages carry `channel="wechat"`, `address="wechat:12345678"`, and the "WeChat private chat" location label.
- History shares the logical session with QQ private chat `12345678`, while each record retains transport metadata.
- Short-window message batching buckets for QQ and WeChat are kept separate so the two physical channels do not preempt each other's replies.
- In-flight coalescing and 1-hour deduplication for automatic arXiv extraction are isolated per physical delivery address; receiving a paper on QQ does not prevent fetching the same paper independently on WeChat.
- User profiles are serialized uniformly by `user:<logical_QQ_ID>`: QQ private chats, observations of that user in group chats, and iLink private chats share the same profile update ordering. Event rewriting can still run concurrently; profile merging executes in historian enqueue order so each subsequent model call reads the full profile committed by the previous one. Profiles for different logical users can update concurrently.

Enqueued historian tasks use the logical identity captured when enqueued; subsequent rebinding does not alter older tasks' targets. WeChat account aliases, native WeChat IDs, delivery addresses, and message batching buckets are never used as profile serialization keys. `group:<group_ID>` and `user:<QQ_ID>` are distinct entities and do not block each other even if their numeric IDs match.

Explicit deliveries uniformly use canonical addresses:

| Address | Meaning |
|---|---|
| `qq:12345678` | QQ private chat |
| `wechat:12345678` | WeChat private chat bound to this logical QQ |
| `group:87654321` | QQ group chat |

`messages.send_message`, `messages.send_private_message`, and automations all support `address`. Legacy `target_type + target_id`, `user_id`, and `group_id` parameters remain backward-compatible, but they cannot express the WeChat physical channel, so new configurations should prefer canonical addresses. In `messages.send_message`, `address` is mutually exclusive with `target_type` / `target_id`; when creating an automation with both a canonical address and legacy targets, they must refer to the same canonical session, whereas updating an automation with an explicit `address` treats that address as authoritative and recomputes the compatibility target fields.

## Configuration

Enable the integration in `config.toml` first, then restart the Bot main process:

```toml
[weixin]
enabled = true
state_dir = "data/weixin"
long_poll_timeout_seconds = 35.0
stale_token_pause_seconds = 3600.0
retry_delay_seconds = 2.0
failure_backoff_seconds = 30.0
failures_before_backoff = 3
media_max_size_mb = 100
media_upload_attempts = 3
media_upload_concurrency = 3
multi_item_messages_enabled = true
multi_item_max_items = 10
login_session_ttl_seconds = 300.0
privileged_confirmation_ttl_seconds = 300.0
pending_max_records = 100
audit_max_records = 1000
```

| Field | Purpose |
|---|---|
| `enabled` | Master switch; when `false`, no iLink network connections are established |
| `state_dir` | Directory for account credentials, cursors, isolated records, and audit logs |
| `long_poll_timeout_seconds` | Timeout for a single message long-poll request |
| `stale_token_pause_seconds` | Pause duration when upstream reports an expired token |
| `retry_delay_seconds` | Retry interval after ordinary failures |
| `failure_backoff_seconds` | Backoff duration after consecutive failures reach the threshold |
| `failures_before_backoff` | Allowed consecutive failures before entering long backoff |
| `media_max_size_mb` | Maximum size per inbound or outbound media item |
| `media_upload_attempts` | Maximum attempts for media upload on transient network or server errors, range `1..10` |
| `media_upload_concurrency` | Maximum concurrent media uploads for a single multi-item message, range `1..8` |
| `multi_item_messages_enabled` | Whether to prefer iLink multi-item messages to simulate WeChat merged forwards |
| `multi_item_max_items` | Maximum items per multi-item message, range `1..20`; excess items are chunked in order |
| `login_session_ttl_seconds` | Lifetime of a QR login session |
| `privileged_confirmation_ttl_seconds` | Lifetime of the secondary confirmation token for Admin/Superadmin identities |
| `pending_max_records` | Maximum isolated records for unknown sources |
| `audit_max_records` | Maximum account management audit records |

`state_dir/bindings.json` and `state_dir/runtime.json` contain sensitive login state and are chmodded to `0600` on POSIX systems. Do not commit, share, or place them under web static directories; treat them as credential files when backing up.

## Binding via Management UI

1. Start `Undefined-webui` and launch the Bot from WebUI.
2. Open the "WeChat Integration" tab and confirm Runtime shows as running.
3. Click "Bind Account", then enter a local alias and the logical QQ ID to inherit.
4. Scan the generated QR code with WeChat; if upstream requests a verification code, submit it in the same dialog.
5. Once bound, verify the account shows online and send a test private message.

The alias is used only for local management and logging and is never sent to WeChat. Globally, a single logical QQ can bind to at most one WeChat account, and the same ClawBot account cannot be bound twice.

If the target QQ is an Admin or Superadmin, the first submission returns only a privilege-inheritance warning and a short-lived confirmation token; you must explicitly confirm a second time before a QR login session is created. Confirmations, logins, enable/disable toggles, rebinds, and unbinds are all written to audit logs.

Account enable/disable, rebinding, QR bind completion, and unbinding share a serialized lifecycle boundary. If an unbind completes first, any queued enable or rebind request returns account-not-found without re-establishing a connection for the deleted account; rebinding under the same alias uses newly scanned credentials. Once the service shuts down, no further enable, rebind, or bind-completion operations are accepted.

## Isolation and Access Control

An iLink account accepts only the single private-chat source declared in its login result. If a message arrives with a mismatched account ID or source ID, Undefined isolates it before AI, command, pipeline, or history processing:

- Does not save message text or attachments.
- Does not invoke AI or commands.
- Does not send any automatic reply.
- Saves only the account alias, source ID, reason, first/last seen timestamps, and hit count.

The management page lets you inspect and dismiss isolated records. Bound messages still obey `[access]` private-chat lists; binding WeChat does not bypass access control. Binding an Admin logical QQ inherits its full privileges, so WebUI and Runtime API auth keys must be protected.

## Media and Limitations

Currently supported:

- **Inbound**: Text, images, files, videos, and voice transcription; raw SILK voice is preserved as an attachment.
- **Inbound Quotes**: Old text or media quoted on WeChat is stored and provided to the AI as an isolated read-only `reply_context` without mixing into the user's current body text or triggering commands/auto-pipelines on its own. If iLink returns only the quoted `message_id` while omitting its summary, Undefined first performs an exact history lookup along the same `wechat:<logical_QQ_ID>` route. When an outbound Bot message has only a local `client_id` while the WeChat quote returns a server-side numeric `msg_id`, it recovers the match using the quoted item's creation time and same-route send timestamps; if legacy history contains multiple Bot segments in the same second, they are explicitly provided as candidate context from that send timestamp rather than pretending to be an exact single segment. No cross-session lookup is performed if the target is outside the current route, cannot be reliably time-matched, or falls beyond history retention.
- **Outbound**: Markdown-rendered text, images, files, videos, native voice, `reply_to` quotes within the same physical WeChat session, and typing status; text exceeding 4,000 characters is automatically split into chunks, and mixed text-and-media messages undergo full local preflight validation before delivering segments in their original order.
- **Explicitly Unsupported**: Cross-WeChat-account or cross-QQ/WeChat-channel quoting, and group chats.

When sending a quote, `reply_to` must be a `message_id` visible in the current `wechat:<logical_QQ_ID>` history. Undefined verifies the physical route first, then sends the sanitized old message summary as a native iLink quote; if upstream explicitly rejects native quoting, it automatically falls back to a Markdown quote. Delivery-uncertain errors such as read/write interruptions never trigger fallback resends; invalid tokens or paused sessions cannot be fixed by stripping the quote either, so the original error is preserved.

Special characters such as `<`, `>`, `&`, and attachment tags like `<attachment uid="..."/>` in WeChat text should be sent verbatim without HTML/XML entities. WeChat has no equivalent contract to QQ merged-forward cards. By default, Undefined expands forward nodes for the current WeChat private chat into ordered text and media items and delivers them preferentially via one or more iLink `sendmessage.item_list` requests; this is an experimental multi-item message and does not produce an expandable QQ-style forward card. Item count per request is capped by `multi_item_max_items`, and total media size remains constrained by `media_max_size_mb`. If upstream explicitly rejects the multi-item structure, delivery automatically falls back to item-by-item sending starting from the current batch; delivery-uncertain failures such as read/write interruptions or server errors never trigger fallback resends, and invalid tokens or paused sessions do not trigger structural downgrade to split messages. Setting `multi_item_messages_enabled=false` uses item-by-item mode directly. Messages containing local CQ images, files, videos, or audio go through the unified attachment delivery layer so local media paths are never sent to users as plain text.

Nested nodes inside a forward node are expanded recursively, preserving each layer's sender header, body text, and the relative order of text and media; Bilibili long-post segments and nested cards follow the same rule. Both item-by-item mode and multi-item mode validate all local media across every nesting level and complete all voice encoding before sending the first item. If any layer has missing media, oversized media, an unsupported remote source, or failed voice preparation, the entire forward fails before any delivery occurs.

After each text, file, voice, or multi-item batch receives a send confirmation, the current turn is immediately marked as having produced output; this flag does not depend on whether history recording is enabled. If a subsequent batch fails, the fact that earlier batches were already confirmed sent is preserved so `end` does not misjudge the entire turn as having produced no output.

Once a success ACK is received, failures in history persistence or post-send attachment registration are logged at `ERROR` level with full exception tracebacks, clearly stating "message delivered, but post-send history or attachment recording failed (not resending)", while preserving the actual send result so business layers do not mistake it for a delivery failure and resend. Such logs indicate local persistence issues to investigate rather than triggers to resend; task cancellation still propagates normally.

During long-text chunking, forward batching, or sequential fallback, if the current batch is explicitly rejected, fallback can still proceed for that batch; however, once any chunk of the message has succeeded, subsequent failures preserve partial-delivery state and prohibit business layers from resending the whole message. When no chunk has succeeded yet, normal fallback after explicit rejection remains intact.

Once a message request enters the SDK's `sendmessage` dispatch stage, read/write interruptions, remote protocol exceptions, or unconfirmable server errors are translated into the repository's shared "delivery result unconfirmed" error, preventing JM, Bilibili, and messaging tools from falling back or resending while preserving the original exception for diagnostics. Configuration errors, expired tokens, paused sessions, and HTTPX failures definitively occurring during connection or pool acquisition preserve the original exception and are not misreported as possibly delivered; authentication and pause errors are likewise not rejections solvable by changing message structure. Pre-connection failures with zero succeeded chunks allow business-layer fallback rules as before; once any chunk has succeeded, whole-message resend remains prohibited. Media preflight, `getuploadurl`, and CDN uploads have not yet dispatched the message, so failures there are never misclassified as delivered.

HTTP 408, 425, and 429 explicitly reject the current request, preserve the SDK's `HttpError`, and are not marked as delivery-uncertain; these errors do not trigger structural downgrades such as stripping quotes or splitting messages. When no chunk has succeeded yet, callers may re-deliver according to their own retry policies; the transport adapter itself does not auto-retry. Once any chunk has succeeded, receiving those status codes subsequently continues to forbid whole-message resending. HTTP 503 is still treated as delivery-uncertain.

Media uploads handle transient retries in the SDK during `getuploadurl` and CDN upload stages; `media_upload_attempts` controls total attempts. Multi-item messages first upload media with bounded concurrency (`media_upload_concurrency`) and then assemble outbound requests strictly in original item order, so concurrency only shortens preparation time without altering the order seen by the user.

At the Bot layer, `messages.send_voice(uid, address?)` explicitly opts into "send as voice". Regular `<attachment uid="file_xxx"/>` always preserves original file semantics even if the extension is `.wav`; `CQ:record`, `CQ:audio`, and media callbacks explicitly flagged internally as voice send native voice instead. On the QQ side this continues converting to `CQ:record`; on the WeChat side FFmpeg first normalizes audio to 24 kHz, 16-bit, mono PCM, and `silk-python` encodes it into Tencent SILK. `ffmpeg` must be discoverable on `PATH` on the deployment host; if missing, if audio is invalid, or if size exceeds `[weixin].media_max_size_mb`, the call fails before sending any segment and never silently downgrades to a file.

Current WeChat messages, WeChat history messages, history query tool results, and quoted text received by the AI still use an outer XML wrapper, but body text is placed inside standard CDATA literals; thus characters such as `<`, `>`, and `&` appear directly as the user typed them, and any `]]>` in user input is split across consecutive CDATA sections and losslessly reconstructed. CDATA content is read-only user text without entity encoding or decoding: if the user literally typed `&lt;tag&gt;`, the AI sees those literal characters rather than `<tag>`. The runtime also injects delivery constraints before each WeChat input batch and instructs the AI to verify `message` before calling send tools; tool arguments are JSON strings and must use raw characters—never sending model-invented `&lt;`, `&gt;`, `&amp;`, or malformed `&it;` to users. Keep entity text only when the user explicitly asks to discuss or display entity spelling itself.

Beyond the long-poll network retries already handled by the SDK, account connections recreate the client on startup failures, inbound callback exceptions, or unexpected poll exits according to `[weixin]`'s `retry_delay_seconds`, `failures_before_backoff`, and `failure_backoff_seconds`. After a QR code expires, the original session remains available for direct refresh or cancellation; starting a new login for the same alias or logical QQ cleans up expired sessions first to avoid leftover conflicts.

## Runtime API

All endpoints authenticate using the Runtime API's `X-Undefined-API-Key`. WebUI calls them via the Management backend proxy without exposing the API Key to the browser.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/weixin` | Service and account status |
| `POST` | `/api/v1/weixin/login` | Create QR login session |
| `GET` | `/api/v1/weixin/login/{session_id}` | Poll scan status |
| `GET` | `/api/v1/weixin/login/{session_id}/qr.png` | Fetch uncached QR code PNG |
| `POST` | `/api/v1/weixin/login/{session_id}/refresh` | Refresh QR code |
| `POST` | `/api/v1/weixin/login/{session_id}/verify` | Submit verification code |
| `DELETE` | `/api/v1/weixin/login/{session_id}` | Cancel login session |
| `PATCH` | `/api/v1/weixin/accounts/{alias}` | Enable/disable account or rebind logical QQ |
| `DELETE` | `/api/v1/weixin/accounts/{alias}` | Unbind and delete local credentials |
| `GET` | `/api/v1/weixin/pending` | View isolated sources |
| `DELETE` | `/api/v1/weixin/pending/{record_id}` | Dismiss isolated record |
| `GET` | `/api/v1/weixin/audit` | View account management audit logs |

QR code responses use `Cache-Control: no-store`. API status and public account structures never return bot tokens, account IDs, peer IDs, or raw QR login payloads.

## Reusable Python SDK

The underlying protocol client has been separated into the MIT-licensed project [weixin-ilink-client](https://github.com/69gg/weixin-ilink-client), published under the same package name `weixin-ilink-client`. Undefined handles only identity binding, access control, history, attachments, scheduling, and management APIs; QR login, protocol transport, long polling, media transfer, and state storage interfaces are provided by the SDK.

The SDK author is Null `<pylindex@qq.com>` and supports Python 3.11 and above. Quoted messages are supported starting in `0.1.1`, and Tencent SILK outbound voice starting in `0.1.2`; Undefined pins a compatible `0.1.x` version range so unverified breaking protocol upgrades do not enter the runtime environment automatically.

## Live Verification Checklist

Repository tests do not initiate real QR logins or connect to WeChat. On initial live verification, check each item below:

1. QR refresh, cancellation, expiration, and verification-code states all converge properly.
2. Text inbound messages reply only to `wechat:<logical_QQ_ID>` and never misroute to QQ.
3. History and cognitive memory for the same logical QQ are shared and visible, while concurrent reply routing between WeChat and QQ does not cross wires.
4. Unknown sources only increment isolation counts, with no message body persisted in history.
5. Test size limits, missing FFmpeg, and error notices separately for images, files, videos, voice transcription, and native WAV voice; confirm regular WAV attachments can still be downloaded as files.
6. Quote one text message and one media message, verify the AI sees the read-only quote, then ask the AI to reply natively quoting the current outer `message_id`.
7. Confirm client task and credential states behave as expected after disabling, restarting, rebinding, and unbinding.
8. Admin identities must trigger secondary confirmation, and audit records must include the corresponding operations.

If the upstream protocol returns unknown states or fields, disable that account first and preserve redacted logs; do not repeatedly scan QR codes or retry aggressively, as doing so may amplify account risk-control penalties.
