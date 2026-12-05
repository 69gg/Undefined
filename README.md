<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文 (Simplified Chinese)" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

<table border="0">
  <tr>
    <td width="70%" valign="top">
      <div align="center">
        <h1>Undefined</h1>
        <em>QQ and WeChat bot platform with cognitive memory architecture and multi-agent Skills.</em>
        <br/><br/>
        <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.11--3.13-blue.svg" alt="Python"></a>
        <a href="https://docs.astral.sh/uv/"><img src="https://img.shields.io/badge/uv-auto%20python%20manager-6a5acd.svg" alt="uv"></a>
        <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License"></a>
        <a href="https://pypi.org/project/Undefined-bot"><img src="https://img.shields.io/pypi/v/Undefined-bot.svg" alt="PyPI"></a>
        <br/><br/>
        <i>大鹏一日同风起，扶摇直上九万里。</i><br/>
        <sub><i>"The roc rises with the wind in a single day, soaring ninety thousand miles into the sky." — Li Bai</i></sub>
      </div>
      <h3>Overview</h3>
      <p>
        <strong>Undefined</strong> is a high-performance bot platform built on an asynchronous Python architecture. It connects to QQ via OneBot V11 and supports WeChat private chat through WeChat ClawBot/iLink. Powered by a <strong>cognitive memory architecture</strong> and an in-house <strong>Skills</strong> system with multiple built-in intelligent Agents, it delivers multimodal capabilities such as code analysis, web search, and interactive media tools, alongside a browser-based <strong>WebUI</strong> and <strong>cross-platform Apps</strong> connected to the same management and runtime services.
      </p>
    </td>
    <td width="30%" valign="top">
      <a href="https://raw.githubusercontent.com/69gg/Undefined/main/img/undefined-9527.png">
        <img src="https://raw.githubusercontent.com/69gg/Undefined/main/img/undefined-9527.png" width="100%" alt="Undefined 9527 Autonomous Agent ID Card" />
      </a>
    </td>
  </tr>
</table>

### _Integrates with [NagaAgent](https://github.com/Xxiii8322766509/NagaAgent)!_

---

