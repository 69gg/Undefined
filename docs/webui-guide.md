<p align="center">
  <a href="webui-guide.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="" /></a>
</p>

# WebUI Guide

WebUI is the primary management entry point for Undefined, providing one-stop configuration editing, log viewing, cognitive memory management, meme library administration, AI chat, and system monitoring. Even if `config.toml` has not been created yet, you can complete the configuration and start the Bot through WebUI.

---

## Quick Start

### Launch

```bash
uv run Undefined-webui
```

By default, it listens on `http://127.0.0.1:8787`. Related settings are located in the `[webui]` section of `config.toml`:

```toml
[webui]
url = "127.0.0.1"      # Listen address
port = 8787             # Port
password = "changeme"   # Password (must be changed on first login)
autostart_bot = false   # Whether to automatically start the Bot when launching WebUI (default false)
check_updates = true    # Check official Releases in the background when opening WebUI (default true)
```

> For remote access, change `url` to `0.0.0.0` or your actual IP address.

### First Login

1. Open `http://127.0.0.1:8787` in your browser
2. Enter the initial password `changeme`
3. The system requires changing the default password before entering the management console

The updated password is written to `config.toml`. Desktop / Android clients connect using the same password.

After successful login, the session state is saved in both the browser and `data/cache/webui_sessions.json`: restarting the console process or closing and reopening the browser does not require logging in again. Sessions remain valid for 30 days and renew automatically with continued use; access tokens are refreshed automatically by the frontend every 15 minutes. Changing the password revokes all active login sessions, while logging out revokes only the current token.

---

## Feature Overview

The main WebUI tabs are as follows.

### Overview

Dashboard page displaying system runtime status:

| Metric | Description |
|------|------|
| Bot Status | Running / Stopped |
| System Uptime | Duration since startup |
| CPU Usage | Real-time percentage |
| Memory Usage | Used / Total / Percentage |
| Runtime Environment | CPU model, OS, Python version |
| Resource Trend Chart | CPU / memory usage curves over time |

The page refreshes automatically and can also be triggered manually.

When stopping the Bot, WebUI waits by default for running tasks to finish gracefully; `[webui].stop_timeout_seconds` defaults to `0`, and only when set to a positive integer will it force-terminate after that many seconds. The Stop button, WebUI shutdown, and pre-update stop share this rule, and canceled requests also wait for subprocess cleanup to complete. Hot-reloaded values take effect on the next stop operation.

### Config Management (Config)

Provides two editing modes:

- **Form Mode**: Displays configuration groups in a fixed vertical order, with fields inside each group wrapping automatically based on available width; when scrolling through long groups, group headers and collapse toggles remain visible, and expanding or collapsing does not shift other groups' positions. Array-of-tables editors support adding, editing, and removing structured entries (including `[[models.<kind>.pool.models]]`, per-group overrides `[[models.<kind>.group_models]]` across all 11 LLM models, per-private-chat overrides `[[models.<kind>.private_models]]` across the 9 private-chat-capable LLM models, and `[[models.reply_judge.reviewers]]`) with full parameter templates, dropdown selectors, and pre-save strict validation. Auto-save submits sequentially, coalescing consecutive edits during an in-flight save into the latest form snapshot; "Saved" is shown only after the latest edit succeeds.
- **TOML Raw Editor**: Directly edits the `config.toml` text with syntax highlighting, suitable for bulk changes.

Additional capabilities:

- **Validation**: Automatically performs TOML syntax checks and strict config validation before saving, highlighting invalid fields in red.
- **Search & Collapse**: Searching temporarily expands matching groups while preserving their original collapse state, automatically restoring them when the search is cleared; you can also use "Expand All / Collapse All" to organize the page quickly.
- **Config History**: Automatically creates a timestamped backup with a unique suffix on every save (up to 50 versions), retaining separate backups even for saves within the same second; history is listed by backup creation time so you can roll back to any historical version at any time, and legacy backups remain usable.
- **Template Sync**: Merges newly added config keys from `config.toml.example` into the current configuration with one click without overwriting existing values.

