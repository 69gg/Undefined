<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# Undefined Chat

Undefined Chat is the native Tauri v2 + React 19 chat client under `apps/undefined-chat/`. It connects directly to the Runtime API; sessions, history, tasks, attachments, and events use the Runtime as the source of truth, while local storage keeps only connection settings, API Key state, drafts, and UI cursors.

For full product documentation, see [docs/undefined-chat.md](../../docs/undefined-chat.md).

## Current Capabilities

- Session management: create, delete, rename, and switch sessions. There is currently no pinning field/API.
- Message history: initial loading, cursor-based loading of earlier messages, scroll anchor preservation, and windowed rendering for long histories. Reloading and pagination within the same session share request-order protection; after sending a new message, completing a task refresh, or deleting a session, late old responses will not overwrite message bodies, cursors, or loading states.
- Message rendering: Markdown, tables, task lists, blockquotes, syntax highlighting, and code block copying; unknown languages or highlighting failures fall back to plain-text code, and HTML inside code is never injected into the message body. Body HTML is rendered inline after sanitization, and HTML code blocks can run in a separate preview window.
- Attachments: system file picker, upload status queue, Tauri streaming upload, download, and preview. Currently displays uploading/success/failed states rather than percentage progress.
- Saving connection settings marks in-progress attachment uploads as failed, allowing removal and re-selection after reconnecting; stale upload results cannot restore removed entries. Successfully uploaded attachments for the same Runtime are preserved, while switching Runtime clears old attachments.
- Images: inline `<attachment uid/>` images in message bodies, attachment thumbnails, blob cache, fullscreen viewer, zoom, rotation, and scrollable viewport. The LRU cache targets 60 images; mounted images and opened fullscreen images hold blob references, so when exceeding the target only unused entries are evicted, releasing remaining cache after consumers close or unmount.
- Commands: slash commands, subcommand hints, arrow-key navigation, Tab/Enter completion; empty-state feedback (loading / no match / unavailable); TTL-based command list refresh on window focus.
- Quotes: quote bot messages, quote selected text, send quotes, and jump from quote chips to currently loaded source messages; if the source message is not on the current page, one page of older history is automatically loaded, and further misses require manually loading earlier history.
- Tool call blocks: hierarchical display, status, live running timer, stage details, and input/output previews aligned with WebUI (JSON/Python-style structured output, Markdown output, attachment image preview); history replay supports multi-level fallback across timeline/calls/events.
- Auto-scroll: smart bottom-following toggleable in the settings panel, with preference persisted to `localStorage`.
- Renaming updates only the target session title while preserving the current session, input draft, and mobile drawer; switching sessions mid-request will not be reverted by a late response.
- Events: SSE-first with JSON fallback on disconnect (exponential backoff reconnect, continuous retry for active tasks); full task snapshots restore messages and completed calls and resume from the snapshot cursor, while preserving body prefixes from older Runtimes.
- On reconnect, local tasks that have disappeared from the active list refresh authoritative history for their respective sessions, including non-current sessions; terminal tasks still flushing to history retain the send lock, while deleted sessions are no longer queried. Newly confirmed tasks sent during refresh are not deleted by an earlier empty list and continue subscribing to events.
- SSE subscriptions deduplicate in-flight startups per task; after resuming or finishing a task, late old subscriptions are closed, and old startup failures do not overwrite the active subscription or start extra polling.
- Keyboard shortcuts: `Ctrl/Cmd+N` new session, `Ctrl/Cmd+K` focus input and open command mode, `Ctrl/Cmd+/` toggle sidebar, `Ctrl/Cmd+,` open settings, `Escape` close current modal/drawer.
- i18n: runtime Chinese/English switching with a language-switcher UI and automatic default language detection from the system locale.

## Platform Status

Desktop:

