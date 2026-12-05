<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# Basic Tools

> 👈 **[Back to Skills Center](../README.md)** | **[Read Detailed Extension Development Guide](../../../../docs/development.md)**

This project uses a modular tool architecture, with all basic tools located under `src/Undefined/skills/tools/`. Each tool is a standalone atomic carrier for a single capability, containing both configuration and execution logic.

## Directory Structure

```text
skills/tools/
├── __init__.py          # Tool registry
├── README.md            # This documentation file
└── tool_name/           # Tool name
    ├── config.json      # Tool definition (OpenAI format)
    ├── callable.json    # Optional: which Agents are allowed to call this main tool
    └── handler.py       # Tool logic implementation
```

`callable.json` is optional:
- Absent: Only the main AI can call the tool (default, safest)
- Present with `enabled=true`: Exposed to Agents according to `allowed_callers`

## How to Add a New Tool

### 1. Create the Tool Directory
Create a new folder under `src/Undefined/skills/tools/`, such as `my_new_tool`.

### 2. Write `config.json`
This file defines the tool's name, description, and parameter schema (following OpenAI function calling format).

```json
{
    "type": "function",
    "function": {
        "name": "my_new_tool",
        "description": "Write the tool functionality description here",
        "parameters": {
            "type": "object",
            "properties": {
                "arg1": {
                    "type": "string",
                    "description": "Description of argument 1"
                }
            },
            "required": ["arg1"]
        }
    }
}
```

### 3. Write `handler.py`
Implement the tool's specific logic. It must contain an async function `execute(args, context)`.

```python
from typing import Any

async def execute(args: dict[str, Any], context: dict[str, Any]) -> str:
    # 1. Get arguments
    val = args.get("arg1")
    
    # 2. Execute logic
    result = f"Processing result: {val}"
    
    # 3. Return string result to the AI
    return result
```

## About the Context Object

The `context` parameter contains the bot's runtime context and callback functions; common keys include:

| Key | Type | Description |
| :--- | :--- | :--- |
| `sender` | `MessageSender` | **Recommended**: Unified message sending interface (automatically records history) |
| `history_manager` | `MessageHistoryManager` | Unified history manager |
| `send_message_callback` | `Callable` | Callback for sending group messages (prefer `sender`) |
| `send_private_message_callback` | `Callable` | Callback for sending private messages (prefer `sender`) |
| `send_image_callback` | `Callable` | Callback for sending images |
| `get_recent_messages_callback` | `Callable` | Callback for fetching historical messages (prefer `history_manager`) |
| `fetch_session_messages_callback` | `Callable` | Fetches current session messages for summarization (`/summary` and `summary_agent`'s `fetch_messages` sub-tool) |
| `memory_storage` | `MemoryStorage` | Memory storage instance |
| `ai_client` | `AIClient` | AI client instance (used for image description, etc.) |
| `base_path` | `Path` | Default base path (typically locked to `code/NagaAgent`) |

## Auto-Discovery

The tool registry (`ToolRegistry`) automatically scans all folders under the directory during initialization. As long as a folder contains both `config.json` and `handler.py`, the tool is automatically loaded and provided to the AI **without manually modifying any import code**.

When an Agent initializes its tool registry (`AgentToolRegistry`), the system also scans `skills/tools/*/callable.json`:
- Injects main tools into that Agent's tool list via the allowlist
- If a tool with the same name exists in the Agent's local `tools/`, **local takes precedence** and the shared main tool is skipped

Example (open to all Agents):

```json
{
    "enabled": true,
    "allowed_callers": ["*"]
}
```

Example (open only to selected Agents):

```json
{
    "enabled": true,
    "allowed_callers": ["web_agent", "info_agent"]
}
```

## Runtime Characteristics

- **Lazy Load**: `handler.py` is imported only upon first invocation, reducing startup time.
- **Timeout & cancellation**: A single execution defaults to a 480s timeout (`ToolRegistry` does not override `timeout_seconds`); timeouts return a notice and record statistics.
- **Structured logging**: Consistently outputs fields such as `event=execute` and `status=success/timeout/error` for easy searching and statistics.
- **Hot reload**: Automatically reloads when tool changes are detected (enabled by default).

Hot reload can be controlled via environment variables:

(It can also be configured in the `[skills]` section of `config.toml`; environment variables are used for overrides or temporary debugging.)

- `SKILLS_HOT_RELOAD`: `true/false`, default `true`
- `SKILLS_HOT_RELOAD_INTERVAL`: Scan interval, default `2.0` seconds
- `SKILLS_HOT_RELOAD_DEBOUNCE`: Debounce duration, default `0.5` seconds

## Development Tips

1. **Return strings**: The return value of a tool must be a string. For complex data, convert it to a JSON string or formatted text.
2. **Error handling**: Use `try...except` inside `handler.py` to catch exceptions and return friendly error messages so the AI can understand what happened and attempt recovery.
3. **Security restrictions**: When performing file operations, always validate that paths stay within `base_path` to prevent path traversal attacks.
