<p align="center">
  <a href="platform-features.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="platform-features.zh-CN.md">简体中文</a></sub>
</p>

# Platform Features

This document records the capabilities and limitations currently wired up under `apps/undefined-chat/src/platform/`.

## Keyboard Shortcuts

`KeybindingManager` is wired into `App.tsx`. It maps macOS `Cmd` to `Ctrl` and calls `preventDefault` only when a registered shortcut matches.

Current default bindings:

- `Ctrl/Cmd+N`: Create a new session.
- `Ctrl/Cmd+K`: Focus the input box; if the draft is not a command, insert `/` and open command mode.
- `Ctrl/Cmd+/`: Toggle sidebar collapse on desktop; toggle the session drawer on mobile.
- `Ctrl/Cmd+,`: Open Runtime settings.
- `Escape`: Close delete confirmation, settings panel, or mobile drawer.

`Enter` to send, `Shift+Enter` for newline, and arrow keys/Tab/Enter inside the command palette are handled directly by `MessageComposer`.

## Mobile Layout

Mobile layout switches using `useMediaQuery("(max-width: 768px)")`:

- The session list opens as a drawer, with the menu button carrying `aria-expanded` / `aria-controls`.
- Opening the drawer moves focus into the drawer, and closing restores focus to the original trigger element where possible.
- The input area uses `env(safe-area-inset-bottom)` and `--keyboard-inset` computed from `window.visualViewport` to avoid the soft keyboard.
- Primary mobile tap targets are enlarged in CSS to a minimum 44px touch target.

jsdom tests cover drawer open/close, ARIA states, and Escape behavior; soft keyboard behavior, safe areas, and Tab order still require real browser or device verification.

## Android Lifecycle

`setupAndroidLifecycle` is registered by `App.tsx` only under an Android UA, listening for official Tauri v2 events:

- `tauri://suspended`
- `tauri://resumed`

When returning to the foreground, it calls `store.bootstrap()` to refresh Runtime config, sessions, the current history page, and active jobs, and re-establishes event subscriptions. Catching up events after SSE disconnection or closure is still handled internally by the store's JSON fallback; there is currently no separate public API exposed for "active per-job catch-up on resume".

## Files and Attachments

Attachment uploads obtain paths via the Tauri dialog and stream-upload them through a Rust command:

- Desktop paths and `file://` URLs undergo local regular-file validation.
- Android `content://` URIs are opened by `tauri-plugin-fs` without forcing local `metadata().is_file()` checks, avoiding content provider compatibility issues.
- The frontend holds only the upload status queue and never directly reads local file contents.

Real Android content provider reads still require device smoke coverage.

## Secure Storage

`supports_system_keyring_target` has code-level support for `linux`, `macos`, `windows`, and `ios`. Among these, iOS has only code-level Keychain compatibility via the `keyring` crate's `apple-native` backend and is not included in builds or releases (no iOS project, CI, or device path), so it is not a supported release platform. Android stores the API Key using Android Keystore + AES-GCM via `SecretPlugin` injected into the generated project: the key is generated inside `AndroidKeyStore` as non-exportable, and the encrypted ciphertext is stored in `MODE_PRIVATE` `SharedPreferences`.

`get_platform_info` distinguishes `supportsSystemKeyring` from `supportsSecureApiKeyStorage`: Android's system keyring capability remains `false`, while its secure API Key storage capability is `true`.

Falling back to writing an insecure local file is permitted only when platform secure storage is unavailable and the user explicitly confirms. Android Keystore writing, reading after restart, and deletion still require real-device smoke coverage.

## Testing

Common commands:

```bash
npm run test:unit -- src/platform/KeybindingManager.test.ts src/platform/AndroidLifecycle.test.ts src/App.test.tsx
npm run check
```

`npm run check` also runs TypeScript, Biome, jsdom integration tests, and `cargo fmt`/`check`/`test`. Real Tauri WebView behavior, Android content URIs, soft keyboards, and background resume are outside jsdom's coverage.
