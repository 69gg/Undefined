<p align="center">
  <a href="callable.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="callable.zh-CN.md">简体中文</a></sub>
</p>

# `callable.json` Configuration Guide

By placing a `callable.json` file inside a skill directory, you can expose tools or Agents to other Agents via an allowlist, enabling cross-Agent collaboration and tool reuse.

## Supported Locations

| Location | Effect |
|------|------|
| `skills/agents/{agent_name}/callable.json` | Allows other Agents to invoke this Agent via the `call_{agent_name}` tool |
| `skills/tools/{tool_name}/callable.json` | Exposes this main tool to Agents based on the allowlist |
| `skills/toolsets/{category}/{tool_name}/callable.json` | Exposes this toolset tool to Agents based on the allowlist, registered as `{category}.{tool_name}` |

When `callable.json` does not exist, the tool/Agent is visible only to the main AI (default behavior).

## Configuration Format

```json
{
    "enabled": true,
    "allowed_callers": ["*"]
}
```

| Field | Type | Description |
|------|------|------|
| `enabled` | boolean | Whether sharing is enabled |
| `allowed_callers` | array | List of Agent names allowed to call this target; `["*"]` allows all Agents; `[]` denies all |

## Inter-Agent Calls

Make an Agent callable by other Agents:

```
skills/agents/web_agent/callable.json
```

```json
{
    "enabled": true,
    "allowed_callers": ["*"]
}
```

Once registered, other Agents receive a `call_web_agent` tool whose parameter schema matches `web_agent`'s `config.json`.

Restrict calls to specific Agents only:

```json
{
    "enabled": true,
    "allowed_callers": ["code_delivery_agent", "info_agent"]
}
```

### Tool Naming

`{agent_name}` → registered as `call_{agent_name}`

### Call Flow

```
Caller Agent → call_{target} → Permission Check → ai_client.agent_registry.execute_agent() → Return Result
```

- **Self-call protection**: An Agent does not register itself as a callable tool
- **Context isolation**: Each call runs in an isolated context, with conversation history saved per Agent
- **Iteration limit**: Constrained by `max_iterations` (default `1000`) to prevent infinite recursion

## Sharing Main Tools (`tools/`)

Make tools under `skills/tools/` visible to Agents without duplicating tool directories under each Agent:

```
skills/tools/send_message/callable.json
```

```json
{
    "enabled": true,
    "allowed_callers": ["*"]
}
```

- If a tool with the same name exists in the Agent's local `tools/` directory, the local tool takes precedence and the shared tool is skipped.

## Sharing Toolsets (`toolsets/`)

Make tools under `skills/toolsets/` visible to Agents.

**Single tool**: Place `callable.json` inside the tool directory:

```
skills/toolsets/render/render_html/callable.json
```

**Entire category**: Place `callable.json` inside the category directory (parent overrides child, applying to all tools in the directory):

```
skills/toolsets/render/callable.json
```

```json
{
    "enabled": true,
    "allowed_callers": ["*"]
}
```

Registered under the name `{category}.{tool_name}` (e.g., `render.render_html`). If both category-level and tool-level configs exist, the category-level config takes precedence.

- If a tool with the same name exists in the Agent's local `tools/` directory, the local tool takes precedence.

## Access Control

Permission checks are performed at runtime:

1. The system retrieves the caller name from `context["agent_name"]`
2. It checks whether the caller is in the target's `allowed_callers`
3. If not in the list, it returns a permission error and logs a warning

The main AI (non-Agent context) always sees all tools and is not restricted by `allowed_callers`.

## Logs

```
[AgentToolRegistry] 注册可调用 agent: call_web_agent，允许调用方: 所有 agent
[AgentToolRegistry] 注册共享主工具: send_message，允许调用方: 所有 agent
[AgentCall] code_delivery_agent 调用 web_agent，参数: {'prompt': '...'}
[AgentCall] web_agent 尝试调用 info_agent，但未被授权
```

## Implementation Locations

- `src/Undefined/skills/agents/agent_tool_registry.py` — `AgentToolRegistry`
  - `_scan_callable_agents()`: Scans callable Agents
  - `_scan_callable_main_tools()`: Scans shareable `tools/` and `toolsets/`
  - `_create_agent_call_handler()`: Agent invocation handler (with permission checks)
  - `_create_main_tool_proxy_handler()`: Tool proxy handler (with permission checks)
