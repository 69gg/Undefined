<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# Skills Architecture

> 👈 **[Back to Project Home](../../../README.md)** | **[Read Detailed Extension Development Guide](../../../docs/development.md)**

The skills directory contains basic tools (`tools`), intelligent agents (`agents`), toolsets (`toolsets`), and Anthropic Skills (`anthropic_skills`). It forms the foundation of all core capabilities for the Undefined bot.

When skill hot reload deletes or renames a tool, in-flight calls continue using the original handler and statistics object to completion, preserving success results, exceptions, and cancellation semantics; subsequent calls use the reloaded skill list.

## Directory Structure

```
skills/
├── pipelines/        # Auto-processing pipelines, parallel detection/processing after slash commands and before AI
│   ├── __init__.py
│   ├── registry.py
│   ├── models.py
│   ├── context.py
│   ├── bilibili/
│   ├── bilibili_opus/
│   ├── douyin/
│   ├── arxiv/
│   ├── github/
│   └── jm/
│
├── tools/          # Basic small tools exposed directly to the AI
│   ├── __init__.py
│   ├── end/
│   ├── get_current_time/
│   ├── get_picture/
│   ├── python_interpreter/
│   └── ...
│
├── agents/         # Intelligent agents encapsulating complex tasks
│   ├── __init__.py
│   ├── web_agent/
│   │   ├── tools/
│   │   ├── config.json
│   │   ├── handler.py
│   │   ├── prompt.md
│   │   └── intro.md
│   ├── file_analysis_agent/
│   ├── naga_code_analysis_agent/
│   ├── info_agent/
│   ├── entertainment_agent/
│   └── code_delivery_agent/
│
├── toolsets/       # Toolsets organized by functional category
│   ├── __init__.py
│   ├── music/      # lxmusic2api high-level music tools (main AI only)
│   ├── render/     # Rendering toolset
│   │   ├── render_html/
│   │   ├── render_latex/
│   │   └── render_markdown/
│   └── automation/  # Condition-driven automation
│       ├── list/ get/ create/ update/ delete/ set_enabled/
│
├── commands/       # Platform-level slash commands, dynamically loaded as plugins
│   ├── __init__.py
│   ├── help/
│   ├── stats/
│   ├── admin/
│   └── ...
│
└── anthropic_skills/  # Anthropic Skills (SKILL.md format)
    ├── __init__.py
    ├── loader.py
    └── <skill-name>/
        ├── SKILL.md       # Required: YAML frontmatter + Markdown body
        ├── references/    # Optional: reference documents
        ├── scripts/       # Optional: script files
        └── assets/        # Optional: asset files
```

## Comparison of Tools, Agents, Toolsets, and Anthropic Skills

### Auto-Processing Pipelines

- **Role**: Automatic preprocessing before messages enter the AI, such as Bilibili, arXiv, and GitHub link extraction; slash commands take higher priority and skip pipelines when matched.
- **Invocation**: Automatically invoked by `MessageHandler`; not exposed for active AI invocation.
- **Naming**: `pipelines/<name>/`, where `name` in `config.json` must match the detection result.
- **Directory structure**: `pipelines/{pipeline_name}/config.json + handler.py`.
- **Execution**: All pipelines detect in parallel for a single non-command message, and all matched results are processed in parallel; output messages are written to history through the unified sending layer and local media/file attachments are automatically registered before entering AI auto-reply.
- **Hot reload**: Follows `[skills]` settings `hot_reload`, `hot_reload_interval`, and `hot_reload_debounce`.
- **Examples**: `bilibili`, `bilibili_opus`, `douyin`, `arxiv`, `github`, `jm`

### Basic Tools

- **Role**: Single-function atomic operations.
- **Invocation**: Registered in the main AI's full tool pool; when Tool Search is enabled, schemas other than always-loaded items are retrieved on demand by the main AI.
- **Agent visibility**: Visible only to the main AI by default; can be exposed to Agents via an allowlist in `skills/tools/{tool_name}/callable.json`.
- **Naming**: Simple names (such as `end`, `get_current_time`); capabilities with business prefixes such as sending messages live in toolsets (such as `messages.send_message`).
- **Use cases**: General, frequently used simple operations.
- **Examples**: `end`, `get_current_time`, `get_picture`, `python_interpreter`