History restore, template sync, and reload clear any pending unsaved snapshots and input debounce timers first, then wait for any in-flight save request to finish before executing; the form pauses editing during the operation and displays the server's configuration afterward so stale auto-saves cannot overwrite restored results.

History restore displays "Configuration restored" and refreshes the form only when both a successful HTTP status and `success=true` are received. HTTP errors, business rejections, or network failures display an error while preserving the current form and history panel and re-enabling editing so you can retry directly.

> Configuration supports hot reload—most settings take effect immediately without restarting the Bot. Items that require a restart (such as `onebot_ws_url` and `webui_port`) will prompt upon saving.

### Log Viewer (Logs)

- Supports switching between **Bot Logs** and **WebUI Logs**.
- Switching categories closes the old live stream; late-arriving log snapshots or file lists will not overwrite the currently selected category or file.
- **Live Streaming** (SSE): Automatically scrolls to the newest log lines in real time.
- Streaming can be paused / resumed; WebUI displays the latest 5,000 lines by default, and the API supports the `lines` parameter from 1 to 10,000 (defaulting to 1,000 when omitted).
- Search, log level, and time range filters operate on complete log records; when a keyword matches any continuation line of a multi-line JSON payload, argument dump, or exception stack trace, the entire record is preserved and displayed.
- The left file list shows all log files (including archives) for inspecting historical logs.
- Supports downloading log files.

### Probes and Diagnostics (Probes)

Three probe categories help diagnose issues:

- **Internal Probe**: Version, Python version, platform, uptime, OneBot connection status, and WebSocket URL; also reports runtime metrics including request queues, the message batcher (including speculative pre-send status, current buffer bucket phase, and inflight flags), long-term memory / cognitive services, and skill statistics (callable tools, toolsets, Agents, auto pipelines, slash commands, Anthropic Skills).
- **External Probe**: Available endpoints and capabilities of the Runtime API.
- **Bootstrap Probe**: Checks whether `config.toml` exists, whether its TOML syntax is valid, and whether configuration values pass validation, providing remediation suggestions.

### Cognitive Memory (Memory)

Divided into three sub-panels corresponding to different layers of the [Cognitive Memory System](cognitive-memory.md):

**Cognitive Event Search**

Enter keywords for semantic search to inspect user / group fact records extracted and stored by the AI. Supports adjusting result counts and sorting order.

**Cognitive Profile Viewer**

- Search profiles by keyword.
- Look up the full profile content for an exact QQ ID or group ID.

**Long-Term Memory Management**

The AI's pinned memos (self-constraints, to-do items, etc.), supporting full CRUD:

- Create new memory entries
- Edit existing content
- Delete entries
- Keyword search

Memory modifications become visible only after persistent saving succeeds; disk write failures display an error and keep the original record so you can retry after resolving the issue. Concurrent edits are submitted sequentially so older snapshots never overwrite later successful saves.

### Meme Library (Memes)

Web interface for managing the [Global Meme Library](memes.md):

- **Browse & Search**: Paginated list supporting keyword search, semantic search, and hybrid mode. Debounced auto-search while typing, or press `Enter` to trigger immediately.
- **Filter & Sort**: Filter by enabled / disabled, static / animated, pinned, etc., and sort by creation or update time.
- **Details & Actions**: View metadata (UID, description, tags) and image preview; edit descriptions / tags, enable / disable, pin / unpin, or delete.
- Detail responses only update the currently selected item; saves or background refreshes under the same filter preserve in-progress edits in the draft even if the item is temporarily moved out of the list due to disabling or pagination. Details are cleared only when the filter is explicitly changed or the selected item is deleted.
- **Re-analyze / Re-index**: Re-trigger AI description generation or search index updates for an individual meme. You can continue editing or deleting during analysis; stale results will not overwrite manual edits, restore deleted items, or delete newer revisions, and usage counts are preserved.
- **Statistics Overview**: Total count, enabled / disabled counts, static / animated counts, etc.