> 🎬 **[Watch the Undefined Promo Video](https://www.bilibili.com/video/BV1XjYe6KEGN)** (Bilibili)

> 🚀 **Getting Started with Undefined**: Jump to [Quick Start](#-quick-start) for deployment steps, initial configuration, and optional client downloads.

## ⚡ Core Features

- **Skills Architecture**: A redesigned skill system that separates atomic tools (`Tools`) from intelligent agents (`Agents`), supporting automatic discovery and registration.
- **Three-Tier Hierarchical Memory Architecture**: Inspired by human memory—
  - **Short-Term Memory** (`end.memo`): Automatically records concise turn-end notes and injects the most recent N entries to maintain short-term continuity out of the box.
  - **Cognitive Memory** (`end.observations` + `cognitive.*`): The core layer. The AI actively extracts factual new observations (substantive user/group facts and notable self-actions; quality over quantity), which a background historian asynchronously rewrites into time-anchored standalone facts in a vector database. Supports semantic retrieval, time-decayed weighted ranking, MMR diversity deduplication, cross-group memory linkage, and automatic user/group profiling (four sections: metadata / evaluation / body / sharp commentary; merges inject historical events and current timestamps for restrained expansion and deduplication, and non-compliant profiles are forcibly rewritten), with zero foreground latency.
  - **Pinned Notes** (`memory.*`): Persistent self-reminders (self-constraints, to-dos) for the AI, injected on every turn with full CRUD support.
  See [Cognitive Memory Docs](docs/cognitive-memory.md).
- **Management-First WebUI**: Keep `uv run Undefined-webui` as the unified entrypoint. Even if `config.toml` is missing or incomplete, you can enter management mode first to finish configuration, inspect logs, validate settings, and start the Bot.
- **WeChat ClawBot / iLink Private Chat**: Map a WeChat account to a logical QQ identity so it shares permissions, private chat history, cognitive memory, and model preferences while keeping physical reply routing isolated via `wechat:<QQ>`. Supports Markdown, images, files, videos, native voice, quoted replies within the same physical session, and ordered multi-item message forwarding, complete with QR login management, media upload retries, unknown-sender isolation, high-privilege confirmation, and auditing. No OpenClaw or WeChat plugins required (sending native voice requires FFmpeg). See [WeChat iLink Integration](docs/wechat-ilink.md).
- **Remote Management + Multi-Platform Clients**: Browser WebUI, cross-platform Console (management client), and native-first Undefined Chat (chat client) share the same Management / Runtime services for remote management and target `Windows / macOS / Linux / Android` release pipelines.
  - **Undefined Console**: Tauri v2 management client with full administrative controls.
  - **Undefined Chat**: Native-first Tauri v2 + React 19 chat client styled in Morandi orange, porting and enhancing WebUI webchat capabilities with runtime bilingual switching (EN/ZH i18n), platform abstraction (desktop vs. mobile layouts), desktop shortcuts, OS credential storage, sanitized inline HTML rendering + isolated preview windows, and Android (non-iOS) landscape/tablet support. iOS is not currently a release target.
- **Automation Workflows**: Lightweight workflows triggered by messages (keywords / `@`), pokes, group member join/leave events, or schedules; chains tool calls, LLM processing, and message delivery in a WebUI visual flow editor and can take over the current AI reply when matched. Legacy scheduled tasks migrate automatically on startup. See [docs/automations.md](docs/automations.md).

<details>
<summary><b>Expand to view all remaining Core Features (32 more capabilities)</b></summary>

- **On-Demand Tool Loading (`Tool Search`)**: Set `tool_search_enabled = true` under `[skills]` so the main AI only receives full schemas for core tools, the virtual `tool_search` tool, and previously retrieved tools on the first turn, while remaining capabilities are listed in a compact name catalog and loaded on demand in subsequent turns. Disabled by default; it only reduces tool declarations in model context without altering the local registry, session permissions, or sub-agent private toolsets. See [Tool Search](docs/tool-search.md).
- **Embeddable Python Library**: After `pip install Undefined-bot`, you can directly import `Config`, `AIClient`, `Skills`, cognitive memory, and other components without launching the Bot CLI. See [Python Library API Reference](docs/python-api.md).
- **Skills Hot Reload**: Automatically watches `skills/` and reloads tools and agents immediately upon changes with zero downtime.
- **Local Main Prompt Customization**: Use `[prompt.file_includes]` to inject custom identity, permission, or persona snippets into five stable slots (`p0`, `p1`, `p2`, `p3`, `summary`) without modifying repository prompts. Both include paths and file contents support hot reload, and `config/prompts/*.local.*` files are recommended (protected by Git and build ignore rules). See [Prompt Local File Includes](docs/configuration.md#4112-promptfile_includes-main-prompt-local-file-includes).
- **Undefined Chat Cross-Platform Native App**: `apps/undefined-chat/` provides a standalone Tauri v2 + React 19 chat workbench connecting directly to the Runtime API as the single source of truth for conversations, history, tasks, attachments, and events; desktop adds shortcuts, standalone HTML preview windows, and system keychain integration, while Android provides mobile layouts, lifecycle recovery, streaming attachment uploads, and Keystore-backed secret storage. See [Undefined Chat](docs/undefined-chat.md).
- **Layered Management API + Runtime API**: Configuration, logs, Bot lifecycle control, and management probes live in the Management API, while the main-process Runtime API focuses on runtime probes, read-only memory/profile queries, and WebUI AI Chat. Internal probe statistics cover callable tools, toolsets, agents, auto-processing pipelines, slash commands, and Anthropic Skills. See [docs/management-api.md](docs/management-api.md) and [docs/openapi.md](docs/openapi.md).
- **Multi-Model Pool**: Configure multiple AI models with round-robin, random selection, or explicit user selection, plus concurrent multi-model comparison to pick the best response. See [Multi-Model Docs](docs/multi-model.md).
- **Local Knowledge Base**: Vectorize plain-text files into ChromaDB so the AI can perform keyword or semantic search over domain knowledge, with incremental embedding and automatic directory scanning. See [Knowledge Base Docs](docs/knowledge.md).
- **Global Meme Library**: Asynchronously classifies incoming images as memes, generates plain-text descriptions and tags via a two-stage LLM pipeline, supports keyword/semantic/hybrid search, and sends or embeds memes by unified image `uid` or `<attachment uid="..."/>`. See [Meme System Docs](docs/memes.md).
- **Access Control (Group / Private)**: Supports three `access.mode` policies (`off` / `blacklist` / `allowlist`) and separate group/private allowlists and blocklists to prevent unintended triggers or deliveries. See [docs/access-control.md](docs/access-control.md).
- **Queryable Changelog**: Maintains `CHANGELOG.md` at the repository root and provides `/changelog` at runtime to inspect recent versions or a specific version summary.
- **Parallel Tool Execution**: Both the main AI and sub-agents support concurrent `asyncio` tool execution, speeding up multi-file reads, multi-query searches, and batch tasks.
- **Intelligent Agent Matrix**: Built-in specialized agents collaborate to handle complex workflows.
- **Undefined Self-Code Inspection Agent**: Built-in `undefined_self_code_agent` provides read-only inspection of Undefined's own source code, tests, docs, resources, scripts, sample configs, and App implementation details under allowlist constraints—never writes code or runs commands, and stays separated from NagaAgent code analysis.
- **`callable.json` Sharing & Authorization**: Declaratively allow agents to invoke one another or expose specific tools under `skills/tools/` and `skills/toolsets/` via allowlists with fine-grained access control.
- **Auto-Generated Agent Self-Introductions**: Generates `intro.generated.md` (first-person, structured) on startup based on code/config hashes and merges it with `intro.md`, keeping capabilities in sync for accurate agent routing.
- **Request Context Management**: Unified `contextvars`-based request context with automatic UUID tracing, zero race conditions, and strict concurrency isolation.
- **MCP Support**: Connect external tools and data sources via the Model Context Protocol (MCP).
- **Agent-Private MCP**: Attach dedicated MCP configurations to individual agents, loaded on demand per call and hidden from other agents.
- **Anthropic Skills**: Supports Anthropic Agent Skills (`SKILL.md` format) following the open `agentskills.io` standard for domain-knowledge injection.
- **Bilibili Video Extraction & Analysis**: Automatically detects Bilibili links, BV IDs, and mini-program shares, downloads videos, and sends them via QQ merged-forward messages; `bilibili_video` can also return attachment UIDs only for video analysis by `file_analysis_agent`.
- **Optional Music Toolset**: When paired with a self-hosted [lxmusic2api](https://github.com/69gg/lxmusic2api) instance, the main AI can search songs/playlists, browse hot searches and charts, fetch lyrics/covers/comments, match tracks across platforms, and deliver audio attachments. Full tracks flow via short turn-scoped references and expose only high-level `music.*` capabilities without download job internals. See [Usage Guide](docs/usage.md#music-music) and [Configuration](docs/configuration.md#4201-lxmusic2api-music-service).
- **arXiv Paper Extraction, Search & Analysis**: Automatically detects arXiv links/IDs and sends paper summaries and PDFs; `arxiv_paper` can also return PDF attachment UIDs for `file_analysis_agent` text extraction or page-level vision analysis, paired with `arxiv_search` for discovery.
- **GitHub Repository Cards**: Automatically detects GitHub repository URLs or `owner/repo` identifiers, fetches public repository metadata, and renders concise image cards showing avatar, description, stars, forks, issues, contributors, etc. Respects `[github].use_proxy` for both API and avatar fetching, with avatars inlined into the offline renderer.
- **JM Comic Extraction**: Automatically detects `JM` + ID or JM links, downloads all chapters, produces **one AES-256 encrypted PDF per chapter** (sharing a per-run random password) bundled into an **unencrypted ZIP**, and sends a two-node merged-forward message (`Comic Info / Decryption Password`) followed by the ZIP as a standalone file message (files inside QQ merged-forward messages fail to download on clients, whereas standalone file messages succeed and also appear in group files). Passwords are randomly generated per run and never stored in history. Chapters exceeding `[jm].chapter_max_file_size` are skipped individually without aborting the bundle. `jm_book` can also return metadata or unencrypted PDF attachment UIDs for `file_analysis_agent`, and `info_agent` includes `jm_search` (keyword search with author/tag/character/category filters, category browsing, and daily/weekly/monthly rankings). Disabled by default; enable via `[jm].auto_extract_enabled`. See [Configuration](docs/configuration.md#4203-jm-jm-auto-extraction).
- **Auto-Processing Pipelines**: Automatic extractors for Bilibili, arXiv, GitHub, and JM run uniformly under `skills/pipelines`. Slash commands take higher priority (command inputs/outputs are recorded in history); non-command messages run pipeline detection and matched handlers in parallel before AI auto-reply, with results persisted to history and registered as attachment UIDs via the unified sender layer. Large remote attachments exceeding `[attachments].remote_download_max_size_mb` are registered as URL references only to prevent unbounded downloads.
- **Same-Sender Short-Window Message Batching**: Enabled by default. Consecutive messages from the same sender are merged into a single AI turn so the AI sees the entire intent together and decides between independent requests, corrections, or interruptions—eliminating duplicate triggers and conflicting replies (e.g., "draw a cat -> make it a dog"). Optional speculative pre-fire lets the LLM start early during a pause and cancel if a new message arrives before any reply is sent. See [docs/message-batching.md](docs/message-batching.md).
- **Chain-of-Thought (CoT) Support**: Supports reasoning/CoT models to boost complex logical reasoning.
- **High-Concurrency Async Architecture**: Fully `asyncio`-based design with multi-lane request queues and concurrent tool execution.
- **Async-Safe Atomic I/O**: Unified I/O layer backed by a thread pool, cross-platform file locks (`flock` on Linux/macOS, `msvcrt` on Windows), and atomic writes (`os.replace`) so disk writes never corrupt data or block the event loop.
- **Security Defense**: Built-in dedicated security model for real-time prompt-injection and malicious-content detection.
- **OneBot Protocol**: Full OneBot V11 compatibility supporting implementations such as NapCat.

</details>

> **Want to see how all of these capabilities fit together? Read the full system architecture:** 👉 [`ARCHITECTURE.md`](ARCHITECTURE.md)

---

## 📖 Documentation Index

Undefined covers a wide surface area. Below are the most frequently used guides; expand the full index to browse every subsystem doc:

- ⚙️ **[Installation & Deployment Guide](docs/deployment.md)**: Source deployment recommended first, covering source, Docker, and `pip` / `uv tool` workflows.
- 🐳 **[One-Click Docker Deployment (Linux)](docs/docker-deploy.md)**: Recommended alternative to source setup; deploys Undefined + NapCat automatically with optional search and music services.
- 🛠️ **[Configuration & Hot Reload](docs/configuration.md)**: Master `config.toml` from model switching to MCP mounting; see [§2 Library Embedding Configuration](docs/configuration.md#2-library-embedded-configuration) for embedded use.
- 🖥️ **[WebUI User Guide](docs/webui-guide.md)**: Management console overview—config editor, log viewer, cognitive memory manager, meme library, AI chat, and monitoring.
- 💡 **[Usage & Interaction Manual](docs/usage.md)**: Practical conversation examples, multimodal parsing, and admin `/commands`.
- 🧠 **[Cognitive Memory Deep Dive](docs/cognitive-memory.md)**: How the non-blocking background historian turns conversations into vector memories and user profiles.

<details>
<summary><b>Expand to view all remaining Documentation Links (17 more guides)</b></summary>

- 📦 **[Python Library API Reference](docs/python-api.md)**: Root package lazy re-exports, `Config.from_mapping` / `set_config`, public API symbol table, and embedding examples.
- 🧭 **[Management API & Remote Administration](docs/management-api.md)**: Shared management endpoints for WebUI / Apps, authentication, config/logs/Bot control, and bootstrap probes.
- 🔌 **[Model APIs & Compatibility Layer](docs/model-compatibility.md)**: OpenAI Chat Completions, Responses, and Anthropic Messages SDK adapters, CoT / reasoning continuation, and text tool-call fallback parsing.
- 🔎 **[On-Demand Tool Loading (`Tool Search`)](docs/tool-search.md)**: Reduce function schemas sent to the main AI; covers activation, search syntax, request-scoped lifecycle, permission boundaries, and Chat Completions / Responses compatibility.
- 😶 **[Meme System](docs/memes.md)**: Two-stage meme classification pipeline, unified image `uid` delivery, search modes, and inventory management.
- 🔁 **[Automation Workflows](docs/automations.md)**: Visual flows triggered by messages, schedules, or group join/leave events with `@` matching, branching, loops, and variable passing.
- 📝 **[Changelog](CHANGELOG.md)**: Per-version release summaries, also queryable at runtime via `/changelog`.
- 🛡️ **[Access Control](docs/access-control.md)**: Configure group and private allowlists/blocklists with precision.
- 📚 **[Local Knowledge Base](docs/knowledge.md)**: Mount local text assets for personal or enterprise Q&A.
- 🔄 **[Multi-Model Competition](docs/multi-model.md)**: Run multiple heterogeneous models in parallel and select the best response.
- ⌨️ **[Slash Commands](docs/slash-commands.md)**: Reference for all `/*` slash commands and how to build your own.
- 🌐 **[Runtime API & OpenAPI](docs/openapi.md)**: Main-process Runtime API, authentication, probes, memory/profile queries, and runtime integrations.
- 💬 **[WeChat ClawBot / iLink Integration](docs/wechat-ilink.md)**: Logical QQ mapping, `wechat:<QQ>` routing, QR management, isolation, and media capabilities.
- 💬 **[Undefined Chat](docs/undefined-chat.md)**: Native-first WebChat client—Morandi orange design, feature parity table, platform differences (desktop shortcuts/windows, Android lifecycle), Runtime source-of-truth, SSE/JSON fallback, secure storage, attachment uploads, and isolated HTML preview.
- 🏗️ **[Build Guide](docs/build.md)**: Building Python packages, WebUI, cross-platform Apps, Android APKs, and Release workflows.
- 🔧 **[Maintenance Scripts](scripts/README.md)**: Utility scripts such as vector re-embedding after switching embedding models.
- 👨‍💻 **[Developer & Extension Hub](docs/development.md)**: Codebase architecture, module directory tree, creating new Agents, and verification commands.
  - **[Core Skills System](src/Undefined/skills/README.md)**: Deep dive into the Skills architecture, atomic tools, and sub-agents.
  - **[`callable.json` Authorization](docs/callable.md)**: Fine-grained control over inter-agent calls and tool permissions.

</details>

---

[chiliarch Native Channel](docs/chiliarch.md) connects the supervisor as an independent standard chat user with its own memory, profiles, tasks, and shared files. Dependencies ship with the project; pair once to auto-enable and delete the pair file to disable—no config changes or separate daemon required.

<a id="-quick-start"></a>

## ⚡ Quick Start

Source deployment is recommended first. If you want an automated Linux setup of Undefined, NapCat, and optional services, choose One-Click Docker Deployment. Both options give you immediate access to the WebUI and optional standalone client downloads below.

<a id="-quick-start-source-deployment"></a>

### Source Deployment (Recommended)

Install dependencies with `uv` and launch the management console. For initial setup you will also need a QQ protocol backend, model APIs, and account settings—see the [Source Deployment Guide](docs/deployment.md#source-deployment-recommended) for full details.

```bash
# 1. Clone the repository recursively (includes the NagaAgent submodule)
git clone --recursive https://github.com/69gg/Undefined.git

# 2. Enter the directory and install dependencies
cd Undefined
pip install uv # If uv is not yet installed
uv sync            # Automatically provisions a compatible Python interpreter and packages
uv run playwright install  # Install browser runtimes for screenshot/rendering features

# 3. Start the management console (recommended entrypoint)
uv run Undefined-webui
```

After startup, open the WebUI URL printed in your terminal, set an admin password, and fill in your model and QQ configuration. Once validated, start the Bot from the page. All subsequent configuration, log inspection, and Bot start/stop actions can be managed inside the WebUI.

<a id="-one-click-docker-deployment-linux"></a>

### One-Click Docker Deployment (Linux) · [Full Guide](docs/docker-deploy.md)

With Docker Engine, the `docker compose` plugin, Git, and `uv` installed on Linux, run the commands below (see [Prerequisites](docs/docker-deploy.md#1-before-you-begin) if needed). Deploys Undefined + NapCat by default, with other services optional:

```bash
git clone https://github.com/69gg/Undefined.git
cd Undefined
uv run deploy up
```

Once finished, the terminal displays the **Undefined WebUI URL & password and the NapCat login link**. Open the WebUI to configure your model API, bot QQ, and superadmin QQ, scan the QR code in NapCat to log in, and then click "Start Bot" in the WebUI. Bot autostart is disabled by default and Stream file transport is enabled. See [Post-Deployment Setup](docs/docker-deploy.md#3-complete-configuration-and-log-in-to-qq) for details.

Manage the stack later with `uv run deploy status`, `uv run deploy logs`, and `uv run deploy down` (stops containers while preserving data).

### Release Downloads

After deploying Undefined, you can use the WebUI directly in your browser. If you want dedicated desktop or mobile clients, visit [GitHub Releases](https://github.com/69gg/Undefined/releases) and pick the component you need:

| Purpose | Download Component |
| --- | --- |
| Remotely manage an instance, edit config, view logs, start/stop Bot | **Undefined Console**: choose `Undefined-Console-*` |
| Dedicated native chat interface | **Undefined Chat**: choose `Undefined-Chat-*` |

Choose the installer matching your device under the selected component:

| Platform | Installer / Package |
| --- | --- |
| Windows x64 | `*-windows-x64-setup.exe`; `*-windows-x64.msi` for enterprise/batch deployment |
| macOS | `*-macos-arm64.dmg` for Apple Silicon, `*-macos-x64.dmg` for Intel |
| Linux | `*.deb` for Debian / Ubuntu, `*.AppImage` for other distributions |
| Android | Usually `*-android-arm64-v8a-release.apk`; `armeabi-v7a` for legacy 32-bit devices, `x86_64` or `x86` for emulators |

After installation, Console connects to your instance's Management API and Chat connects to its Runtime API using that instance's URL and credentials. **Both clients require a running Undefined instance; deploying the Bot itself does not require downloading either client.**

For offline Python installation or cached artifacts, download `undefined_bot-*.whl` or `undefined_bot-*.tar.gz`; see [pip / uv tool Deployment](docs/deployment.md#pipuv-tool-deployment-quick-try).

---

## Using as a Python Library

Beyond the Bot CLI, Undefined can be embedded into scripts, tests, or other services to reuse the **Skills registry**, **cognitive memory**, **knowledge base**, and **`AIClient`** runtime (isolated from the CLI startup chain).

```bash
pip install Undefined-bot   # For source development: uv sync
```

```python
import asyncio

# Root package lazy re-exports: shares the same runtime components as the CLI
from Undefined import AgentRegistry, Config, ToolRegistry, set_config

# Build config in memory; no config.toml needed for tests or embedded usage
cfg = Config.from_mapping(
    {
        "onebot": {"ws_url": "ws://127.0.0.1:3001"},
        "models": {
            "chat": {"api_url": "https://api.example/v1", "api_key": "sk-xxx", "model_name": "gpt-4o-mini"},
            "vision": {"api_url": "https://api.example/v1", "api_key": "sk-xxx", "model_name": "gpt-4o-mini"},
            "agent": {"api_url": "https://api.example/v1", "api_key": "sk-xxx", "model_name": "gpt-4o-mini"},
        },
    },
    strict=False,
)
set_config(cfg)  # Opt-in global singleton injection; never called by the CLI startup chain

# Auto-scan skills/: tools + toolsets (end / group.* / cognitive.* …)
tools = ToolRegistry()
# Auto-scan skills/agents/: web_agent, undefined_self_code_agent, code_delivery_agent …
agents = AgentRegistry()

async def main() -> None:
    # Execute an atomic tool directly without starting OneBot
    lunar_time = await tools.execute(
        "get_current_time",
        {"format": "text", "include_lunar": True},
        context={},
    )
    print(lunar_time)
    print(len(tools.get_schema()), "tools,", len(agents.get_schema()), "agents")

asyncio.run(main())
```

- [Python Library API Reference](docs/python-api.md) — Root package symbol table, stable subpackage paths, and `AIClient` / `CognitiveService` embedding examples
- [Configuration — Library Embedding](docs/configuration.md#2-library-embedded-configuration) — `from_mapping` / `Config.builder`
- [Developer & Extension Hub](docs/development.md) — Module layout and verification commands

---

## Risk Notice & Disclaimer

1. **Account Risk & Ban Disclaimer (Including QQ Accounts)**  
   This project relies on third-party protocol backends (such as NapCat / Lagrange.Core) to connect to messaging platforms. Any losses resulting from account risk controls, feature restrictions, temporary freezes, or permanent bans are solely borne by the deployer.

2. **Sensitive Data Handling Risk**  
   Do not use this project to actively collect, store, export, or distribute sensitive information. Deployers bear full responsibility for compliance penalties and consequential damages caused by improper configuration or unlawful data handling.

3. **Compliance Responsibility**  
   Deployers must ensure that their deployment and operation comply with applicable local laws and regulations, platform terms of service, and group rules. Project maintainers assume no joint liability for user actions or consequences.

## License & Acknowledgments

This project is open-sourced under the [MIT License](LICENSE).

Thanks to the author and community of the **NagaAgent** submodule for their support and inspiration: [NagaAgent - A simple yet powerful agent framework.](https://github.com/Xxiii8322766509/NagaAgent)!

And thank you to all the community members who sparked ideas throughout development!

<div align="center">
  <strong>⭐ If this project helps you, please consider giving us a Star!</strong>
</div>
