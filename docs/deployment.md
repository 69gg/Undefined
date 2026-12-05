<p align="center">
  <a href="deployment.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="deployment.zh-CN.md">简体中文</a></sub>
</p>

# Installation and Deployment Guide

This project offers the following deployment methods, listed in order of recommendation:

1. **[Source Deployment (Recommended)](#source-deployment-recommended)**: Install and run directly from the repository, making it easy to manage the runtime environment, modify source code, and customize resources.
2. **[One-Click Docker Deployment (Linux)](docker-deploy.md)**: Use this when you want automated setup of Undefined + NapCat along with optional search and music services; recommended over `pip` / `uv tool` installation.
3. **[pip / uv tool Installation (Quick Try)](#pipuv-tool-deployment-quick-try)**: Suitable for a quick test, though support for some features is still incomplete.

> **Release Download Note**: If your goal is to deploy the QQ Bot, you do not need to pick a client installer from GitHub Release Assets—just choose any of the deployment methods above. `Undefined-Console-*` and `Undefined-Chat-*` in Releases are optional clients; see [README — Release Downloads](../README.md#release-downloads) for selection guidance.
>
> **Embedding as a Python Library**: If you do not need to launch the QQ Bot CLI and instead want to reuse Undefined components (`Config`, `AIClient`, Skills, cognitive memory, etc.) in your own application or tests, see the [Python Library API Reference](python-api.md) and [Configuration Guide — Library Embedding Configuration](configuration.md#2-library-embedded-configuration). CLI entrypoints (`Undefined` / `Undefined-webui`) are unaffected by the library embedding API.
>
> Python version requirement: `3.11`–`3.13` (inclusive).
>
> When using `uv`, you usually do not need to manually constrain your system Python version; `uv` will automatically select or download a compatible interpreter according to the project constraints.

---

## Source Deployment (Recommended)

### 1. Clone the Repository

Because this project uses `NagaAgent` as a submodule, clone the repository with:

```bash
git clone --recursive https://github.com/69gg/Undefined.git
cd Undefined
```

If you have already cloned the repository without initializing submodules:

```bash
git submodule update --init --recursive
```

### 2. Install Dependencies

We recommend using `uv` for modern Python dependency management (extremely fast):

```bash
# Install uv (if not already installed)
pip install uv

# Optional: pre-install a compatible interpreter (3.12 recommended)
# uv python install 3.12

# Sync dependencies
# uv will automatically select a 3.11–3.13 interpreter per pyproject.toml
uv sync
```

You also need to install the Playwright browser runtimes (used for web browsing features):

```bash
uv run playwright install
```

### 3. Install the Rendering Runtime

Webpage screenshots and Markdown rendering rely on Playwright browser runtimes. For source deployments, run:

```bash
uv run playwright install
```

`render.render_latex` uses `matplotlib.mathtext` from the Python dependencies to render common math formulas locally—no system TeX installation or external network access is required. Complex TeX environments and custom macros may not be supported, in which case the tool immediately returns a clear error.

`layout=long` in `render.render_html` / `render.render_markdown` reuses the same Playwright runtime as normal rendering and requires no extra system dependencies. The rendering `BrowserContext` forces offline mode and aborts all network requests; inline any required styles, scripts, and images (images can use `data:` / `blob:` resources).

If Playwright's bundled Chromium is not installed, the renderer attempts to reuse a system-installed Chrome/Chromium. To specify a different path, set `[render].browser_executable_path`. Unlike Playwright's bundled browser, version compatibility of system browsers is not guaranteed by Playwright, so running `uv run playwright install` is still preferred in production.

#### Other Host Environment Dependencies

The following dependencies are only required when the corresponding features are enabled; if missing, only those capabilities are affected:

- **Docker**: Code Delivery Agent requires the `docker` executable and an available daemon (the image is specified by `[code_delivery].docker_image`, defaulting to `ubuntu:24.04`, and is pulled on first run). If you do not use this agent, set `[code_delivery].enabled = false`.
- **FFmpeg**: Must be discoverable on `PATH`. Bilibili DASH audio/video muxing, `messages.send_voice`, and WeChat voice-to-SILK conversion all depend on it; related operations fail with a clear error if missing.
- **MCP Server Runtimes**: Only required when configuring local subprocess MCP servers in `config/mcp.json`—Node.js is required when `command` is a Node tool such as `npx`; `uv` is required when `command` is `uvx` (`uvx` is an alias for `uv tool run` and is installed alongside `uv`, see [Install Dependencies](#2-install-dependencies) above).

### 4. Self-Hosted Companion Services (Overview)

The services below support QQ messaging, search, and music features; the same applies to the `pip` / `uv tool` deployment method later in this guide. An OneBot backend is required for running a QQ bot, while the other services are optional. If you already have running instances, you can enter their URLs and credentials directly; Firecrawl can also use the official keyless endpoint without self-hosting. For each service's purpose and selection advice, see the [One-Click Docker Deployment Guide](docker-deploy.md#4-add-optional-features-on-demand). For manual setup, refer to the official documentation in the table below.

| Service | Necessity | Configuration Location | Official Deployment Docs |
|---|---|---|---|
| **OneBot V11 Backend** (NapCat / Lagrange.Core) | **Required**: Undefined does not implement the QQ protocol itself; sending and receiving QQ messages is handled entirely by the protocol backend | `[onebot]`, see [Configuration Guide](configuration.md#43-onebot-protocol-client-connection) | [NapCatQQ](https://github.com/NapNeko/NapCatQQ), [Lagrange.Core](https://github.com/LagrangeDev/Lagrange.Core), [OneBot V11 Standard](https://github.com/botuniverse/onebot-11) |
| **SearXNG Search Service** | Optional: only affects `web_agent`'s built-in `web_search` tool | `[search].searxng_url`, see [Configuration Guide](configuration.md#412-search-search) | [SearXNG (Self-Hosted)](https://docs.searxng.org/) |
| **Firecrawl Search Service** | Self-hosting optional: the `firecrawl_search` tool can use official keyless, an official API key, or a self-hosted instance; requires enabling `firecrawl_search_enabled` (default `false`) | `[search].firecrawl_search_enabled`, `[search.firecrawl]`, see [Configuration Guide](configuration.md#412-search-search) | [Firecrawl Self-Host Docs](https://docs.firecrawl.dev/contributing/self-host) |
| **lxmusic2api Music Service** | Optional: provides song data and audio resolution for the `music.*` toolset; not distributed with this project | `[lxmusic2api]`, see [Configuration Guide](configuration.md#4201-lxmusic2api-music-service) | [lxmusic2api](https://github.com/69gg/lxmusic2api) |

Impact when each service is not deployed:

- **No OneBot backend**: The Bot cannot log in or send/receive any QQ messages; in strict mode, missing `onebot.ws_url` causes an immediate error and exit.
- **No SearXNG and no usable instance configured**: `web_search` is unavailable; `grok_search`, `firecrawl_search`, and `crawl_webpage` work according to their own configurations and are unaffected.
- **No self-hosted Firecrawl**: `firecrawl_search` can still be used. Set `[search].firecrawl_search_enabled = true`, keep `base_url = "https://api.firecrawl.dev"` and `api_key = ""` to use official keyless access, or fill in your own API key. `firecrawl_search` is only hidden when the tool toggle is turned off. For full examples and quota details, see [Firecrawl Usage](docker-deploy.md#firecrawl-official-keyless-or-self-hosted-search).
- **No lxmusic2api** (or `[lxmusic2api].api_key` left empty): All `music.*` tools are hidden from the model tool list; all other features are unaffected.

Additional notes:

- The table above only lists companion services for QQ, search, and music. Model endpoints (`[models.*]`) are not listed here: they can be either self-hosted OpenAI-compatible services or remote APIs, chosen as needed.
- **Want to skip manual setup?** All of the services above (NapCat required; SearXNG / Firecrawl / lxmusic2api optional) can be deployed in one command with `uv run deploy up`. See the [One-Click Docker Deployment Guide](docker-deploy.md).
- Beyond deploying the OneBot backend itself, verify filesystem visibility according to your file sending mode; see [NapCat / Lagrange.Core Deployment Requirements](#napcat--lagrangecore-deployment-requirements) below.
- If using `npx`-based MCP servers in `config/mcp.json`, the host must also have a Node.js runtime.
- Code Delivery Agent requires Docker on the host, and sending native voice messages or muxing Bilibili videos requires FFmpeg; see [Other Host Environment Dependencies](#other-host-environment-dependencies) above.

### 5. Configure Environment

Copy the example configuration file `config.toml.example` to `config.toml` and fill in your settings:

```bash
cp config.toml.example config.toml
```

#### Customization Guide for Source Deployments

- **Partial extension of the main prompt (Recommended)**: Use `[prompt.file_includes]` to place local files into the fixed `p0` / `p1` / `p2` / `p3` / `summary` slots without modifying the Git-tracked main prompt.
- **Full override of prompts / preset copy**: When you need to replace an entire resource file, modify `res/` under the repository root (for example, `res/prompts/`).
- **Custom image assets**: Modify the corresponding files under `img/` (for example, `img/xlwy.jpg`).
- **Precedence**: If you want "working-directory override priority", place `./res/...` in the launch directory—it takes precedence over the default bundled resources (convenient for one installation with multiple runtime configs).

Example of partially extending the main prompt:

```bash
mkdir -p config/prompts
# Create and edit config/prompts/identity.local.xml
```

```toml
[prompt.file_includes]
p0 = "config/prompts/identity.local.xml"
p1 = ""
p2 = ""
p3 = ""
summary = ""
```

The source repository already ignores `config/prompts/*.local.*` in Git and excludes them from build artifacts. On every AI request, file modification timestamps are checked: cached content is reused when unchanged and re-read when modified; changes to configured paths take effect at the standard configuration hot-reload interval. If a file is missing or fails to read, a warning is logged and that slot is skipped without blocking the request. For full configuration details and slot positions, see the [Configuration Guide](configuration.md#4112-promptfile_includes-main-prompt-local-file-includes).

> Git and build exclusions only prevent private files from being committed or packaged; the included content is still sent to the model provider as part of the system prompt, so never store API keys or credentials in those files.

### 6. Start Running

Launch method (choose one):

```bash
# 1) Start the bot directly (without WebUI)
uv run Undefined

# 2) Start the WebUI (edit configuration in a browser and start/stop the bot from WebUI)
uv run Undefined-webui
```

> **Important**: Choose **only one** of the two methods—do not run both simultaneously. If you choose `Undefined-webui`, manage starting and stopping the bot process inside the WebUI.
>
> For WebUI features, see the [WebUI User Guide](webui-guide.md).

#### Graceful Shutdown

Both `SIGINT` (Ctrl+C) and `SIGTERM` trigger the same graceful shutdown sequence: first stop accepting new connections from QQ, WeChat, and ordinary Runtime API requests; wait for already-accepted inbound processing and API requests to finish; stop the historian / memes workers; then let the message handler drain the AI queue and flush history to disk. During draining, OneBot response reception, WeChat sending, and Runtime file download capabilities remain available, and transport, AI clients, retrieval runtimes, and rendering resources are closed only after replies finish. While waiting for workers to finish, the model queue stays available so the historian can still complete profile model requests after writing vectors; new cognitive tasks flushed during message handler teardown are deferred to the next startup. Containers, systemd, and supervisor stop processes with `SIGTERM` by default; make sure their forced-kill timeout covers actual model and download teardown durations. Avoid `SIGKILL` (`docker kill -s KILL`), which skips all disk flushing and cleanup.

When WebUI stops the Bot, it waits by default for graceful shutdown to finish naturally; the stop button, WebUI shutdown, and pre-update stop all use `[webui].stop_timeout_seconds`, without an extra hardcoded 5- or 8-second cutoff. A positive integer sets a forced-termination deadline, while `0` sets no deadline. Even if a stop request is cancelled, subprocess cleanup is converged first. This setting does not alter Docker's or systemd's own stop timeout, so give outer process managers enough time as well.

#### Autostart Option

If you want the WebUI to automatically launch the bot process after startup, set the following in `config.toml`:

```toml
[webui]
autostart_bot = true
```

Running `uv run Undefined-webui` will then automatically start the bot without manual intervention. Defaults to `false`.

### 7. Cross-Platform Behavior & Resource Paths (Important)

- **Resource Loading**: At runtime, the program prioritizes loading same-named `res/...` / `img/...` files from the working directory (for easy overrides), falling back to the package-bundled resources if absent; it also provides a repository-layout fallback lookup so prompts and text assets load properly regardless of which directory you start from.
- **Concurrent Writes**: At runtime, JSON/log files use a "lock file + atomic replace" write strategy, behaving identically across Windows, Linux, and macOS (`*.lock` files will be created).

### Recommended Management-first Workflow

We recommend using `Undefined-webui` as your default entrypoint:

1. Run `uv run Undefined-webui`
2. Open the management console in your browser
3. If `config.toml` is missing, the WebUI generates a template automatically
4. Complete the configuration in the console, save, and validate
5. Click Start Bot directly
6. If remote management is needed, connect the desktop or Android App to this Management API

This avoids the cold-start overhead of "hand-editing config files and repeatedly restarting from the CLI", and is especially convenient for initial setup and remote operations.

---

## Containerized One-Click Deployment (`uv run deploy`)

On Linux, once Docker Engine, the `docker compose` plugin, Git, and `uv` are installed, you can deploy Undefined + NapCat directly:

```bash
git clone https://github.com/69gg/Undefined.git
cd Undefined
uv run deploy up
```

After deployment finishes, open the WebUI using the address and password printed in the terminal, fill in the model API and QQ identity settings, scan the QR code in NapCat to log in, and return to the WebUI to click "Start Bot". Both `container` and `host` modes set `[webui].autostart_bot` to `false` and `[onebot].file_send_mode` to `"stream"`. **For environment preparation, initial setup, remote access, and troubleshooting, refer directly to the [One-Click Docker Deployment Guide](docker-deploy.md).**

Before final confirmation, the wizard only reads configuration; choosing "No" or pressing Ctrl+C will neither generate files nor initialize submodules. Ctrl+C exits the command immediately instead of accepting a default "Continue". Existing `config.toml` files with UTF-8 BOM encoding are supported. `container` mode also automatically maps the shared `deploy/data/cache/python_interpreter/` directory for the Python interpreter so the host Docker daemon can read execution files from the proper host path. Containers that manually mount the Docker socket must configure shared paths according to the [Python Interpreter Tool Guide](../src/Undefined/skills/tools/python_interpreter/README.md#using-host-docker-from-inside-a-container).

Wizard prompts for mode, services, NagaAgent, bind address, and final confirmation can all be cancelled with Ctrl+C; the CLI uniformly prints `已取消。` and exits with code `1` without printing a stack trace. Choosing "No" at final confirmation exits normally with code `0`.

---

## pip/uv tool Deployment (Quick Try)

> **Note**: Feature support for `pip` / `uv tool` installation is not as complete as source deployment and has not been thoroughly tested. If you encounter issues, switching to source deployment is recommended.

Suitable for scenarios where you just want to "install and run directly"—the `Undefined` and `Undefined-webui` commands are installed as executable entrypoints into your environment.

```bash
# Method 1: pip
pip install -U Undefined-bot
python -m playwright install

# Method 2: uv tool (recommended for isolated installation)
# Install uv (if not already installed)
pip install uv

# Optional: explicitly specify a compatible interpreter (uv also selects automatically if omitted)
# uv python install 3.12

uv tool install Undefined-bot
uv tool run --from Undefined-bot playwright install
```

> **Rendering Dependency Reminder**: Just like source deployment, you must pre-install the Playwright browser runtimes on the host. See [3. Install the Rendering Runtime](#3-install-the-rendering-runtime) above. Without it, HTML and Markdown image rendering may fail; common LaTeX formulas use local `mathtext` and do not require a browser.

After installation, prepare `config.toml` in any directory and launch (for library embedding, you can also use `Config.from_mapping()` instead of a config file; see [python-api.md](python-api.md)):

```bash
# Launch method (choose one)
#
# 1) Start the bot directly (without WebUI)
Undefined
#
# 2) Start the WebUI (edit configuration in a browser and start/stop the bot from WebUI)
Undefined-webui
```

> **Important**: Run **either** `Undefined` **or** `Undefined-webui`, never both processes at the same time; otherwise you will hit issues such as duplicate logins or duplicate message handling.
>
> - Choosing `Undefined`: Runs the bot directly in the terminal; after editing `config.toml`, restart to apply (or rely on hot reload).
> - Choosing `Undefined-webui`: After startup, open the WebUI (default `http://127.0.0.1:8787`, default password `changeme`; **you must change the default password on first launch—the default password cannot be used to log in**; configurable under `[webui]` in `config.toml`), edit/validate configuration online, and start/stop the bot process from the WebUI.
> - To automatically launch the bot process when `Undefined-webui` starts, set `autostart_bot = true` under `[webui]` in `config.toml` (default `false`).

> When `Undefined-webui` detects that `config.toml` is missing in the current directory, it automatically generates one from `config.toml.example` so you can edit it directly in the WebUI.
> Tip: Resource files are bundled in the package, allowing startup outside the project root; for customization, refer to the source deployment customization guide above.

### Full Logs (For Troubleshooting)

If you want to keep complete installation or runtime logs, redirect output directly to a file:

```bash
# pip install log
python -m pip install -U Undefined-bot 2>&1 | tee install.log

# Runtime log (CLI)
Undefined 2>&1 | tee undefined.log

# Runtime log (WebUI)
Undefined-webui 2>&1 | tee undefined-webui.log
```

### Customizing pip/uv tool Deployments

The wheel bundles `res/**` and `img/**`. To make customization easy, the program uses an "overridable" loading strategy for resource files:

1. Load a same-named file from the working directory first (e.g., `./res/prompts/...`)
2. If not present, fall back to the resource bundled inside the installed package

When you only need to append locally to the main prompt, prefer `[prompt.file_includes]` described above: it checks local files in the working directory on each request and re-reads them after edits without duplicating the entire default prompt.

When you truly need to override whole resource files, do not modify `site-packages`—just place override files in the working directory, for example:

```bash
mkdir -p res/prompts
# Place the prompts you want to modify at the matching paths (keep filenames and directory hierarchy identical)
```

Full resource overrides use an in-process resource cache, so restart the Bot after making edits. If you want to edit the "default prompts / default copy" directly (rather than overriding per working directory), use "Source Deployment" above, edit `res/` in the repository, and run from there; modifying `site-packages/res` in an installed environment is not recommended (upgrades will overwrite it).

If you are unsure where the default prompt file resides inside the installed package, print its path with the command below (useful for copying one out to edit):

```bash
python -c "from Undefined.utils.resources import resolve_resource_path; print(resolve_resource_path('res/prompts/undefined.xml'))"
```

Resource loading self-check (to verify wheel resources are available):

```bash
python -c "from Undefined.utils.resources import read_text_resource; print(len(read_text_resource('res/prompts/undefined.xml')))"
```

---

## NapCat / Lagrange.Core Deployment Requirements

The Bot supports three modes for sending local files, defaulting to `local` to preserve legacy deployment behavior. **Whether a shared filesystem is required depends on the mode**:

| Mode | Shared Filesystem | Backend Requirement | Runtime File Listener |
|---|---|---|---|
| `local` (default) | Must be visible at the sent path | Can read the path / `file://` URI provided by the Bot | Not required |
| `url` | Not required | Supports HTTP URLs on the corresponding message / file APIs and can reach Runtime | Required |
| `stream` | Not required | Supports NapCat's `upload_file_stream` extension | Not required |

```toml
[onebot]
file_send_mode = "local"
file_send_host = "127.0.0.1" # Used only in URL mode; must not include scheme, port, or path
```

`local` works for the same host, the same container, or separate containers sharing a volume at matching internal paths. The protocol backend reads the URI in **its own filesystem**; an unmounted path still fails with `ENOENT`.

`url` mode reuses the `[api]` Runtime HTTP service without opening an extra port. Set `file_send_host` to an IPv4 address, IPv6 address, or domain name actually reachable by the protocol backend; IPv6 addresses are formatted into bracketed URLs automatically. The port uses the actual bound listening port—if you change `api.port` without restarting, the old port remains in use. The default `127.0.0.1` only works when the protocol backend shares a network namespace with the Bot; inside an isolated container, loopback points to the container itself. Also make sure `[api].host` is bound so the protocol backend can connect. If Runtime is disabled or not ready, preparation fails with an error and will not auto-start the service.

URLs use per-file independent tokens valid for 16 minutes and support `HEAD`, `Range`, and repeated reads. Downloads read an independent copy saved by the Bot, so deleting the business source file or switching modes does not break active links. Expired tokens reject new requests while allowing in-progress reads to complete before cleaning up the copy. Do not log file URL query strings in reverse-proxy access logs.

`stream` uploads over the existing OneBot WebSocket in 64 KiB chunks, awaiting acknowledgement per chunk, then issues a separate completion request verifying path, size, and SHA-256 before sending the QQ message. Stream file deliveries for a single Bot are serialized and multiple files are prepared sequentially, while text messages are unaffected by the upload lock. File preparation, sending, and fallback after a definite failure share an 8-minute budget excluding queue wait time; the protocol backend explicitly retains the file for 16 minutes. On failure of an incomplete stream, only that stream is reset; completed files rely on retention expiry for cleanup and the global temp-directory wipe endpoint is never called. Zero-byte files are not supported, and uploads are neither automatically retried nor resumed across restarts.

**Legacy configs without the new fields and without an environment variable override continue to use `local`.** When cross-filesystem delivery is needed, explicitly set `onebot.file_send_mode = "url"` or `"stream"`. If `stream` is selected and the protocol backend explicitly reports no support for the extension, the Bot prompts you to switch configuration instead of silently falling back. NapCat extensions cannot be assumed across all OneBot implementations; when using implementations like Lagrange.Core, choose `local` based on its actual capabilities, or verify HTTP URL support for both message and standard file upload APIs before selecting `url`.

When using `uv run deploy up`, the deployment tool explicitly writes `file_send_mode = "stream"` for the bundled NapCat in both `container` and `host` modes, requiring neither a shared send directory nor a Runtime download address.

The implementation references the pinned [NapCat upload example](https://github.com/NapNeko/NapCatQQ/blob/109d0c1dff755875f3b79795e99cee6115289fbb/packages/napcat-onebot/action/stream/test_upload_stream.py) and [UploadFileStream](https://github.com/NapNeko/NapCatQQ/blob/109d0c1dff755875f3b79795e99cee6115289fbb/packages/napcat-onebot/action/stream/UploadFileStream.ts). While the Bot's new transport layer uses chunked I/O, that upstream implementation still constructs a full in-memory buffer when merging disk chunks, and existing attachment registration may also read the whole file; **bounded end-to-end memory usage is not guaranteed**.

### Affected Features

Local sources from the following features all pass through this transport layer while preserving original attachment UIDs, display filenames, and history semantics:

- `/stats` statistics charts
- `render.render_markdown` / `render.render_latex` rendered images
- Scheduled tasks sending images / audio
- `code_delivery_agent` code delivery archives
- `messages.send_text_file` / `messages.send_url_file`
- Bilibili video download and sending

This also covers voice messages, video thumbnails, and media inside nested merged-forward messages, supporting both CQ strings and message segment arrays. Existing HTTP/HTTPS URLs, Base64 strings, or protocol backend resource IDs pass through untouched. Both settings support hot reload per delivery snapshot; see the [Configuration Guide](configuration.md#43-onebot-protocol-client-connection).