### Automations

View, create, and edit automation workflows here; see [Automations](automations.md) for complete documentation on trigger conditions and node types:

- **Task List**: Search by ID, name, trigger type, scene, and last run status; cards show enable/disable toggle, last result, and next execution time. The list and canvas occupy separate full-height sections on the same page—scroll to switch, and clicking a card scrolls to the canvas rather than replacing the list.
- **Preset Drafting**: When creating a new automation, start from a blank graph or built-in presets (Daily Main AI, @ + Keyword, Group Join Welcome, Trending DAG).
- **Full-Screen Canvas**: Left node palette, center graph where you click an output port then a target node to connect edges, and right structured inspector. Tools / toolsets / Agents for blank LLM nodes are chosen via searchable pickers. Tool parameter values are edited as JSON while preserving numbers, booleans, arrays, objects, and strings. Tool and LLM nodes can check "Store as variable" with a variable name, referenced downstream via `{{name}}`. All three LLM node types can also configure variable extraction (name + description), injecting an `extract_<name>` tool at runtime. Branch nodes provide case anchors; editing a case's ID / text in the inspector preserves `mentions`, `text_match`, `sender_ids`, and `clock` conditions in advanced JSON. Loops are represented as group containers; raw JSON is available only for advanced troubleshooting.
- **Start Inspector**: Multi-select scenes (Group / QQ Private / WeChat), group IDs and QQ IDs, @ conditions, remaining text, `pass_text`, clock / weekday, cooldown, and schedule fields. Newly created automations default to "Intercept Main AI" disabled; when interception is off, workflows execute in the background while the main AI continues immediately. Tool nodes only store outputs as variables and do not expose "Send to session".
- **Deep Linking**: `/?tab=schedules&task=<id>` opens a specific automation directly.
- **Editing & Saving**: You can keep editing or switch tasks while a save is in flight. Responses only update the editor instance that initiated the save; subsequent edits stay as unsaved drafts with the editor showing "Draft", never overwritten by stale snapshots or jumping back to the list. "Automation saved" appears only after the current revision is saved successfully. A newly created draft receives a server-assigned task ID upon its first save, and subsequent saves update that task. Late validation responses likewise will not replace the current task or the current revision's validation hints.

WebUI verifies login state first and then accesses the Runtime API's `/api/v1/automations` through the backend proxy. The browser frontend never directly reads or exposes `[api].auth_key`.

### WeChat Integration (WeChat)

Manage WeChat ClawBot/iLink private chat channels:

Accessible directly from the "WeChat Integration" quick-entry on the landing page, or from the sidebar inside the console.

- **QR Code Binding**: Enter a local account alias and logical QQ ID; the page shows a loading state while generating the QR code and supports refreshing the QR code, polling scan status, and submitting verification codes.
- **Login Modal Isolation**: Closing or reopening the modal stops polling for the old session, releases the old QR code, and cancels the old login session. Late responses for login creation, QR code, refresh, verification code, and scan status apply only to the original modal; if an in-flight login creation request completes after the modal was closed, its old session is also canceled without overwriting a new alias or closing a new modal.
- **Account Lifecycle**: View online / offline / abnormal status, enable/disable, rebind, or unbind accounts.
- **Privilege Confirmation**: Binding an Admin or Superadmin logical QQ requires a second explicit confirmation in the UI.
- **Isolated Sources**: Displays only metadata and counts for unmatched sources; message bodies never enter WebUI, history, or AI.
- **Audit Logs**: View login, binding, enable/disable, rebind, unbind, and high-privilege confirmation actions.

