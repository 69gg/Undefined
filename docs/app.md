<p align="center">
  <a href="app.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="app.zh-CN.md">简体中文</a></sub>
</p>

# Cross-Platform Apps & Remote Management

Undefined currently includes two Tauri apps:

- `apps/undefined-console/`: Cross-platform management Console, positioned as a remote WebUI connector / launcher.
- `apps/undefined-chat/`: Native-first WebChat client that connects directly to the Runtime API. See [Undefined Chat](undefined-chat.md) for the full documentation.

> Sections 2–10 below describe the **Console** connector / launcher model (no longer maintaining a parallel backend, opening the remote WebUI lightly). **Undefined Chat is different**: it is a native chat client connecting directly to the Runtime API, with built-in sessions, history, attachments, tool-call rendering, Chinese/English bilingual support, inline HTML rendering with isolated preview windows, and mobile adaptation. See [Undefined Chat](undefined-chat.md) — do not apply the Console's "stay as light as possible" principle below to Chat.

Undefined Console is designed to:

- Store multiple remote connection profiles
- Perform basic connectivity probes against the Management API / Runtime API
- Open the **real remote WebUI** directly on desktop / Android

In other words, instead of maintaining a separately evolving "second backend", it acts as a **connector / launcher** to ensure you get the full experience and complete functionality of the native WebUI.

## 1. Supported Platforms

Initial target platforms:

- Windows
- macOS
- Linux
- Android

Notes:

- `iOS` is currently **not in the release matrix**
- The Release workflow builds and uploads installers for all non-iOS platforms when a tag is pushed

## 2. App Responsibilities

The Tauri app no longer attempts to maintain a long-term parallel backend. Its responsibilities are:

1. Save remote instance connection settings
2. Run basic connectivity probes
3. Automatically attempt to log in to the Management API
4. Pass language / theme preferences through to the remote WebUI
5. Open the real WebUI directly

In short:

- **The browser WebUI is the single source of truth**
- **The Tauri app is responsible for connecting to and opening that source of truth**

## 3. Connection Model

Each connection now uses the following fields:

- `Display Name` (`显示名称`)
- `IP / Domain` (`IP / 域名`)
- `Management Port` (`Management 端口`)
- `Runtime Port` (`Runtime 端口`)
- `Admin Password` (`管理密码`)
- `Notes` (`备注`)

Benefits of this design:

- Users no longer need to manually type two full URLs
- Easier to enter on both desktop and mobile
- Easier to manage both service ports under the same host together

## 4. Roles of Management and Runtime

### Management

Used to:

- Test whether the Management API is reachable
- Log in automatically (if an admin password is provided)
- Open the real WebUI

### Runtime

Used to:

- Perform Runtime API health checks
- Verify that OpenAPI and the runtime state are reachable

Note: Runtime is only an auxiliary probe and does not replace the full backend.

## 5. Language / Theme / Auto-Login

When you click "Open WebUI" in the app, the current implementation will:

1. Attempt to call the login endpoint first if an admin password is provided
2. Pass the current `lang/theme` preference through to the remote WebUI
3. Jump directly to the WebUI's `app` view by default (rather than the landing page)

This means:

- Switching to English / dark mode in the app keeps the opened WebUI consistent whenever possible
- If auto-login succeeds, you enter the WebUI already logged in
- If auto-login fails, you land on the WebUI login page
- Logging out from the WebUI returns you to the main screen instead of staying on the management page

## 6. Recommended Workflow

1. First run on your server or local machine:

```bash
uv run Undefined-webui
```

2. Complete initial password setup and configuration in the browser
3. Start the Bot
4. Add a new connection profile in the desktop or Android app
5. Click "Test Connection" to confirm Management / Runtime are reachable
6. Click "Open WebUI"; if an admin password is saved, it auto-logs in before opening the real backend

## 7. Android Adaptation Notes

Android uses the same connection model, with UI goals focused on:

- Keeping the app itself as lightweight as possible
- Letting the WebUI itself handle the complex management interfaces
- Minimizing the maintenance cost of rebuilding a mobile backend inside Tauri

Future enhancements for the Android experience should prioritize:

- Refining the connection and launcher pages
- Improving the onboarding flow before opening the remote WebUI
- Adding mobile responsiveness to the WebUI itself when needed

## 8. Release Artifacts

Regular users who only want to deploy the Bot do not need to download these app artifacts; simply run `Undefined-webui`. When you need remote management or the native chat client, choose the matching platform artifact from [README — Release Downloads](../README.md#release-downloads).

On each `v*` tag release, the Release workflow uploads:

- Python: `wheel` + `sdist`
- Console: `Undefined-Console-*` desktop and Android artifacts
- Chat: `Undefined-Chat-*` desktop and Android artifacts

Both apps must keep their versions synchronized with the main version in `pyproject.toml`. Use `uv run python scripts/bump_version.py <version>` to update all versions together; the Release workflow verifies `package.json`, `package-lock.json`, `Cargo.toml`, `tauri.conf.json`, and `Cargo.lock` for both Console and Chat.

## 9. Local Development

The apps are located at:

- `apps/undefined-console/`
- `apps/undefined-chat/`

Common commands:

```bash
cd apps/undefined-console
npm install
npm run dev
npm run tauri:dev
npm run tauri:build
npm run tauri:build:no-strip
npm run tauri:android:init
npm run tauri:android -- --apk
```

Undefined Chat uses the same command set:

```bash
cd apps/undefined-chat
npm install
npm run check
npm run tauri:dev
npm run tauri:android:init
npm run tauri:android:prepare:check
```

### Typical Local Debugging Flow

1. Terminal 1:

```bash
cd /data0/Undefined
uv run Undefined-webui
```

2. Terminal 2:

```bash
cd /data0/Undefined/apps/undefined-console
npm run tauri:dev
```

3. In the app:

- Fill in `IP / Domain`
- Fill in `Management Port`
- Fill in `Runtime Port` if needed
- Fill in the admin password
- Click "Test Connection"
- Click "Open WebUI"

## 10. Conclusion

If you want:

- **The most complete feature set**
- **Visuals and interactions closest to the existing WebUI**
- **Minimal long-term drift between duplicate frontends**

Then the most reliable architecture is:

- `Undefined-webui` remains the real backend
- `Tauri App` serves as the remote connector and launcher