- HTML rendering aligns with the WebUI baseline: body HTML is sanitized and rendered inline; HTML code blocks open in a separate preview window/Activity where scripts are allowed while maintaining `connect-src 'none'`, navigation guards, IPC isolation, temporary `file` URLs, a 1 MB limit, and temporary file cleanup.
- API Keys are stored preferably in the system credential manager / Stronghold. macOS uses Keychain, Windows uses the system credential store, and Linux relies on Secret Service; falling back to an insecure local file requires explicit user confirmation when unavailable.
- The Tauri `fs`/`http` plugins are used exclusively inside Rust commands; frontend JS has no permission to directly read local files or send requests carrying the API key.

Android:

- `content://` URIs returned by the file picker are opened via the Tauri `fs` plugin; the upload pipeline still needs real-device/emulator smoke coverage.
- Lifecycle listening uses Tauri `tauri://suspended` / `tauri://resumed` events; returning to the foreground re-runs bootstrap, accepts the Runtime's full task timeline and corresponding cursor, and resumes subscriptions; events already present in the snapshot are not appended twice. Unmounting or re-registering cleans up listeners still awaiting async registration, and queued stale resume callbacks will not issue new requests.
- Android stores the API Key using Android Keystore + AES-GCM via `SecretPlugin` injected into the generated project: the key is generated inside `AndroidKeyStore` as non-exportable, and the encrypted ciphertext is saved in `MODE_PRIVATE` `SharedPreferences`. The injected Android plugin is wired up with script/Rust test coverage, though real-device smoke verification is still needed; falling back to an insecure file is permitted only when platform secure storage is unavailable and the user explicitly confirms.

iOS:

- Only the `keyring` crate's `apple-native` backend has code-level Keychain compatibility; it is not included in builds/releases (no iOS project, CI, or device path) and is not a supported release platform (see [docs/build.md](../../docs/build.md) "Release excludes iOS").

## Quick Start

```bash
npm ci
npm run check
npm run tauri:dev
```

`npm run check` currently includes Biome, TypeScript, unit/jsdom integration tests, an isolated Node production build regression check, `cargo fmt`, `cargo check`, and `cargo test`.

`npm run build` bundles the app, React, remaining dependencies, and syntax highlighting modules separately. All `highlight.js` language definitions are split into four groups by filename range, still registered synchronously with auto-detection preserved; chunk splitting bounds individual chunk sizes and refines cache granularity while keeping full language support intact. Total download size remains roughly unchanged, though separate gzip streams slightly increase compressed size due to reduced dictionary sharing. `npm run test:build` builds in a temporary directory, checks the default 500 kB chunk limit and chunk import graph, and executes the production highlighting module to verify the full language list, per-language highlighting, and auto-detection results.

Biome is pinned to **2.5.10**, matching Console and the root WebUI configuration; use `npm ci` to install the locked version. The app's `biome.json` uses an independent nested configuration (`root: false`) without inheriting WebUI formatting rules and explicitly enables React's `noArrayIndexKey` rule rather than relying on auto-detection; see [build documentation](../../docs/build.md#6-git-hook-integration) for upgrade conventions.

The Runtime connects to `http://127.0.0.1:8788` by default, and protected requests have `X-Undefined-API-Key` injected by Tauri Rust commands. React never holds the API Key directly.

## Android Smoke Checklist

Run after desktop checks pass:

```bash
npm run tauri:android:init
npm run tauri:android:prepare:check
npm run tauri:android:debug -- --apk
```

`tauri:android:init` runs a repository script after Tauri generates the Android project, injecting `HtmlPreviewActivity` for HTML preview and `SecretPlugin` for Android Keystore secure storage. `src-tauri/gen/` is a generated directory and should not be committed.

On a real device or emulator, verify at least:

- Main UI rendering, mobile session drawer, and that the input box and command palette are not obscured when the soft keyboard opens.
- Runtime LAN connectivity, `/health`, sending messages, and SSE/JSON fallback.
- A job running in the background restores history and active jobs after returning to the foreground.
- `content://` files returned from the system gallery, Downloads, and cloud drive providers can be uploaded.
- Opening and closing the HTML preview Activity leaves no leftover visible window and exposes no external navigation.
- Secure storage status; Android should be able to save, read after restart, and delete the API Key.