### Toolsets

- **Role**: Groups of related tools organized by functional category.
- **Invocation**: Registered in the main AI's full tool pool; schemas are retrieved on demand when Tool Search is enabled.
- **Agent visibility**: Visible only to the main AI by default; can be exposed to Agents via an allowlist in `skills/toolsets/{category}/{tool_name}/callable.json`.
- **Naming**: `{category}.{tool_name}` (such as `render.render_html`, `automation.create`).
- **Directory structure**: `toolsets/{category}/{tool_name}/`.
- **Use cases**: Functionally related tools requiring grouped management.
- **Examples**: `render.render_html`, `automation.create`, `render.render_markdown`

### Agents

- **Role**: AI Agents encapsulating complex tasks.
- **Invocation**: Registered in the main AI's full tool pool and can internally invoke multiple sub-tools; when Tool Search is enabled for the main AI, their schemas are also loaded on demand.
- **Naming**: Agent name (such as `web_agent`, `file_analysis_agent`).
- **Parameters**: Uniformly uses the `prompt` parameter, parsed internally by the Agent.
- **Use cases**: Complex scenarios, domain-specific tasks, multi-step reasoning.
- **Features**: Supports automatic discovery and registration of sub-tools.
- **Examples**: `web_agent`, `file_analysis_agent`, `naga_code_analysis_agent`

### Anthropic Skills