This page requires the Bot main process to be running with `[weixin].enabled = true`. QR code and account management requests are proxied through the authenticated Management backend to the Runtime API; the browser never reads the Runtime API Key or iLink credentials. See [WeChat iLink Integration](wechat-ilink.md) for complete security boundaries and live verification steps.

### AI Chat (Chat)

Built-in chat interface in WebUI to interact directly with the Bot's AI:

- WebUI WebChat and [Undefined Chat](undefined-chat.md) share the Runtime's session, history, job, event, and attachment contracts. The difference is that WebUI proxies Runtime through the Management backend and relies primarily on JSON polling for resumption, whereas Undefined Chat is a standalone Tauri client that prefers SSE and falls back to JSON on disconnects or Android lifecycle resumption.
- The right-hand conversation drawer supports multi-conversation management: create, switch, rename, and delete conversations. Collapsed by default on desktop and automatically expands when hovering over the right trigger zone; on mobile, only a "Conversations" button is shown by default, expanding the list on tap and auto-collapsing after switching. Creating a new conversation shows a notice and briefly highlights the new entry. Multi-conversation applies only to WebChat and does not affect QQ private/group chat history. Each conversation is stored on the backend as `data/webchat/conversations/<conversation_id>.json`, and deleting a conversation deletes its JSON file; deletion and clearing are rejected if a WebChat job is still running or finalizing to disk.
- From the AI's perspective, WebChat is always the same virtual private-chat user `system#42` with `superadmin` privileges. Switching WebUI conversations only switches the current WebChat history supplied to the AI by the backend—it does not change `user_id`, `sender_id`, or identity prompts, so the AI will not treat multiple WebUI conversations as different real users.
- The target conversation is locked when Send is clicked; if an attachment upload or job creation response arrives late, it still targets the original conversation without clearing drafts, attachments, or quotes in other conversations or hijacking subsequently created jobs. Drafts, new attachments, and new quotes typed in the same conversation while uploading are preserved.
- Typing `/` at the start of the input box fetches currently available slash commands from the backend `/api/v1/commands?scope=webui` and opens an autocomplete panel above the input box. The panel filters in real time by command name, alias, description, and usage, supporting click selection as well as arrow keys + `Enter` / `Tab` insertion; after typing a composite command such as `/faq`, `/changelog`, or alias `/cl` followed by a trailing space, it switches to subcommand completion and displays detailed usage. Before command data returns, the panel shows "Loading available commands" instead of prematurely showing "No matching commands"; typing an alias like `/h` (with a trailing space) that matches a command without declared subcommands displays a command help block with description, usage, examples, and aliases—e.g., `/h [command] [-t]`—to assist with entering arguments; the no-match message appears only when no command or subcommand matches. The command list is filtered by WebChat's virtual private-chat identity, so commands unusable in the current WebUI session are not suggested.
- Legacy WebChat history is automatically migrated into the default conversation on first open. Once migration completes, a marker file is written so it is not migrated again; even if that default conversation is deleted, it will not be restored from the legacy history file. Legacy API calls that omit a conversation ID create an empty default conversation on demand for backward compatibility.
- Conversation titles initially use the first several characters of the first user message as a temporary title; once the conversation has both its first question and first answer, the backend uses the chat model to generate a formal title from the first Q&A pair. Manually renamed titles are never overwritten by auto-generation; temporary or failed titles continue to retry when later conditions permit.
- Supports text, image, and file messages. Images or files can be chosen via `+` or pasted directly into the input box; pasting only adds items to the pending attachments bar without sending immediately, and only clicking Send or pressing `Enter` submits them together with the current text in a single WebChat message. When there are no pending attachments, the input box fills the available width; when attachments are added, a preview rail on the right expands smoothly showing image thumbnails, and when many attachments are present the input box maintains a minimum usable width while compacting preview cards to prevent layout jump. On mobile, quote and attachment preview rails are placed above the input box so text entry and the Send button are never squeezed.
- AI replies support Markdown rendering: common HTML snippets inside Markdown are sanitized via the WebUI allowlist and rendered automatically, while complete HTML documents or standalone block-level HTML snippets are sanitized and rendered directly to avoid being misparsed as indented code blocks by Markdown rules. Scripts, event attributes, dangerous protocols, dangerous styles, and document metadata such as `head` / `style` are stripped. Images in chat can be clicked to zoom in and dismissed via backdrop click, close button, or `Esc`; standard Markdown remote images load HTTP/HTTPS sources directly in the browser, while attachment images still preview through the Management proxy. Code blocks use the locally bundled `highlight.js` for multi-language syntax highlighting without external CDN dependencies; explicit language tags take priority, unknown languages are auto-detected, and if the library is unavailable it falls back to safely escaped text. Longer code blocks collapse to a fixed height by default with internal scrolling and can be expanded/collapsed via a persistent toolbar where Copy and Run buttons remain visible. Runnable HTML code blocks additionally display a "Run" button for local preview of complete HTML/CSS/JS inside a frontend sandboxed iframe without calling the backend; the preview environment permits inline scripts for full HTML interactivity while disallowing `unsafe-eval`, relying on WebUI CSP and iframe `sandbox` for security boundaries. The preview floating window can be dragged and resized and automatically stays within the visible area on viewport resize. The HTML preview panel can be closed or switched into selection mode: the first click on an element inside the iframe previews and locks the quote range, and a second click confirms adding the corresponding HTML snippet to the pending quote bar.
- In WebUI scenarios, code should preferentially be output directly in the chat reply rather than converted into file attachments by default; use files only when the user explicitly requests file delivery, the code is too long for chat display, or an attachment workflow is genuinely needed. All code blocks should explicitly specify a language tag such as ```` ```python ````, ```` ```javascript ````, ```` ```html ````, or ```` ```bash ````, using ```` ```text ```` when the language is uncertain.
- AI messages support quoting: you can quote an entire AI message, selected text, or an element picked from the HTML preview. Quotes appear in the pending quote bar to the right of the input box and can be removed before sending; when sent, no new endpoint or attachment is used—instead, they are prepended to the user message as Markdown `>` quote blocks (e.g., `> 引用 AI:`) and submitted together with text, images, and files in the same WebChat job message. Sent quote blocks collapse like code blocks, with a fixed scrollable height when expanded. Pending quotes are preserved if sending fails and cleared once sending succeeds.
- Loads the latest 50 messages by default and scrolls to the bottom; scrolling up to the top lazily loads older history using the backend-returned `next_before` cursor while preserving the viewport scroll offset, avoiding UI lag from restoring many tool blocks at once. The "Auto-scroll to bottom" toggle is enabled by default and saved locally in the browser; when turned off, AI replies, tool/Agent status updates, and AI phase refreshes will not interrupt your current scroll position, while initial load and actively sending a new message still scroll to the bottom. When the OS has reduced motion enabled, chat scrolling switches to instant jumps.
- When switching conversations or leaving and re-entering the same conversation, late history responses from the previous view are ignored—never mixing into current history, overwriting pagination cursors, or clearing active loading indicators; network failures from stale requests also do not display errors or interrupt loading for the current conversation. Subsequent pagination continues using the cursor returned for the current conversation.
- Chats execute via WebChat jobs. When refreshing the page, closing the tab, experiencing brief network interruptions, or opening WebUI from another client, the backend job keeps running; the frontend queries the conversation list and currently running job from the backend and resumes automatically by polling incremental events, current phase snapshots, and running tool/Agent snapshots every 0.5 seconds using `conversation_id + job_id + seq`. Critical job state is never stored solely in browser local storage—history, conversations, running jobs, and event cursors all treat the Runtime API as authoritative. If the initial query for a running job after refresh fails, WebUI retries with backoff and tries again when network connectivity recovers; when a terminal state (`done` / `error` / `cancelled`) arrives first, the job and send lock remain active while continuing to poll for `history_finalized=true`; once backend finalization is confirmed, authoritative history is refreshed and the send lock is released only after that refresh succeeds; during slow history responses or refresh failures, the lock stays held and recovers through continued polling retries. SSE is retained only for compatibility; WebUI does not depend on persistent connections.
- When starting a new job after switching conversations, late poll responses from an old job will not overwrite the new reply, alter the new job's send lock or Cancel button, or interrupt resumption of the new job; error notices from old requests also do not affect the current task.
- Recovery queries for running jobs are likewise bound to the originating conversation and job identity; after switching conversations, returning to the original conversation, or starting a new job, late responses and failed retries from stale recovery queries do not modify the current conversation body, job state, or send lock.
- Running WebChat jobs can be canceled from the actively streaming AI bubble. Canceling calls the Runtime job cancel endpoint and waits for history finalization before releasing the current conversation's send lock; if cancellation occurs before the AI produces any reply content, the frontend removes the empty AI bubble and displays a "Retry" action on the last user message. Clicking Retry restarts the WebChat job with the same plain text and `reuse_previous_user_message=true`; the frontend does not append a duplicate user bubble, and the backend verifies and reuses the last visible user history entry to avoid writing the same input twice.
- Active AI bubbles display the current phase and backend-computed total elapsed time right after the `AI` badge—such as building context, querying long-term memory, querying cognitive memory, waiting for model, waiting for tools, or sending message; once finished, that spot shows total turn duration. Tool/Agent summary rows display call duration beside their names: while running, they start from the backend snapshot duration and increment locally between polls before recalibrating on the next query; once finished, they lock to the backend completion event's total duration. Poll refreshes update existing status and timer nodes in place without rebuilding tool/Agent blocks when structure hasn't changed, preventing flicker during execution. Status bars distinguish running, succeeded, and failed states; total turn duration is persisted into WebChat history metadata.
- WebChat job events update the same AI bubble; AI message bodies and main-conversation tool/Agent calls appear in chronological event order—for example, tool calls, reply text, and the `end` tool appear sequentially inside the same bubble.
- Expanding a tool/Agent call block displays backend-sanitized and truncated input/output previews in separate sections; inner Agent tools, sub-Agents, and sent text messages are nested according to the backend-provided timeline, preserving each item's status, output, and duration. Inner Agent phases are shown as the current status on that Agent's summary row rather than taking up separate rows. Concurrent tool completion events are emitted at actual completion time, and structured previews render as color-coded key-value fields. Output blocks continue to support Markdown, safe HTML, images, and file cards, while retaining a mobile-friendly single-line tool summary.
- Text sent to the current virtual private chat by `send_message` / `send_private_message` inside WebChat is displayed as AI message content, while the tool block shows only a compact delivery status to avoid duplicating parameters and `"已发送"` results; successful `end` calls likewise show only a compact status.
- WebChat tool/Agent display blocks, nested call trees, authoritative display timelines, and body text events are persisted to virtual private chat history alongside the Bot reply so page refreshes restore the exact timeline of the same chat block; if a job fails or is canceled, the backend fills in error/canceled states for any unclosed tools when persisting. This display metadata is never injected into AI context on future turns.
- The clear-history endpoint remains for compatibility and deletes only the virtual private chat `system#42` history of the current WebChat conversation, without affecting other WebChat conversations, long-term memory, cognitive memory, or profiles. The main WebUI interface does not expose a Clear button—starting a new conversation is recommended for a fresh context; clearing is rejected if a WebChat job is still running or finalizing to disk.
- Sent messages go through the same processing pipeline as QQ messages (security checks, tool calls, etc.).

