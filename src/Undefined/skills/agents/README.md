<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="" /></a>
</p>

# Agents Directory

> 👈 **[Back to Skills Center](../README.md)** | **[Read Detailed Extension Development Guide](../../../../docs/development.md)**

The Agents directory houses highly autonomous, LLM-driven processors for complex tasks. Each agent can reason independently and iteratively invoke the atomic tools assigned to it to achieve its final goal.

## Agent Structure

Each agent is a directory containing:

```
agent_name/
├── intro.md          # Capability description for the main AI
├── intro.generated.md# Auto-generated supplementary description (optional)
├── prompt.md         # Agent system prompt (loaded from file)
├── config.json       # Agent definition (OpenAI function calling format)
├── handler.py        # Agent execution logic
└── tools/            # Agent-specific sub-tools directory
    ├── tool1/
    ├── tool2/
    └── __init__.py
```

Currently built-in Agents: `web_agent`, `file_analysis_agent`, `naga_code_analysis_agent`, `undefined_self_code_agent`, `info_agent`, `entertainment_agent`, `summary_agent`, `code_delivery_agent`.

## Model Configuration

Agents default to `[models.agent]` in `config.toml`; environment variables with matching names remain supported as compatibility overrides (for temporary debugging or file-less setups).

Recommended configuration in `config.toml`:

```toml
[models.agent]
api_url = "https://api.openai.com/v1"
api_key = "..."
model_name = "gpt-4o-mini"
max_tokens = 4096
api_mode = "openai.chat_completions"
reasoning_enabled = false
reasoning_effort = "medium"
thinking_param_enabled = true
thinking_enabled = false
thinking_budget_tokens = 0
thinking_tool_call_compat = true
reasoning_content_replay = true
responses_tool_choice_compat = false
responses_force_stateless_replay = false
```

Notes:
- When `api_mode = "openai.chat_completions"`, `thinking` (commonly used by compatible endpoints) is automatically sent only when both `thinking_enabled` and `thinking_param_enabled` are enabled; `reasoning_enabled` independently sends top-level `reasoning_effort`. An explicit `thinking` passed by the caller is unaffected by `thinking_param_enabled`. Replay supports `reasoning_content`, OpenRouter `reasoning_details`, signatures, and encrypted fields.
- When `api_mode = "openai.responses"`, multi-turn tool calls default to `previous_response_id + function_call_output`; full `output` items replay is used only when `responses_force_stateless_replay=true`. Tool results are correlated using `call_id`, and `function_call.id` preserves only valid `fc_*` IDs returned by the model.
- When `api_mode = "anthropic.messages"`, the official `AsyncAnthropic` Messages SDK is used, converting system prompts, images, tools, and tool results; `max_tokens` must be a positive integer, `thinking_include_budget=false` uses adaptive thinking, and manual budgets must be at least 1024 and smaller than the current `max_tokens`.
- `reasoning_effort` accepts custom values: `adaptive` is sent verbatim, and all other values are passed through verbatim; exact field placement is determined automatically by `api_mode`, eliminating any need for style settings.
- `reasoning_content_replay` defaults to `true`, preferring to replay all native reasoning structures verbatim in historical order; setting it to `false` filters out plaintext, summary, signature, and encrypted reasoning materials.
- `thinking_tool_call_compat` defaults to `true`, retaining readable `reasoning_content` in local history for logging and legacy history fallback.

Compatible environment variables (override `config.toml`):

```env
AGENT_MODEL_API_URL=
AGENT_MODEL_API_KEY=
AGENT_MODEL_NAME=
AGENT_MODEL_MAX_TOKENS=4096
AGENT_MODEL_API_MODE=openai.chat_completions
AGENT_MODEL_REASONING_ENABLED=false
AGENT_MODEL_REASONING_EFFORT=medium
AGENT_MODEL_REASONING_CONTENT_REPLAY=true
AGENT_MODEL_THINKING_PARAM_ENABLED=true
AGENT_MODEL_THINKING_ENABLED=false
AGENT_MODEL_THINKING_BUDGET_TOKENS=0
AGENT_MODEL_THINKING_TOOL_CALL_COMPAT=true
```

