<p align="center">
  <a href="undefined-chat.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="undefined-chat.zh-CN.md">简体中文</a></sub>
</p>

# Undefined Chat

Undefined Chat is the native-first WebChat client under `apps/undefined-chat/`. Targeting desktop and Android, it connects directly to the Runtime API and treats the Runtime as the source of truth for conversations, history, jobs, attachments, and events; Tauri handles local connection configuration, API Key storage, upload/download bridging, event subscription, and platform isolation capabilities.

## Current Feature Matrix

| Capability | Status | Notes |
|---|---|---|
| Conversation management | Implemented | Create, delete, rename, switch; rename preserves active conversation, draft, and mobile drawer; pinned conversations are not implemented |
| History pagination | Implemented | Cursor-based loading of older messages, maintaining scroll anchor after prepend; windowed rendering for very long histories |
| Markdown rendering | Implemented | Tables, blockquotes, lists, task lists, links, inline/fenced code |
| Code highlighting | Implemented | `highlight.js` with multi-language auto/explicit highlighting and copy support |
| Inline HTML rendering | Implemented | Message-body HTML rendered inline after sanitization, aligned with the WebUI baseline |
| HTML preview window | Implemented | Separate window / Android Activity via temporary file URL; scripts enabled inside preview while preserving `connect-src 'none'`, navigation guard, IPC isolation, 1 MB cap, and temp file cleanup |
| Attachment upload/download | Implemented | Tauri streaming upload, download, and preview; shows upload status without percentage progress |
| Image display | Implemented | UID attachment images fetched via Tauri preview interface as blobs; supports inline, attachment area, and fullscreen viewing |
| Tool call blocks | Implemented | Hierarchical display, status, live running timer (unified clock), stage detail, and input/output previews consistent with WebUI (JSON/Python-style structured view, Markdown output, attachment image preview); in-agent body and sub-calls ordered chronologically; history replay supports multi-level `timeline`/`calls`/`events` fallback |
| Event stream | Implemented | SSE-first with JSON fallback on disconnect/error (exponential backoff reconnect, continuous retries for active jobs) |
| Command palette | Implemented | `/` suggestions, subcommands, arrow keys, Tab/Enter completion; empty-state feedback (loading / no match / unavailable); refreshes command list on window focus by TTL |
| Message quoting | Implemented | Quote bot messages, quote text selections, send quotes, and jump from quote chips to loaded source messages (loads one page of older history automatically if not on current page; manual continuation if still not found) |
| Auto-scroll | Implemented | Smart bottom-follow + toggle in settings panel, preference persisted to `localStorage` |
| Keyboard shortcuts | Implemented | `Ctrl/Cmd+N`, `Ctrl/Cmd+K`, `Ctrl/Cmd+/`, `Ctrl/Cmd+,`, `Escape` |
| i18n | Implemented | Runtime bilingual Chinese/English switching + language toggle UI + system language detection; both UI copy and logic-layer error messages use the dictionary (store holds keys, UI renders via `t()`) |
| Platform detection | Implemented | Determines actual platform via Rust `get_platform_info` (replacing UA sniffing); mobile layout combines real platform + viewport breakpoint, desktop wraps with `DesktopLayout` |
| Mobile adaptation | Implemented | Conversation drawer (`role=dialog`/`aria-modal`/Tab focus trap/focus restoration), soft-keyboard avoidance, safe areas (including landscape sides), landscape/tablet breakpoints, 44px touch targets; Android only (not iOS); background job catch-up relies on SSE disconnect fallback; logic covered by jsdom tests |
| Mobile secure storage | Implemented | Android uses Keystore + AES-GCM with non-exportable keys in `AndroidKeyStore` and ciphertext in `MODE_PRIVATE` `SharedPreferences`; explicit insecure fallback allowed only when platform storage is unavailable |

## Undefined Chat vs WebUI WebChat

| Capability | Undefined Chat | WebUI WebChat |
|---|---|---|
| Entrypoint | Standalone Tauri + React App | Built-in chat page in `uv run Undefined-webui` |
| Primary goal | Native chat workbench suited for long-running background use on desktop/mobile | Chat and debugging entrypoint inside the management console |
| Source of truth | Runtime API | Runtime API, proxied through the WebUI backend |
| Local state | Connection settings, API Key state, active selection, drafts, UI cursors | Browser preferences and UI state |
| Event continuation | SSE-first, falling back to JSON polling on failure | Primarily JSON polling, SSE retained for compatibility |
| Attachments | Tauri streaming upload/download | Proxied upload through WebUI backend |
| Key storage | Desktop system keyring/Stronghold; Android Keystore + AES-GCM | WebUI backend injects Runtime auth key |
| HTML rendering | Sanitized inline body + isolated Tauri window / Activity | Sanitized inline body + browser iframe sandbox |

## Runtime as the Single Source of Truth

Undefined Chat does not persist authoritative chat data. All of the following come directly from Runtime:

- `GET /api/v1/chat/conversations`
- `GET /api/v1/chat/history`
- `GET /api/v1/chat/jobs/active`
- `GET /api/v1/chat/jobs/{job_id}/events`
- Attachment metadata, download URLs, and preview URLs returned by the Runtime attachment API