- **Role**: Domain knowledge/instruction injection following the [agentskills.io](https://agentskills.io) open standard.
- **Invocation**: Registered as a `skills-_-<name>` function tool; returns full instruction content when invoked by the AI.
- **Naming**: Internal `skills.<name>`, registered as `skills-_-<name>` (delimiter comes from `[tools].dot_delimiter` in TOML; the `Config` attribute is `tools_dot_delimiter`).
- **Directory structure**: `anthropic_skills/<skill-name>/SKILL.md` or `agents/<agent>/anthropic_skills/<skill-name>/`.
- **Use cases**: Providing domain expertise, workflow guidance, and best practices.
- **Features**: Progressive disclosure (metadata always injected, full content fetched on demand) and hot reload; when Tool Search is enabled, the corresponding function schema may also need to be searched first.
- **Examples**: `pdf-processing`, `code-review`, `data-analysis`

## Runtime Mechanics (Important)

- **Registry handler import & validation**: Reads `config.json` at startup to build schemas and immediately imports each `handler.py`; skills that fail to import record `load_error`, log errors, and are excluded from external schemas so the main AI never sees uncallable skills.
- **Handler module name matches real package path**: Bundled skill handlers are imported as `Undefined.skills.<...>.handler`, so `handler.py` can use same-directory relative imports (`from .helper import ...`); regular `import` and registry loading yield the exact same module object. Module names are anchored to the real package root `Undefined/skills` regardless of which directory level the registry uses as `base_dir` — Agent private tools (`agents/<agent>/tools/<tool>/handler.py`) are likewise `Undefined.skills.agents.<agent>.tools.<tool>.handler`, never degenerating into a nonexistent `Undefined.skills.tools.<tool>`.
- **On-demand model schema projection**: Setting `skills.tool_search_enabled` (`tool_search_enabled` under `[skills]`) lets the main AI see only always-loaded tools and the `tool_search` schema on the first turn, listing other tools as a name directory; retrieved tools become callable starting on the next model turn. This only reduces model context usage without unloading the registry or pre-importing handlers; sub-agents do not use this projection.
- **Structured logging + statistics**: Consistently outputs structured fields such as `event=execute` and `status=success/timeout/error`, while recording execution duration and success/failure counts.
- **Timeout & cancellation**: Tool / toolset execution defaults to a 480-second timeout (Agent calls have timeout disabled); timeouts return a notice and record statistics.
- **Hot reload**: Automatically scans the `skills/` directory and reloads when changes to `config.json` or `handler.py` are detected.

For Tool Search configuration, query syntax, request-level lifecycle, and permission boundaries, see [Tool Search On-Demand Tool Loading](../../../docs/tool-search.md).

## Selection Guide

| Feature | Auto-Processing Pipelines | Basic Tools | Toolsets | Agents | Platform Commands | Anthropic Skills |
|---------|---------------------------|-------------|----------|--------|-------------------|------------------|
| Complexity | Medium | Low | Medium | High | Medium (independent execution logic) | Low (pure prompts) |
| Invocation tier | Auto-invoked during message preprocessing | Direct call | Direct call | Indirect call | Executed directly by chat interceptor | Direct call (tool) |
| Internal tools | None | None | None | May contain multiple sub-tools | None | None (knowledge injection) |
| Use cases | Automatic link/content extraction | General atomic operations | Functionally grouped tools | Complex domain tasks | Basic system management & control | Domain knowledge / guidance |
| Format | config.json + handler.py | config.json + handler.py | config.json + handler.py | config.json + handler.py + prompt.md | config.json + handler.py | SKILL.md |

## Adding New Skills

### Adding an Auto-Processing Pipeline

1. Create a new directory under `skills/pipelines/`
2. Add `config.json` containing `name`, `description`, `order`, and `enabled`
3. Add `handler.py`, which must define `async def detect(context)` and `async def process(detection, context)`
4. Automatically discovered and registered by `PipelineRegistry`, with hot reload support

For details, see the [Auto-Processing Pipelines Development Guide](../../../docs/pipelines.md).

### Adding a Basic Tool

1. Create a new directory under `skills/tools/`
2. Add `config.json` (tool definition in OpenAI function calling format)
3. Add `handler.py` (execution logic; must define `async def execute(args, context)`)
4. Automatically discovered and registered by `ToolRegistry`

### Adding a Toolset

1. Create a category directory under `skills/toolsets/` (e.g. `my_category/`)
2. Create a tool directory under the category directory (e.g. `my_tool/`)
3. Add `config.json` (tool definition)
4. Add `handler.py` (execution logic)
5. Automatically discovered and registered by `ToolRegistry` as `my_category.my_tool`
6. (Optional) Add `callable.json` to expose the tool to Agents via allowlist

For details, see [toolsets/README.md](./toolsets/README.md).

### Adding an Agent

1. Create a new directory under `skills/agents/`
2. Add `intro.md` (capability description shown to the main AI)
3. (Optional) Generate `intro.generated.md` (auto-supplemented description, optionally generated at startup)
4. Add `prompt.md` (Agent system prompt)
5. Add `config.json` (Agent definition)
6. Add `handler.py` (Agent execution logic)
7. Add sub-tools in the `tools/` subdirectory (optional)
8. Automatically discovered and registered by `AgentRegistry`

### Adding Anthropic Skills

**Global Skills (available to all AIs):**

1. Create a new directory under `skills/anthropic_skills/` (e.g. `pdf-processing/`)
2. Add a `SKILL.md` file with YAML frontmatter and a Markdown body
3. The directory name should match the `name` field
4. Automatically discovered by `AnthropicSkillRegistry` and registered as `skills-_-<name>`

**Agent-Private Skills (available only to that Agent):**

1. Create a skill directory under `skills/agents/<agent_name>/anthropic_skills/`
2. Add a `SKILL.md` file
3. Automatically discovered and loaded during Agent execution; the tool is visible only to that Agent

### Adding Platform Slash Commands

For details, see the [Top-Level Slash Commands Guide](../../../docs/slash-commands.md).
1. Create a new directory under `skills/commands/`
2. Add `config.json` (defines command prefix, priority, and permission restrictions)
3. Add `handler.py` (execution logic handling and replying to direct user commands)
4. Automatically discovered and registered by `CommandRegistry`

**`SKILL.md` format example:**

```yaml
---
name: pdf-processing
description: Extract text and tables from PDF files and fill forms. Use when the user mentions PDFs, forms, or document extraction.
---

# PDF Processing Guide

## Text Extraction

Using pdfplumber:

```python
import pdfplumber

with pdfplumber.open("file.pdf") as pdf:
    text = pdf.pages[0].extract_text()
```

## Table Extraction

```python
tables = pdf.pages[0].extract_tables()
```

## Best Practices

1. Use paginated loading when processing large files
2. Check whether tables exist before extracting tables
3. Chinese PDFs may require specifying an encoding
```

**Specification requirements:**

| Field | Required | Constraints |
|-------|----------|-------------|
| `name` | Yes | Lowercase letters/digits/hyphens, max 64 chars, cannot start or end with a hyphen |
| `description` | Yes | Max 1024 chars; should state **what it does** and **when to use it** |
| Markdown body | No | Detailed instructions/knowledge content, recommended < 5000 chars |

## Best Practices & Portability Guide

To ensure portability of the skills directory (`skills/`) (e.g. moving it directly to another project), follow these guidelines:

1.  **Dependency boundary (hard rule)**:
    -   `handler.py` may only depend on: the Python standard library, third-party packages (e.g., `httpx`, `pillow`), internal `skills/` modules (`Undefined.skills.*` or same-directory relative imports), and dependencies injected via `context`.
    -   Directly `import`ing repository modules outside `skills/` (such as `Undefined.services.*`, `Undefined.utils.*`, `Undefined.config`) is **not allowed**; place helpers shared across skills inside skills-internal modules like [`src/Undefined/skills/shared.py`](shared.py).
    -   This rule is mechanically enforced by `tests/test_skills_import_boundary.py`: adding any out-of-bounds import immediately fails the test. Legacy out-of-bounds imports are recorded in that test's baseline and should be removed during refactoring (ratchet only shrinks, never grows).

2.  **Obtain request information from execution context** (recommended):
    -   At runtime, `group_id`, `user_id`, `request_id`, etc. are placed into `context`; handlers should read them directly instead of importing internal repository context modules.
    -   If process-level request isolation is truly needed (reading the current request across concurrent coroutines), use the client/service object passed through `context` rather than introducing global state.

    ```python
    async def execute(args, context):
        # Prefer args (explicitly specified by user), otherwise fall back to execution context
        group_id = args.get("group_id") or context.get("group_id")
        user_id = args.get("user_id") or context.get("user_id")
        request_id = context.get("request_id", "-")

        if not group_id:
            return "Unable to determine group ID"

        # Operate using group_id...
    ```

3.  **Inject external dependencies via Context**:
    -   If you need functionality from an external project (such as database connections or special rendering functions), pass it through the `context` parameter.
    -   The host application (`handlers/` or `ai/` runtime) is responsible for placing these dependencies into `context` at call time.

    ```python
    # Wrong approach
    from MyProject.utils import heavy_function
    
    async def execute(args, context):
        await heavy_function()
    
    # Correct approach
    async def execute(args, context):
        heavy_func = context.get("heavy_function")
        if not heavy_func:
            return "Dependency not injected"
        await heavy_func()
    ```

4.  **Legacy fallback reading order** (use only when necessary):
    -   Historical handlers may read values from multiple places; the recommended priority order is: `args` > `context` > legacy fields (deprecated).

    ```python
    async def execute(args, context):
        group_id = args.get("group_id") or context.get("group_id")
    ```

5.  **Unified loading mechanism**:
    -   All tools and Agents are automatically loaded by the unified loader (supporting lazy loading and hot reload).
    -   Keep the directory structure (`config.json` + `handler.py`) consistent.

6.  **Async-safe I/O**:
-   Avoid blocking disk I/O in `handler.py` (heavy `open()` calls / reading or writing large files / frequent flushing). If synchronous I/O is unavoidable, offload it from the event loop using `asyncio.to_thread`.
-   Do not introduce platform-specific lock implementations (such as `fcntl`); when reading/writing JSON or appending lines in this repository, reuse `src/Undefined/utils/io.py` (cross-platform locking + atomic writes).