## Intro Auto-Generation (Recommended)

At startup, the system hashes each agent's code; if changes are detected, supplementary descriptions are written to `intro.generated.md`, which is merged with `intro.md` at load time.

Prompt template location: `res/prompts/agent_self_intro.txt` (bundled in the wheel; read from the package at runtime and overridable by a local file at the same path).

Recommended configuration in `config.toml`:

```toml
[skills]
intro_autogen_enabled = true
intro_autogen_queue_interval = 1.0
intro_autogen_max_tokens = 700
intro_hash_path = ".cache/agent_intro_hashes.json"
```

Compatible environment variables (override `config.toml`):

```env
AGENT_INTRO_AUTOGEN_ENABLED=true
AGENT_INTRO_AUTOGEN_QUEUE_INTERVAL=1.0
AGENT_INTRO_AUTOGEN_MAX_TOKENS=700
AGENT_INTRO_HASH_PATH=.cache/agent_intro_hashes.json
```

| Config Key (`config.toml` / env) | Description | Default |
|---------|------|-------|
| `skills.intro_autogen_enabled` / `AGENT_INTRO_AUTOGEN_ENABLED` | Enable auto-generation on startup | true |
| `skills.intro_autogen_queue_interval` / `AGENT_INTRO_AUTOGEN_QUEUE_INTERVAL` | Queue dispatch interval (seconds; `<=0` dispatches immediately on arrival) | 1.0 |
| `skills.intro_autogen_max_tokens` / `AGENT_INTRO_AUTOGEN_MAX_TOKENS` | Max generation tokens | 700 |
| `skills.intro_hash_path` / `AGENT_INTRO_HASH_PATH` | Hash cache path | .cache/agent_intro_hashes.json |

## Core Files

### intro.md
Agent capability description for the main AI, including:
- Overview of the agent's functionality
- List of supported capabilities
- Boundaries and applicable scope
- Input preferences and caveats

**This is the core description seen by the main AI.** The system automatically merges the contents of `intro.md` and `intro.generated.md` and passes them as the agent's `description` to the AI.

Example:
```markdown
# XXX Assistant

## Role
One-sentence overview

## Strengths
- Capability 1
- Capability 2

## Boundaries
- Out-of-scope scenarios
```

### intro.generated.md
Auto-generated supplementary description file — **do not edit manually**. The system detects code changes at startup and automatically overwrites this file.

### prompt.md
Internal system prompt for the Agent, **loaded from file**, guiding the Agent on how to select and use tools.

File location: `skills/agents/{agent_name}/prompt.md`

Example:
```markdown
You are an XXX assistant...

## Your Tasks
1. Understand user requirements
2. Select appropriate tools
3. Return results
```

### config.json
OpenAI function calling definition for the Agent.

**Note**: The `description` field is optional and filling it manually is discouraged. The system automatically reads `intro.md` + `intro.generated.md` and passes it to the AI as `description`.

Existing `description` fields in configs are kept only for backward compatibility and will be phased out in the future.

```json
{
    "type": "function",
    "function": {
        "name": "agent_name",
        "description": "Agent description (optional; automatically overridden from intro.md)",
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "User request description"
                }
            },
            "required": ["prompt"]
        }
    }
}
```

### handler.py
Execution logic for the Agent, responsible for:
1. Loading the system prompt from `prompt.md`
2. Calling the model using `[models.agent]` from `config.toml` (or `AGENT_MODEL_*` overrides)
3. Invoking sub-tools via `AgentToolRegistry`
4. Returning results to the main AI

## Runtime Characteristics

- **Validate on load**: Agent `handler.py` is imported during registration; import failures (such as relative import errors or missing dependencies) record `load_error` and exclude the agent from the schema so the main AI is never shown an unavailable agent.
- **Timeout & cancellation**: Agent calls have **timeout disabled** (`AgentRegistry` explicitly passes `timeout_seconds=0`), leaving imperative timeout protection to callers; timeout/cancellation semantics are still tracked in statistics.
- **Structured logging**: Consistently outputs fields such as `event=execute` and `status=success/timeout/error`.
- **Hot reload**: Automatically reloads the Agent registry when changes under `skills/agents/` are detected.

