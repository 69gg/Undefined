<p align="center">
  <a href="html-preview.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="html-preview.zh-CN.md">简体中文</a></sub>
</p>

# HTML Preview

Undefined Chat handles HTML in alignment with the WebUI baseline via two independent paths:

- **Inline body rendering**: Raw HTML in message bodies is parsed into a hast tree via `rehype-raw`, then sanitized against an allowlist via `rehype-sanitize` before inline rendering (see `src/rendering/sanitize.ts`). This path **never executes scripts** — `script`, `on*` event attributes, and `style` attributes are stripped, protocols are restricted to safe schemes such as `http`/`https`/`mailto`, and `hast-util-sanitize`'s `defaultSchema` serves as the security baseline, opening only minimal purely presentational attributes such as `className`.
- **Standalone preview window**: HTML/HTM code blocks display a "Preview HTML" action in the top-right corner. Previews are opened by a Tauri Rust command in a standalone WebView window or Android Activity, with the main React app passing only `{ title, html }`. **Scripts can run inside the preview window** (see the CSP section below).

The rest of this document primarily describes the standalone preview window path.

## Execution Path

```text
MarkdownContent / CodeBlock
  -> onPreviewHtml({ title, html })
  -> runtime-client/tauri.openHtmlPreview
  -> invoke("open_html_preview")
  -> src-tauri/src/preview.rs
```

Rust-side flow:

1. `preview_document_checked` validates that title + HTML total length does not exceed 1 MB.
2. Generates a full HTML document with a CSP `<meta>` tag.
3. Writes `html-preview-*.html` into the system temporary directory.
4. Generates the initial `file://` URL using `Url::from_file_path`.
5. Creates a standalone preview window; on Android, specifies `HtmlPreviewActivity`.
6. The navigation guard allows only the initial URL and `about:blank`.
7. Deletes the corresponding temporary file on window close/destroy; stale `html-preview-*.html` leftovers are also cleaned up before each open.

`build_preview_data_url` is retained as a test/future-fallback helper, but is not the current runtime path.

## CSP

Current CSP (see `PREVIEW_CSP` in `src-tauri/src/preview.rs`):

```text
default-src 'none';
connect-src 'none';
form-action 'none';
object-src 'none';
base-uri 'none';
frame-ancestors 'none';
img-src data: blob:;
media-src data: blob:;
style-src 'unsafe-inline';
font-src data:;
script-src 'unsafe-inline';
```

This means:

- **Inline scripts allowed (`script-src 'unsafe-inline'`)**: Aligned with the WebUI HTML preview baseline, inline scripts are enabled to support tool artifacts such as charts and animations. `unsafe-eval` is not enabled.
- Inline CSS is allowed.
- Images and media allow only `data:` / `blob:`.
- `connect-src 'none'` blocks all outbound network requests, preventing scripts from exfiltrating content.
- Form submissions (`form-action 'none'`), plugin objects (`object-src 'none'`), and `<base>` rewriting (`base-uri 'none'`) are prohibited.
- The preview is an isolated container, not an HTML sanitizer; passed content is rendered verbatim.

### How Isolation Is Maintained with Scripts Enabled

Enabling `script-src` means the preview window can execute arbitrary scripts, yet it cannot access Tauri IPC/invoke, make outbound network calls, or navigate away. Multiple boundaries operate together:

- **IPC isolation relies on missing capabilities (not `withGlobalTauri`)**: Preview window labels take the form `html-preview-{uuid}`, which does not match `capabilities/default.json` (`main-capability`, authorizing only `windows: ["main"]`). Under the Tauri v2 ACL model, a webview matching no capability has zero IPC access, so even with scripts enabled it cannot call back into Rust commands or read main-window data. The underlying `__TAURI_INTERNALS__` is injected regardless of `withGlobalTauri`, so isolation must not rely on it; `test_preview_window_has_no_ipc_capability` in `preview.rs` fails if someone accidentally widens a capability to `*` or `html-preview-*`.
- **Outbound network blocking**: `connect-src 'none'` cuts off script network egress.
- **Navigation protection without relying on CSP**: The Rust-side `on_navigation` guard (`preview_navigation_allowed`) allows only the initial URL and `about:blank`.
- **Embedding prevention via window isolation**: The preview is a standalone OS window rather than an iframe, paired with an `on_new_window` Deny override. `frame-ancestors 'none'` is ignored by browsers when delivered via `<meta http-equiv>` (effective only in HTTP response headers), and is retained solely so it takes effect automatically if delivery ever switches to headers.
- The previously used `navigate-to 'none'` was removed — that directive has been dropped from the CSP spec and was never implemented by browsers, making it a dead directive with zero protection.

## Android

`npm run tauri:android:init` runs `scripts/prepare_tauri_android.py` after generating the Android project to register `HtmlPreviewActivity`:

```kotlin
package com.undefined.chat

class HtmlPreviewActivity : TauriActivity()
```

Verification commands:

```bash
npm run tauri:android:prepare:check
npm run tauri:android:debug -- --apk
```

On a real device, verify that the Activity opens, the main window remains usable after returning, and the preview window cannot navigate to external sites.

## Limitations

- Maximum 1 MB for title + HTML per preview.
- Inline scripts can run (`script-src 'unsafe-inline'`), while `unsafe-eval` remains disabled.
- Does not load external CSS, images, fonts, or network resources (`connect-src 'none'`).
- Does not support form submissions or external iframe embedding.
- Temporary files reside in the system temp directory; `html-preview-*.html` files are cleaned up on window close and before the next open.

## Testing

```bash
cd apps/undefined-chat
npm run test:unit -- src/rendering/HtmlPreview.test.tsx src/rendering/CodeBlock.test.tsx
npm run tauri:test
```

Rust test coverage:

- CSP policy: enables inline scripts while forbidding `unsafe-eval`, preserves `default-src`/`connect-src`/`form-action`/`object-src`/`base-uri` isolation directives, and excludes the removed `navigate-to`.
- IPC isolation regression: preview window labels do not match any capability's `windows` scope (preventing accidental widening to `*` / `html-preview-*`).
- Title escaping.
- 1 MB limit.
- Initial URL / `about:blank` navigation guard.
- Temporary file identification and leftover cleanup helpers.

Real Tauri smoke tests are still required to cover window opening, close cleanup, Windows / spaces / non-ASCII paths, and the Android Activity.