Only UI-related state is stored locally, such as the active conversation, drafts, event cursors, window layout, connection profiles, and whether insecure storage fallback is allowed. After refresh, restart, or device switching, the client must re-hydrate conversations and job states from Runtime.

When connecting to a different Runtime, the client clears the previous instance's drafts, attachment UIDs, message quotes, history, jobs, and image preview cache, and discards late responses or subscription notifications from the old instance to prevent cross-instance misdirected sends when conversation IDs collide. Reconnecting to the same Runtime and Android resume preserve editing state and UI preferences; auto-scroll, platform, and layout preferences are also preserved when switching instances.

Sending a request immediately clears the editor and renders an optimistic user message. If sending fails, that optimistic message is removed and only the original draft, attachments, or quotes that have not been edited since the request was issued are restored; new input or explicit clearing is preserved per field independently so the user's next message is never overwritten.

## Connections & Events

Runtime requests must be assembled by Tauri commands under the configured origin, preventing React from passing arbitrary URLs to bypass target-host restrictions. React never holds the API Key directly; protected requests have `X-Undefined-API-Key` injected on the Rust side.

Saving connection settings pauses Runtime requests and job subscriptions. After the URL is saved, if saving the key or fallback confirmation fails, the previous URL is restored (or cleared on initial setup); the client displays the target actually saved on the native side and keeps the configuration screen in a non-sendable state requiring the key to be re-entered to connect. The same restriction holds if restoring the URL fails; if native settings cannot be read, the last confirmed target is retained and requests remain disabled. The client never operates on a new target using an old conversation view, nor assumes a failed key write had no side effects.

Event strategy:

- Uses SSE by default to subscribe to job events.
- On SSE error/close or native subscription setup failure, calls the JSON events fallback with `job_id + seq` to catch up on missed events; once a message has successfully created a job, subscription failure does not retract the user message or restore the sent draft.
- Runtime job snapshots include `current_timeline`: complete top-level messages, finished and running call trees, and the chronological sequence of in-agent messages and sub-calls. When the client accepts this snapshot, it advances directly to `last_seq`, and SSE and JSON append only subsequent sequence numbers to prevent lost or duplicated body text.
- When an older Runtime lacks `current_timeline`, the client preserves the snapshot's complete text prefix and runs JSON fallback first to replay events and preserve the existing call tree, falling back to authoritative body text when replayed buffer messages are missing. When resuming the same job, JSON replay is reused before advancing the cursor to fill in background tool start, finish, and Agent stage changes even if body text has not changed; if replay fails, the old cursor is retained for SSE recovery. Legacy servers cannot reconstruct full nested Agent ordering beyond the event buffer from body text alone.
- Overlapping JSON requests are validated by job identity and request generation; responses for finished or replaced jobs, or responses lagging behind the already-consumed event cursor, are ignored so late responses never overwrite the next turn's job or roll back reply content.
- Cancellation request errors and SSE connection-status notifications likewise apply only to the matching active job; late notifications from an old job never overwrite the new job's error or connection state.
- When an SSE subscription is already being established for the same job, that in-flight startup is reused; reconnecting or finishing the job invalidates the in-flight startup. Late handles from an old subscription are closed immediately, old startup failures do not trigger new JSON polling, and late results never overwrite the active subscription.
- After a `done` / `error` / `cancelled` event arrives, the client keeps the current conversation's job and send lock active and polls via JSON until `history_finalized=true`, refreshing history and cleaning up the subscription only once history persistence is confirmed.
- History pagination `before` / `next_before` are non-negative integer indices; React and Tauri commands share the exact same numeric contract, and the initial page omits `before`.
- When Android returns to the foreground, `store.bootstrap()` runs to refresh settings, conversations, the current history page, and active jobs; each job accepts its full snapshot and cursor before re-establishing its event subscription. Local jobs that have disappeared from the active list also refresh authoritative history for their conversations, including non-active conversations (deleted conversations are skipped). If a higher sequence number has already been consumed mid-request, the newer local state is kept. Newly confirmed jobs created during the refresh are also kept so a stale empty list cannot cancel their subscriptions; jobs that existed before the refresh began and finished on the server are still reaped according to the authoritative result.
- Re-subscribing on the same Runtime preserves in-progress terminal history refreshes; switching Runtimes or pausing to save connection settings still discards responses from old requests.

## Secure Storage

API Keys must never be exposed to the React state tree or logs. Tauri handles storing, reading, and deleting keys:

- macOS uses the system Keychain; Windows uses Windows Credential Manager.
- Linux relies on Secret Service/keyring; when no keyring is available, falling back to a local file requires explicit user confirmation.
- Android stores the API Key using Android Keystore + AES-GCM via the `SecretPlugin` injected into the generated project: the key is generated inside `AndroidKeyStore` as non-exportable, and the encrypted ciphertext is stored in `MODE_PRIVATE` `SharedPreferences`.
- Fallback mode is intended solely for local development or controlled environments.