## Best Practices: Unified Requests & Context

To simplify Agent development and keep token statistics consistent, all Agents should follow these best practices:

### 1. Use `ai_client.submit_queued_llm_call`
Do not call APIs directly with `httpx`; instead use `ai_client.submit_queued_llm_call` provided in `context`. It automatically:
- Records token usage into system statistics.
- Performs silent retries only for the current LLM request.
- Controls request formatting.

### 2. Implement Temporary Context
During single-message processing, the system maintains a temporary conversation log for each Agent. You can fetch `agent_history` from `context` and inject it into the messages list to improve Agent continuity.

### Example Code (handler.py)

```python
async def execute(args: Dict[str, Any], context: Dict[str, Any]) -> str:
    user_prompt = args.get("prompt", "")
    ai_client = context.get("ai_client")
    agent_config = ai_client.agent_config
    
    # 1. Load prompt and temporary history
    system_prompt = await _load_prompt()
    agent_history = context.get("agent_history", []) # Fetch temporary history

    # 2. Build message sequence
    messages = [{"role": "system", "content": system_prompt}]
    if agent_history:
        messages.extend(agent_history) # Inject history
    messages.append({"role": "user", "content": user_prompt})

    # 3. Request model via unified interface
    result = await ai_client.submit_queued_llm_call(
        model_config=agent_config,
        messages=messages,
        call_type="agent:your_agent_name",
        tools=tools, # If tool definitions exist
    )
    
    # Extract content
    content = result.get("choices", [{}])[0].get("message", {}).get("content") or ""
    return content
```

> [!NOTE]
> `agent_history` is valid only for the processing lifecycle of the current QQ message and is discarded afterward, preventing long-term memory pollution.

## Adding a New Agent

### 1. Create the Agent Directory
```bash
mkdir -p skills/agents/my_agent/tools
```

### 2. Create Required Files
- `intro.md` - Agent capability description
- `prompt.md` - Agent system prompt
- `config.json` - Agent definition
- `handler.py` - Agent execution logic

### 3. Add Sub-Tools
Move a tool directory into `tools/`:
```bash
mv skills/tools/my_tool skills/agents/my_agent/tools/
```
or add new tools.

### 4. Auto-Discovery
After restarting, `AgentRegistry` automatically discovers and loads the new Agent.

## Auto-Discovery

`AgentRegistry` automatically discovers and loads all Agents under `skills/agents/`.
Sub-tools inside each Agent are automatically discovered by `AgentToolRegistry`.

## Built-in Agents

### web_agent (Web Search Assistant)
- **Capabilities**: Web search, webpage reading, source verification, and up-to-date information retrieval.
- **Suitable for**: Searching news/announcements/docs, summarizing specific URLs, comparing multiple sources, and verifying time-sensitive questions.
- **Not suitable for**: Structured queries like weather, gold price, trending topics, Whois, Bilibili, or arXiv search; user attachments or file parsing.
- **Sub-tools**: `ai_search`, `deepseek_search`, `firecrawl_search`, `web_search`, `crawl_webpage`.
- **Search priority**: Guided by `[search].priority` injected into the prompt; disabled search tools are hidden from `web_agent`'s tool list. When `[search].deepseek_fetch_enabled` is enabled, `crawl_webpage` routes between DeepSeek Fetch and crawl4ai per `[search].fetch_priority` with automatic fallback.
- **`ai_search` parameters**: Uses `search_request`; describe the full search requirement in natural language rather than passing keywords alone.

### file_analysis_agent (File Analysis Assistant)
- **Capabilities**: Analyzes user-provided attachments, internal UIDs, URLs, legacy `file_id`s, arXiv paper IDs, Bilibili video IDs, or JM comic IDs to extract file content.
- **Suitable for**: Parsing PDF/Word/Excel/PPT/text/code/archives, multimodal recognition of images/audio/video, arXiv paper PDF analysis, and Bilibili video content analysis.
- **Not suitable for**: Open-ended searches without a file source, questions requiring web research, executing files, or security auditing.
- **Sub-tools**: `download_file`, `detect_file_type`, `read_text_file`, `extract_pdf`, `describe_pdf_page`, `extract_docx`, `extract_xlsx`, `extract_pptx`, `extract_archive`, `analyze_code`, `analyze_multimodal`, `cleanup_temp`; can also call shared main tools `arxiv_paper(output_mode=uid)`, `bilibili_video(output_mode=uid)`, `bilibili_opus(output_mode=uid)`, `douyin_video(output_mode=uid)`, and `jm_book(output_mode=uid)` to obtain attachment UIDs for analysis (image/text posts return `pic_xxx`, JM outputs unencrypted PDFs).

