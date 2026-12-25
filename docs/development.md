<p align="center">
  <a href="development.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="development.zh-CN.md">简体中文</a></sub>
</p>

# Extensions and Development

Undefined welcomes developer contributions and secondary development!

Because the core architecture uses a dedicated Skills system, an OneBot protocol adapter layer, and a multi-queue concurrency model, this document provides comprehensive extension guidance and development standards.

## Core Directory Structure

The main source code lives under `src/Undefined/`:

```text
src/Undefined/
├── changelog.py   # Shared layer for CHANGELOG.md parsing and version queries
├── ai/            # AI runtime core
│   ├── client/    # AIClient composition: setup / queue / ask_loop
│   ├── llm/       # ModelRequester, streaming, thinking, sanitize
│   ├── prompts/   # PromptBuilder, system_context, file includes, and cognitive snippets
│   └── multimodal/# Multimodal detection, parsing, and analysis
├── attachments/   # Attachment registration, rendering, scope isolation; remote.py validates outbound targets and pins download IPs
├── arxiv/         # arXiv paper parsing, metadata fetching, PDF download and sending
├── bilibili/      # Bilibili video stream parsing, chunked download, async send; opus parsing and merged-forward delivery
├── cognitive/     # Cognitive memory system (service/ facade + historian/ background worker)
│   ├── historian/ # worker.py stage execution; scheduling.py persistent progress and per-entity readiness selection
│   └── job_queue.py # Ordered file queue, stage requeue, checkpoints, and legacy job recovery (shared with memes)
├── config/        # Configuration system (access_policy.py + parsers/ incl. group_models.py + load_sections/ + loader shim)
├── handlers/      # OneBot message routing (message_flow / poke / repeat / auto_extract)
├── jm/            # JM (18comic) ID parsing, keyword search, chapter PDF download/merge, and zip packaging
├── onebot/        # OneBot WebSocket client
├── weixin/        # WeChat iLink: service account lifecycle, store credentials/mappings, audio voice prep, transport delivery status adapter
├── channels/      # Generic logical session executor reusing chat history, AI, end, and cognitive pipelines
├── chiliarch/     # Native channel: service auto start/stop & routing by pair file, store persistent association, mailbox file adapter, pair native pairing
├── skills/        # Core skills plugin directory (holds all tools and agents)
│   ├── tools/           # Atomic base tools (standalone capability units such as file I/O, network requests, etc.)
│   ├── toolsets/        # Aggregated toolsets (grouped tool collections)
│   │   └── cognitive/   # Proactively exposed cognitive memory tools (search_events, get_profile, etc.)
│   │                   # chiliarch/call provides cross-platform native collaboration tools (dependencies injected via context)
│   ├── agents/          # Agents (including runner/ generic loop subpackage)
│   ├── commands/        # Centralized slash-command system (implements platform commands like /help, /stats, /admin)
│   ├── pipelines/     # Auto-extraction pipelines (bilibili / bilibili_opus / arxiv / github / jm, etc.)
│   └── anthropic_skills/# External Skills integrated via Anthropic protocol (compatible with SKILL.md format)
├── api/           # Management API + Runtime API
│   ├── routes/    # Route submodules (chat, tools, naga/, system, memes, memory, cognitive, health, chiliarch)
│   ├── app.py     # Main aiohttp service entrypoint (thin wrapper delegating to routes/)
│   └── _openapi.py # OpenAPI schema generation
├── memes/         # Meme library (service + ingest/ + search/ + store + vector_store)
├── services/      # Core runtime services
│   ├── coordinator/     # Single AICoordinator implementation (group / private / batch / background-task mixins)
│   ├── commands/          # Command registry, metadata, and catalog (catalog / registry / context)
│   ├── message_batcher/   # Short-window same-sender batching
│   ├── command.py         # Command dispatcher (slash command parsing, permissions, and rate limiting)
│   ├── message_polish.py  # Outbound message persona polishing
│   ├── queue_manager.py   # Station-train queue
│   ├── reply_judge.py     # Dual reply judging for ordinary group messages
│   ├── security.py        # Injection detection and rate limiting
│   ├── silent_memory.py   # Silent memory extraction when skipping a reply
│   └── standalone_agent_runtime.py # Shared XML batch context and read-only tool loop for standalone agents
├── utils/         # Shared utility helpers (__init__.py aggregates io/paths/resources; io.py async atomic I/O, history.py, coerce.py type coercion)
├── deploy/        # Containerized one-click deployment (`uv run deploy`, not part of runtime):
│   │              #   catalog.py single source of truth for services/ports/defaults, generate.py compose and config rendering,
│   │              #   config_patch.py minimal diff writes and backups for config.toml, state.py deploy/ runtime dir and STATE.json,
│   │              #   images.py upstream images and pins, nagaagent.py submodule and toggle, docker_cli.py sole external process boundary,
│   │              #   runner.py up/down/status/logs, cli.py flags and wizard, commands.py subcommand dispatch, templates/ template assets
└── py.typed       # PEP 561 type marker (packaged into wheel via pyproject force-include)
```