### About

Displays the current version number, release changelog, and MIT license text. The changelog defaults to the currently running version and lets you switch to other `CHANGELOG.md` version entries via a dropdown.

---

## Bot Control

The WebUI home screen (Landing Page) provides Bot start/stop controls:

- **Start Bot**: Click Start to run the Bot process in the background.
- **Stop Bot**: Safely stops the currently running Bot process.
- **Status Indicator**: Displays Bot running status in real time.

The Overview tab provides a manual Release update check; by default, a silent background check also runs once after authentication succeeds.

### Release Update Check

- Updates are sourced from the latest official GitHub Release of `69gg/Undefined`. Checks run via asynchronous HTTP without blocking the page or WebUI event loop.
- Each time you open and log into WebUI, the local check endpoint is queried; the backend caches GitHub results for 15 minutes and shares a single in-flight task across concurrent checks (whether succeeding or failing) to avoid duplicate retries and unauthenticated API rate limits.
- When a new version is detected, a dialog shows the current version, target version, Release link, and "Later" / "Pull & Restart" actions. The dialog lives at the global page layer and is visible in both Landing and App views; dismissing it applies only to the current page load and will check again on next open.
- `[webui].check_updates = false` disables only the automatic check on page open; the manual "Check for Updates" button on Overview remains available. This setting supports hot reload.
- Automatic updates require a source deployment on the official `origin`, local `main` branch, and a clean working tree. When those conditions are not met, the new version and Release link are still shown, but automatic pulling is disabled.
- Upon confirming an update, WebUI fetches official `main` and the target Release tag, verifies that the tag belongs to official `main`, and fast-forwards strictly to that tag; it then syncs submodules and runs `uv sync` if dependency manifests changed. The update request has a total wait limit of 30 minutes and attempts to restore the original Bot on failure or timeout; upon success, it writes a recovery marker at the repository root, restarts WebUI, and restores the previous Bot running state. External Release links are displayed only when the HTTPS URL is valid.
- Running `uv run Undefined` directly no longer automatically checks, pulls, or restarts; update interactions are initiated exclusively by WebUI.