### naga_code_analysis_agent (NagaAgent Code Analysis Assistant)
- **Capabilities**: Read-only analysis of the NagaAgent project's structure, source code, configuration, build, deployment, and implementation details.
- **Suitable for**: Tracing NagaAgent module implementations, directory structure, config keys, error clues, and in-project docs.
- **Not suitable for**: Undefined's own source code, user-uploaded files, writing or modifying code, executing verification commands, or external web search.
- **Sub-tools**: `read_file`, `list_directory`, `glob`, `search_file_content`, `read_naga_intro`.

### undefined_self_code_agent (Undefined Self-Code Inspection Assistant)
- **Capabilities**: Read-only inspection of the current Undefined repository's source code, tests, docs, resources, scripts, config examples, and App implementations.
- **Suitable for**: Explaining Undefined's own implementation, locating modules, checking config examples, and viewing test coverage.
- **Access scope**: `src/`, `scripts/`, `tests/`, `res/`, `docs/`, `apps/`, `README.md`, `CHANGELOG.md`, `ARCHITECTURE.md`, `config.toml.example`.
- **Not suitable for**: Writing code, modifying files, running commands, verifying packaging, the NagaAgent submodule, or parsing user-uploaded files.
- **Sub-tools**: `read_file`, `list_directory`, `glob`, `search_file_content`.

### info_agent (Information Query Assistant)
- **Capabilities**: Calls structured tools to fulfill information queries with explicit parameters.
- **Suitable for**: Weather, gold prices, trending lists, historical events, Whois, network diagnostics, speed tests, encoding/hashing, Bilibili, QQ level queries, arXiv search, and JM comic search.
- **Not suitable for**: Open-ended web search, webpage reading, source verification, file parsing, or long-form research.
- **Sub-tools**: `weather_query`, `gold_price`, `baiduhot`, `weibohot`, `douyinhot`, `history`, `whois`, `net_check`, `speed`, `tcping`, `base64`, `hash`, `bilibili_search`, `bilibili_user_info`, `qq_level_query`, `arxiv_search`, `jm_search`.

### entertainment_agent (Entertainment Assistant)
- **Capabilities**: Lighthearted interaction, fun content, and casual creation.
- **Suitable for**: AI drawing, reference-image generation, horoscopes, fun divination, random content, Minecraft skin/avatar rendering, novel search, and meme or reaction image needs.
- **Not suitable for**: Serious professional advice, fact-checking, news/research search, or file content parsing.
- **Sub-tools**: `ai_draw_one`, `horoscope`, `minecraft_skin`, `renjian`, `wenchang_dijun`.

### summary_agent (Message Summarization Assistant)
- **Capabilities**: Fetches chat logs by message count or time range and produces objective summaries.
- **Suitable for**: Summarizing the last N messages, discussions over a past period, conclusions on a specific topic, action items, participant contributions, and shared links/resources.
- **Not suitable for**: Real-time monitoring, emotional judgment, future predictions, or speculation beyond chat records; the `/summary` and `/sum` slash commands connect the command layer directly to the summary model.
- **Sub-tools**: `fetch_messages`.

### code_delivery_agent (Code Delivery Assistant)
- **Capabilities**: Implements coding requirements into deliverable files or projects.
- **Suitable for**: Single-file script/config/doc delivery, multi-file project creation, modification, debugging, testing, and packaging starting from an empty directory or Git repository.
- **Not suitable for**: Read-only source explanations, parsing user-uploaded files, or pure information research.
- **Sub-tools**: `init_docker`, `read`, `write`, `copy`, `delete`, `tree`, `glob`, `grep`, `diff`, `run_bash_command`, `todo`, `end`.