> iOS is only compatible at the code level via the `keyring` crate's `apple-native` backend and is not included in builds or releases (no iOS project, CI, or physical-device path); it is not a supported release platform.

## Attachments & Large File Uploads

Attachment uploads are streamed by Tauri from file handles and forwarded to Runtime; React holds only the file selection results and upload state. Desktop paths and `file://` URLs undergo regular-file validation; Android `content://` URIs are opened through `tauri-plugin-fs` without enforcing local `metadata().is_file()` checks.

When saving connection settings, incomplete attachment uploads transition to failed state; once connection is restored, users can remove and re-select files. Already-uploaded attachments on the same Runtime are preserved, and late success or failure responses from old uploads will not resurrect removed items. Normal same-address reconnects or Android resume do not pause config, so in-flight uploads finish normally; switching Runtimes still clears old attachments.

Downloads and previews are likewise handled by controlled Tauri commands. Downloads reserve filenames atomically, appending numeric suffixes to duplicate names so concurrent downloads never overwrite existing files; if candidate names are exhausted, an explicit error is raised. Image attachments invoke `previewAttachment` from `AttachmentImage` or the attachment preview button, fetching attachment bytes with auth on the Rust side and converting them to `Blob` URLs for rendering; fullscreen preview uses the in-app `ImageViewerModal`, releasing temporary URLs on close.

When the history timeline has no global image viewer callback wired up, it uses the local `ImagePreview`. It opens via `Enter` / `Space` from an image, moves focus to the close button, and traps `Tab` / `Shift+Tab` inside the preview; `Escape`, clicking the backdrop, or clicking the close button closes it and restores focus to the triggering image.

## HTML Rendering & Preview

HTML follows a two-tier strategy aligned with the WebUI baseline:

- **Inline body rendering**: HTML in message bodies is sanitized and rendered inline, stripping executable/dangerous content before embedding in the message stream.
- **Standalone preview window**: HTML/HTM code blocks can be opened in an isolated preview window / Activity where scripts are allowed to run, matching the WebUI preview experience.

While allowing script execution, the standalone preview window enforces these security boundaries:

- Writes a temporary `html-preview-*.html` file at runtime and opens the initial `file://` URL via `Url::from_file_path`.
- `connect-src 'none'` blocks network requests inside the preview; form submissions, plugin objects, etc. remain restricted.
- Navigation guard permits only the initial URL and `about:blank`, blocking external navigation.
- Preview window is IPC-isolated from the main app and does not expose the main app's Tauri commands.
- Titles are escaped; combined title + HTML size is capped at 1 MB.
- Closing the window deletes its temporary file; opening a new window cleans up only stale leftovers so backing files of still-open windows are never deleted.

See [HTML Preview Documentation](../apps/undefined-chat/docs/html-preview.md) for details.

## Mobile & Android

Mobile implementation includes:

- Conversation list drawer, backdrop, `Escape` to close, ARIA states, and focus restoration.
- `visualViewport`-driven `--keyboard-inset` for soft-keyboard avoidance in the composer area.
- Safe-area `env(safe-area-inset-*)` insets and 44px mobile touch targets.
- Android lifecycle hooks using Tauri `tauri://suspended` / `tauri://resumed`. Pending async listeners are also cleaned up on unmount or re-registration so released listener callbacks never re-trigger reconnects.

Recommended real-device or emulator smoke coverage:

- `content://` uploads: gallery, Downloads, and cloud drive providers.
- Soft keyboard, safe areas, portrait/landscape rotation, and Tab/touch focus order.
- Resuming jobs running in the background.
- Android Keystore save, post-restart read, delete, and fallback prompt.

## Testing & Releases

`npm run check` in `apps/undefined-chat/package.json` includes:

- `npm run lint`
- `npm run typecheck`
- `npm run test:unit`
- `npm run test:e2e` (Vitest + jsdom integration tests)
- `npm run test:build` (standalone Node test checking temporary production build, chunk sizes and import graph, and highlight consistency across all languages)
- `npm run tauri:fmt:check`
- `npm run tauri:check`
- `npm run tauri:test`

Production builds split the app, React, other dependencies, and highlight modules into separate chunks; all highlight languages remain synchronously registered with auto-detection intact. Chunk splitting caps individual chunk sizes and improves cache granularity while keeping total download size roughly unchanged; separate gzip compression slightly increases compressed size due to reduced dictionary reuse. Build regression executes the actual emitted highlight module to verify language order, per-language output, and auto-detection, while checking default bundle-size thresholds and an acyclic import graph.

jsdom integration tests are not equivalent to real Tauri/Android E2E. Before releasing, run the Android smoke checklist and any necessary desktop Tauri smoke checks.

Versions must stay aligned with the primary version in `pyproject.toml`. `scripts/bump_version.py <version>` synchronously updates the Chat/Console packages, Tauri configs, and lock files. The Android release job runs `npm run tauri:android:init` first to inject `HtmlPreviewActivity` / `SecretPlugin` into Undefined Chat and verifies the generated project with `tauri:android:prepare:check`.