## Development Guides

- **Adding New Agents & Tools**: Refer to the detailed in-repo guide [src/Undefined/skills/README.md](../src/Undefined/skills/README.md) to learn how to write new capability units, register tools, and package a specialized Agent.
- **Agents Development Guide**: [agents/README.md](../src/Undefined/skills/agents/README.md)
- **Tools Development Guide**: [tools/README.md](../src/Undefined/skills/tools/README.md)
- **Toolsets Development Guide**: [toolsets/README.md](../src/Undefined/skills/toolsets/README.md)
- **Commands Development Guide**: [Detailed Slash Command Development Guide](slash-commands.md)

When Runtime API and WebUI store shared objects such as context in an aiohttp `Application`, use module-level `web.AppKey` constants and reuse them across all reads and writes to preserve type safety and avoid `NotAppKeyWarning`. The Runtime API application construction regression test treats that warning as an error.

When an ordinary group-chat lane exceeds 10 items, only the latest 2 outer requests that have not yet departed are kept; `queued_llm_call` sub-requests and retries for already-started AI calls always keep their original relative order. Caller cancellation and timeouts still block subsequent model execution via shared cancellation state, so queue trimming must never drop internal waiters.

### CHANGELOG Maintenance Convention

- `CHANGELOG.md` at the repository root is the single source of truth for official version history.
- `src/Undefined/changelog.py` parses and validates this document, shared by the `/changelog` command and `changelog_query` tool.
- When adding or adjusting version entries, do not edit only tag annotations; update `CHANGELOG.md` in sync so runtime queries, repository docs, and GitHub Release notes remain consistent.
- The release pipeline verifies that the build version, tag version, and latest version in `CHANGELOG.md` match, and generates Release notes from the latest changelog entry.

### `callable.json` Shared Authorization Mechanism

During development, how do you grant your Agent access to specific tools, or allow multiple Agents to collaborate and invoke each other?
See [callable.md](callable.md) to learn how maintaining `callable.json` enables:
- Fine-grained tool allowlist permissions.
- Flexible authorization allowing designated Agents to invoke one another.

## Development Self-Check (Linting, Type Checking & Git Hooks)

Before committing code changes, always run the following commands to confirm code quality and catch potential type issues:

```bash
uv run ruff format .
uv run ruff check .
uv run mypy .
uv run pytest tests/
```

If you modified the cross-platform console `apps/undefined-console/` or frontend scripts under `src/Undefined/webui/static/js/`, also run:

```bash
cd apps/undefined-console
npm install
npm run check
```

### Git Hooks

The repository provides maintainable git hooks at:

```text
.githooks/pre-commit
```

> Git has no `pre-tag` hook event; pre-tag version validation is performed by the Release workflow via
> `uv run python scripts/release_notes.py validate --tag <tag>`.

Enable with:

```bash
bash scripts/install_git_hooks.sh
```

Once enabled:

- `pre-commit` runs Python `ruff + mypy`
- When commits include changes to JS / Tauri / WebUI frontend files, it also automatically runs `Biome + TypeScript + cargo fmt/check`

