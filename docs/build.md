<p align="center">
  <a href="build.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="build.zh-CN.md">简体中文</a></sub>
</p>

# Build Guide

This document describes the main build workflows in the Undefined repository, including:

- Python package builds (`wheel` / `sdist`)
- Local development and verification for the `Undefined-webui` management console
- Desktop / Android builds for the cross-platform connector `apps/undefined-console/`
- Desktop / Android builds for the native-first chat client `apps/undefined-chat/`
- Manual GitHub Actions artifact builds
- The GitHub Release workflow publishing matrix

> Conventions:
>
> - The browser-based management entrypoint remains `uv run Undefined-webui`
> - Desktop / Android Console is an additional connector / wrapper and does not replace `Undefined-webui`
> - Undefined Chat is a native chat client for the Runtime API; Runtime remains the source of truth for sessions, history, tasks, attachments, and events
> - The Release workflow covers `Windows / macOS / Linux / Android` by default and does not include `iOS`

## 1. Environment Preparation

### Python

- Recommended Python: `3.12`
- Supported range: `3.11` – `3.13`
- Recommended tool: `uv`

Install dependencies:

```bash
uv sync --group dev -p 3.12
uv run playwright install
```

### Rendering Environment

`render.render_latex` uses `matplotlib.mathtext` from the Python dependencies to render common math formulas locally, requiring no system TeX, Playwright, or external network access. Complex TeX environments and custom macros may not be supported.

HTML and Markdown image rendering require Playwright:

```bash
uv run playwright install
```

The rendering `BrowserContext` forces offline mode; external images, fonts, styles, and scripts will not load and should be inlined instead.

### Node.js / Rust / Tauri

If you need to build the cross-platform Console or Chat apps, also prepare:

- Node.js: `22` recommended
- Rust stable
- System dependencies required by Tauri v2
- For Android builds: Java 17, Android SDK / NDK

## 2. Python Package Builds

Build distribution packages:

```bash
uv build
```

Build only the wheel:

```bash
uv build --wheel
```

Common local checks:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest tests/
```

If you modified packaged assets such as `res/`, `img/`, or `config.toml.example`, also verify that all expected files are included in the built wheel.

## 3. Browser Management Console

### Local Development Entrypoint

We recommend running directly:

```bash
uv run Undefined-webui
```

This command launches the management console. Recommended workflow:

1. Start `Undefined-webui`
2. Open the WebUI in a browser
3. If `config.toml` is missing, let the WebUI generate a template automatically
4. Complete the configuration in the WebUI, save, and validate
5. Click Start Bot directly

### Notes

WebUI static assets in this repository are served directly by the Python backend, so no extra frontend bundling command is needed.

If you modify:

- `src/Undefined/webui/templates/`
- `src/Undefined/webui/static/js/`
- `src/Undefined/webui/static/css/`

Run at least:

```bash
uv run pytest tests/test_webui_management_api.py -q
uv run ruff check src/Undefined/webui
```

## 4. Cross-Platform Apps

The App is not intended to maintain a separate long-lived backend; instead it:

- Saves connection profiles
- Manages instances using one IP/domain + two ports
- Tests Management / Runtime endpoints
- Attempts automatic login and opens the real remote WebUI
- Returns to the main screen after exiting the WebUI

Cross-platform Console lives at:

```text
apps/undefined-console/
```

Undefined Chat lives at:

```text
apps/undefined-chat/
```

### Install Dependencies

```bash
cd apps/undefined-console
npm install
```

Chat uses the same installation steps:

```bash
cd apps/undefined-chat
npm install
```

### Local Web Shell Debugging

```bash
npm run dev
```

### Desktop Debugging

```bash
npm run tauri:dev
```

### Desktop Build

```bash
npm run tauri:build
```

#### Notes on Local Linux AppImage Builds

On some newer Linux distributions, running `npm run tauri:build` locally may fail at the AppImage stage, typically with:

- `failed to run linuxdeploy`
- or `strip` failing to handle `.relr.dyn` sections

If you hit this locally, run:

```bash
NO_STRIP=true npm run tauri:build
```

Or use the shortcut script provided in the repository:

```bash
npm run tauri:build:no-strip
```

If you only want to verify the Linux installer pipeline locally first, you can also build only `deb`:

```bash
npm run tauri:build:no-strip -- --bundles deb
```

This issue is mainly caused by local `linuxdeploy` / `strip` toolchain compatibility and does not necessarily indicate a problem in the project code or Tauri configuration.

### Android Initialization and Build

We recommend using the repository script to uniformly check the environment, initialize generated projects, build, and collect artifacts:

```bash
uv run python scripts/build_native_apps.py check --targets android --android-abi arm64-v8a
uv run python scripts/build_native_apps.py build --product chat --targets android --android-abi arm64-v8a
```

The script only builds targets buildable locally on the current machine and does not automatically install the Android SDK, NDK, or Rust targets. When dependencies are missing, `check` and `build` report the commands needed to install them.

For initial setup or CI environments, initialize the Android project first:

```bash
npm run tauri:android:init
```

Undefined Chat's `tauri:android:init` automatically runs `scripts/prepare_tauri_android.py` after Tauri generates `src-tauri/gen/android`, injecting `HtmlPreviewActivity` for mobile HTML previews and `SecretPlugin` for Android Keystore secure storage into the generated project. `src-tauri/gen/` remains a generated directory and is not committed to the repository.

Build Android:

```bash
npm run tauri:android -- --apk
```

The repository also keeps a debug APK build path so CI can reliably produce installable APKs:

```bash
npm run tauri:android:debug -- --apk
```

## 5. Platform Dependencies

### Linux

Building the Tauri desktop app usually requires:

```bash
sudo apt-get update
sudo apt-get install -y \
  libwebkit2gtk-4.1-dev \
  libgtk-3-dev \
  libayatana-appindicator3-dev \
  librsvg2-dev \
  patchelf