### Auto-Start Bot

To automatically launch the Bot process when WebUI starts, configure `config.toml`:

```toml
[webui]
autostart_bot = true
```

When enabled, `uv run Undefined-webui` automatically starts the Bot without needing to click the "Start Bot" button manually. Defaults to `false`.

**Notes**:
- This setting takes effect only when WebUI starts; modifying it at runtime requires restarting WebUI.
- It does not conflict with the post-update automatic recovery mechanism (`pending_bot_autostart` marker), where automatic recovery takes higher priority.

---

## Keyboard Shortcuts

| Shortcut | Action |
|--------|------|
| `Cmd/Ctrl + K` | Opens the command palette to quickly jump to any tab or execute actions |

---

## Remote Access

WebUI and Desktop / Android clients share the same Management API:

1. Set `[webui].url` to `0.0.0.0` (or your LAN/public IP).
2. Ensure your firewall allows `[webui].port` (default `8787`).
3. Enter `http://<IP>:8787` and your password in the Desktop / Android client to connect.

If the Runtime API is enabled (`[api].enabled = true`), WebUI automatically proxies Runtime API features (Probes, Memory Queries, Automations, AI Chat, etc.) without needing to expose the Runtime API port separately.

---

## FAQ

**Q: What if I forget the password?**

Edit the `[webui].password` field directly in `config.toml` and restart WebUI. Changing the password automatically invalidates old login sessions, requiring you to log in again with the new password.

**Q: Why didn't the Bot react after saving config?**

Most settings support hot reload. However, a few critical settings (such as WebSocket address, WebUI port, and API port) require a restart to take effect, and a prompt will appear upon saving.

**Q: Why did logs stop scrolling?**

Check whether log streaming was accidentally paused. Click the Play button on the Logs page to resume live streaming.

**Q: Why does the probe say Runtime API is unreachable?**

Confirm that `[api].enabled = true` and the Bot is currently running. The Runtime API is served by the Bot main process and is naturally unreachable when the Bot is stopped.