> **Note**: The project strictly enforces type annotation standards—passing `mypy .` is a prerequisite for merging code; changes involving the cross-platform console require `npm run check` to pass.

## Commenting Conventions

During the library refactoring, each track must follow these docstring and inline-comment conventions during split and commenting waves. Goal: improve readability and keep the `fuck-u-code` comment ratio compliant (`<30%`) **without changing runtime behavior**.

### Module Docstrings

Every `.py` file (except shims) must have a **one-line summary** at the top plus an optional paragraph explaining responsibility boundaries:

```python
"""OneBot WebSocket 客户端连接管理。

负责与 NapCat/Lagrange 建立 WS 连接、心跳与事件分发；不处理业务消息逻辑。
"""
```

- Either Chinese or English is acceptable; match the existing style in the same directory.
- Shim files keep only a single line: `# <path>.py — compatibility shim; do not add logic here.`

### Class Docstrings

Public classes (`class X` without a leading `_`) must have a docstring explaining their **responsibility** and **primary collaborators**:

```python
class CognitiveService:
    """认知记忆运行时入口。

    协调向量检索、侧写读写与史官后台任务队列；由 main 进程持有单例。
    """
```

- Internal helper classes (`_Foo`, dataclasses like `SkillStats`, etc.) are encouraged to have a brief one-line description.
- Do not duplicate type signatures (already covered by mypy); focus on "why it exists".

### Public Method / Function Docstrings

Module-level public functions and public class methods (without a leading `_`) must have docstrings; a concise Google style is recommended:

```python
def get_config(strict: bool = True) -> Config:
    """获取全局配置单例。

    Args:
        strict: 为 True 时缺少必填项则抛错；False 时使用默认值填充。

    Returns:
        已加载的 Config 实例。
    """
```

- Public `@property` getters follow the same rule as methods.
- Public async methods follow the same rule; note any business exceptions that may be raised (if applicable).
- Complex algorithms or non-obvious branches: use **inline comments** to explain intent rather than restating the code.

### Inline Comments

- Use only to explain **non-obvious business rules**, compatibility branches, or performance/concurrency considerations.
- Never write redundant comments like "increment i" or "return result".
- Magic numbers must be named constants or have a comment noting their source (config key name / protocol field).

### Unified Template for Skills Handlers

`base_dir` in the skills registry supports both absolute paths and paths relative to the current working directory. Bundled skills resolve their real path first and load under their real `Undefined.skills.*` package name (including Agent private tools), ensuring relative imports in handlers work; external directories continue using isolated synthetic module prefixes.

`skills/tools/**/handler.py`, `skills/toolsets/**/handler.py`, `skills/agents/**/handler.py`, `skills/commands/**/handler.py`, and `skills/pipelines/**/handler.py` uniformly adopt the following in commenting waves:

```python
"""<Human-readable name of the tool / Agent / command / pipeline>.

<One-sentence description of capability boundaries and primary inputs/outputs; optionally list 1–3 behavioral bullets.>

Key config.json fields: <field> — <meaning> (if non-obvious).
"""

from __future__ import annotations

# ... implementation ...


async def execute(args: dict[str, Any], context: dict[str, Any]) -> Any:
    """Execution entrypoint (invoked by Registry).

    Args:
        args: Parsed argument dict from the LLM tool call.
        context: Runtime-injected context (sender, session, registry, etc.).

    Returns:
        Tool result string or structured payload; exceptions are caught and logged by Registry.
    """
```

- **Do not** modify `config.json`, directory structure, or handler signatures during handler commenting waves.
- Private helper functions `_foo` inside handlers may optionally have a one-line docstring; recommended for complex parsing logic.

### Commenting Track Self-Check

Before merging a comment-only PR:

```bash
uv run ruff format .
uv run ruff check .
uv run mypy src/Undefined/<changed-path>/
uv run pytest tests/  # Full suite run by Phase 3 Integrator
```

For public API documentation, see [`docs/python-api.md`](python-api.md).