```

### macOS

- Builds `.dmg`
- Code signing / notarization requires additional Apple certificates and secrets
- The current Release workflow reserves hooks for future integration

### Windows

- Builds `.exe` / `.msi`
- If code signing is needed later, certificate configuration can be added in CI

### Android

Requires:

- Java 17
- Android SDK
- Android NDK
- Rust Android targets

The Release workflow builds signed release APKs for `arm64-v8a`, `armeabi-v7a`, `x86`, and `x86_64` for both Console and Chat. Release environments must configure `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, and `ANDROID_KEY_PASSWORD`; the Android release job fails if any secret is missing.

## 6. Git Hook Integration

WebUI, Console, and Chat all use **Biome 2.5.10**. Both apps pin this version in `package.json`, and lockfiles plus the `biome.json` schema in the root and both apps are maintained in sync; use `npm ci` to install the locked tool version.

Biome v2 expresses check scope and exclusions via `files.includes`. Both apps set `root: false` in their `biome.json` to avoid `nested root configuration` errors when checks are invoked from the repository root, while using `extends: []` to **explicitly opt out of inheriting the root config** and declaring `formatter.indentStyle = "tab"`. Thus app formatting and lint rules are determined solely by each app's local config, and root WebUI rules (4-space indentation, 9 disabled lint rules) never leak into app checks. `root: false` only declares config nesting and does not mean inheriting root rules. WebUI scripts remain scoped separately by the root config's `files.includes`, and Console's `npm run lint:webui` explicitly uses the root config via `--config-path ../../biome.json`. Future upgrades should migrate all three configs together and run `npm run check` in both apps rather than only bumping the schema version. See the [official Biome v2 upgrade guide](https://biomejs.dev/guides/upgrade-to-biome-v2/).

Version-controlled git hooks are provided in the repository:

```text
.githooks/pre-commit
```

> Pre-tag version consistency validation does not run in local hooks (Git has no `pre-tag` event); the Release workflow handles it by calling `scripts/release_notes.py validate`.

Installation:

```bash
bash scripts/install_git_hooks.sh
```

Once installed:

- `pre-commit` continues running Python `ruff + mypy`
- When a commit touches `apps/undefined-console/`, `apps/undefined-chat/`, `src/Undefined/webui/static/js/`, `biome.json`, or CI workflows, it also runs the corresponding app checks:
  - `Biome` check
  - `TypeScript` typecheck
  - `cargo fmt --check`
  - `cargo check`

Note: if app dependencies are not yet installed locally, run first:

```bash
cd apps/undefined-console
npm install
cd ../undefined-chat
npm install
```

## 7. Release Workflow

The tag-based release workflow is located at:

```text
.github/workflows/release.yml
```

Trigger:

- Pushing a tag: `v*`

Main workflow stages:

1. `verify-python`: Verifies that the tag, build version, and latest version in `CHANGELOG.md` match, and runs `ruff`, `mypy`, `pytest`, and `uv build`.
2. `verify-native-app`: Runs `npm run check` for Console and Chat respectively.
3. `build-tauri-desktop`: Builds Console / Chat Linux `.AppImage` / `.deb`, Windows `.exe` / `.msi`, macOS x64 `.dmg`, and macOS arm64 `.dmg`.
4. `build-tauri-android`: Builds Console / Chat Android `.apk`.
5. `build-docker` / `merge-docker`: Builds and publishes multi-arch Docker images; see the next section.
6. `publish-release`: Collects all artifacts and uploads them to GitHub Releases; release notes are generated from the latest `CHANGELOG.md` entry rather than reading tag annotations.
7. `publish-pypi`: Publishes the Python package to PyPI.

Desktop builds and the manual artifact workflow share `scripts/build_tauri_desktop.sh`, preserving `NO_STRIP=true` on Linux and the matrix-specified Rust target. macOS enables verbose Tauri logging; only when a `dmg` build explicitly reports `error running bundle_dmg.sh` does it wait 5 seconds and retry packaging once via `tauri bundle` to avoid re-running frontend and Rust compilation. If the retry still fails, the failure is preserved; compilation, signing, and other platform errors fail immediately. See the [official Tauri distribution docs](https://v2.tauri.app/distribute/#bundling) for separating build and bundle commands.

### Building and Maintaining Docker Images

This section is for image maintainers. For deployment and usage steps, see the [One-Click Docker Deployment Guide](docker-deploy.md).

| Image | Contents & Version |
|---|---|
| `ghcr.io/<owner>/undefined-bot:v<version>` | Undefined core image containing Python 3.12, project dependencies, FFmpeg, Docker CLI, and Playwright Chromium; version matches the project version |
| `ghcr.io/<owner>/undefined-lxmusic2api:<short-sha>` | Built from a pinned upstream lxmusic2api commit, tagged with that commit's short SHA |

`.github/workflows/release.yml` builds these two images whenever a `v*` tag is pushed. `build-docker` builds and pushes digests on native `amd64` / `arm64` runners separately, and `merge-docker` combines them into a multi-arch manifest supporting `linux/amd64` and `linux/arm64`. Image publishing uses the built-in `GITHUB_TOKEN`, with `packages: write` granted only to these two jobs so no extra push secret is required.

This workflow has no `workflow_dispatch`, so older tags will not automatically backfill images. To build locally, run the command below at the repository root, replacing `<owner>` and `<version>` with your deployment image owner and current project version:

```bash
docker build -f src/Undefined/deploy/templates/Dockerfile.bot -t 'ghcr.io/<owner>/undefined-bot:v<version>' .
```

Image definitions are centralized in `src/Undefined/deploy/images.py`:

- When upgrading lxmusic2api, update `LXMUSIC2API_UPSTREAM_SHA` to the full 40-character commit SHA and release a new version; CI builds the corresponding image, and the deploy script resolves it only when that service is selected.
- When upgrading NapCat, SearXNG, Firecrawl, or their dependencies, update the image references and `PIN_VERIFIED_ON` together. `playwright-service` and `nuq-postgres` currently use `latest`.
- After editing, run `uv run pytest tests/test_deploy_catalog.py tests/test_deploy_generate.py tests/test_deploy_packaging.py` to verify image references, generated configs, and packaged assets.

### CI Workflow (`ci.yml`)

Pull requests and pushes to `main` / `develop` trigger `.github/workflows/ci.yml`, with workflow-level `permissions: contents: read`, concurrency cancellation (new pushes on the same ref cancel older runs), and `timeout-minutes` on every job:

1. `quality-check` (Python 3.12): `ruff` + `ruff format --check` + `mypy` + `pytest tests/ --cov` (fails if coverage drops below `fail_under` in `pyproject.toml`) + `uv build --wheel` with wheel asset verification. This job also runs `setup-node` and `npm ci --prefix tests/frontend` so that WebUI frontend Node behavior tests (driving a real DOM with jsdom) actually execute—without that install, `_require_env()` in that file **fails immediately** (it only skips in local non-CI environments).
2. `python-compat` (3.11 / 3.13): `pyproject.toml` declares `>=3.11,<3.14`, so `mypy` and `pytest` run at both boundary versions.
3. `native-app-quality-check` (Console / Chat matrix): `npm run check`.

Terminal-state snapshot tests for chat tasks should record `finished_at` via the real completion flow before comparing snapshots against the history timeline, using an advanceable fake clock to verify that elapsed duration freezes after completion instead of relying on two clock reads falling in the same millisecond.

Dependencies are installed uniformly via `uv sync --group dev`: `dev` is the single tool manifest (including `pytest-cov` and `types-*` stubs), with no duplicate `ci` group or `[project.optional-dependencies]`.

## 8. Manual Artifact Workflow

If you only want GitHub Actions to compile the native apps once and download artifacts manually from the workflow run page without creating a GitHub Release or publishing to PyPI, use:

```text
.github/workflows/manual-native-artifacts.yml
```

Trigger:

- `workflow_dispatch`

Default inputs build `Undefined Chat`:

- Desktop: Linux `.AppImage` / `.deb`, Windows `.exe` / `.msi`, macOS x64 / arm64 `.dmg`
- Android: `arm64-v8a` debug APK

Optional inputs:

- `source_ref`: Branch, tag, or SHA to build; defaults to the ref selected on the Actions page if left blank.
- `product`: `chat`, `console`, or `all`.
- `build_desktop`: Whether to build desktop targets.
- `desktop_platform`: `all`, `linux`, `windows`, or `macos`.
- `build_android_debug`: Whether to build the Android debug APK.
- `android_abi`: `arm64-v8a`, `armeabi-v7a`, `x86`, `x86_64`, or `all`.

Boundaries of the manual artifact workflow:

- When the built source includes `scripts/build_tauri_desktop.sh`, it reuses the Release desktop build logic; when selecting an older `source_ref` without this script, it keeps the legacy Tauri build commands and target architecture flags.
- Does not invoke `gh release create`.
- Does not publish the Python package to PyPI.
- Android builds only the debug APK and does not require release keystore secrets.
- Artifacts are uploaded to the workflow run via `actions/upload-artifact` with a default retention of 14 days.

Note: GitHub's manual `workflow_dispatch` trigger generally requires the workflow file to already exist on the default branch. If the file exists only on a feature branch, the Actions page may not list the manual workflow; once merged into the default branch, you can point `source_ref` at any branch to build, such as `feature/chat-app`.

## 9. Release Artifact Matrix

For end-user download guidance, see [README — Release Downloads](../README.md#release-downloads); this section only documents the build and release matrix. Deploying the Bot itself does not require downloading Console or Chat client installers.

Each official Release plans to upload:

- Python
  - `wheel`
  - `sdist`
- Windows
  - `Undefined-Console-*-windows-x64-setup.exe`
  - `Undefined-Console-*-windows-x64.msi`
  - `Undefined-Chat-*-windows-x64-setup.exe`
  - `Undefined-Chat-*-windows-x64.msi`
- Linux
  - `Undefined-Console-*-linux-x64.AppImage`
  - `Undefined-Console-*-linux-x64.deb`
  - `Undefined-Chat-*-linux-x64.AppImage`
  - `Undefined-Chat-*-linux-x64.deb`
- macOS
  - `Undefined-Console-*-macos-x64.dmg`
  - `Undefined-Console-*-macos-arm64.dmg`
  - `Undefined-Chat-*-macos-x64.dmg`
  - `Undefined-Chat-*-macos-arm64.dmg`
- Android
  - `Undefined-Console-*-android-*-release.apk`
  - `Undefined-Chat-*-android-*-release.apk`

`iOS` is not currently in the release matrix.

## 10. Recommended Local Build Order

If you are preparing a release, run the following local checks in order:

```bash
uv sync --group dev -p 3.12
uv run ruff check .
uv run ruff format --check .
uv run mypy .
uv run pytest tests/ --cov
uv build
```

If the changes involve the Apps:

```bash
cd apps/undefined-console
npm install
npm run check  # Linting and tests (lint/typecheck/test/cargo fmt/check/test, see package.json)
# Note: npm run tauri:build runs npm run build automatically; no manual frontend build needed

cd ../undefined-chat
npm install
npm run check  # Biome, TypeScript, unit + e2e (jsdom), Node production build regression, cargo fmt/check/test
```

If the changes involve the Android build chain:

```bash
uv run python scripts/build_native_apps.py check --targets android --android-abi arm64-v8a
uv run python scripts/build_native_apps.py build --product chat --targets android --android-abi arm64-v8a
```

To troubleshoot lower-level Tauri Android commands, run directly:

```bash
npm run tauri:android:init
npm run tauri:android:prepare:check  # Verifies generated Undefined Chat project includes HtmlPreviewActivity/SecretPlugin
npm run tauri:android:debug -- --apk
```

## 11. General Recommendations

- For daily development and initial deployments, verify the full `uv run Undefined-webui` workflow first.
- When modifying management endpoints, update `tests/test_webui_management_api.py` first.
- When changing the release matrix, make sure to update `README.md`, [Undefined Chat](undefined-chat.md), and this document in sync.
- When modifying app build scripts, check `apps/undefined-console/package.json`, `apps/undefined-chat/package.json`, and `.github/workflows/release.yml` together.
