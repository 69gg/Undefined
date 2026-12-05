<p align="center">
  <a href="tool-search.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="tool-search.zh-CN.md">简体中文</a></sub>
</p>

# Tool Search On-Demand Tool Loading

Tool Search reduces the number of function schemas carried on each request by the primary AI. The system still retains the complete, executable tool registry locally, but only sends schemas for tools configured as always-loaded plus those already retrieved via search to the model; the remaining tools are injected into the prompt solely as a name catalog.

This feature is disabled by default. When disabled, behavior remains identical to before: the primary AI receives the full list of tools filtered by session permissions.

## Enabling & Configuration

Configure in `config.toml`:

```toml
[skills]
tool_search_enabled = true
tool_search_always_loaded = ["send_message", "end"]
tool_search_max_results = 5
```

| Config Key | Default | Description |
|---|---:|---|
| `tool_search_enabled` | `false` | Enables on-demand schema projection for the primary AI only |
| `tool_search_always_loaded` | `["send_message", "end"]` | Registry tools exposed directly at the start of every primary AI request |
| `tool_search_max_results` | `5` | Maximum number of schemas loaded per search; minimum `1` |

The corresponding environment variables are `TOOL_SEARCH_ENABLED`, `TOOL_SEARCH_ALWAYS_LOADED`, and `TOOL_SEARCH_MAX_RESULTS`; tool lists are comma-separated, e.g. `send_message,end`. Configuration supports hot-reloading, though changes affect only new `ask()` calls and do not mutate snapshots of already-running requests. For the complete configuration table, see [Configuration Guide](configuration.md).

## Workflow

Each primary AI `ask()` call creates an isolated `ToolSearchSession`:

1. Apply current session permission and feature filters first, then build a tool snapshot from the filtered results; unauthorized tools never enter the name catalog or search index.
2. On the first round, send only `tool_search`, tools present in `tool_search_always_loaded`, and schemas of tools not configured to hide or whose prefetch failed.
3. Remaining canonical tool names are written into `<available_deferred_tools>` in deterministic order; the catalog contains no descriptions, parameters, or schemas.
4. Once the model calls `tool_search`, matched schemas are added to the loaded set for this request.
5. Newly loaded tools become callable starting from the next model round. Searching and calling the target tool cannot happen in the same round.

The loaded set only grows within a single `ask()`; a new user request recreates the minimal initial set. Tool registry or MCP hot reloads also take effect only on the next `ask()`.

`tool_search` is purely a schema loader—it performs no business operations on behalf of target tools, nor does it query business data, download files, register attachments, or send messages. `loaded` in its return payload only indicates that the corresponding tools will be callable in the next round; the model must still invoke the target tools in subsequent rounds to fulfill the user's request and must not treat "loaded successfully" as task completion and stop immediately.

When `[easter_egg].agent_call_message_enabled` enables call notifications, the virtual `tool_search` is handled like an ordinary Tool: `tools`, `clean`, and `all` modes send the `"tool_search，我调用你了"` notice, whereas `none` and `agent` modes do not. Loading schemas and actually executing the target tool in the next round are two separate calls, so both emit notices when an applicable mode is active; the `easter_egg_silent` context in `clean` mode still suppresses notices.

## Query Syntax

The virtual tool interface is:

```text
tool_search(query: string, max_results?: integer)
```

Supported query forms:

| Query | Behavior |
|---|---|
| `select:web_agent,info_agent` | Precisely loads multiple tools by canonical name; matches exact spelling in the catalog first, then resolves case-insensitively and deduplicates |
| `group.get_member_info` | Exact full-name match, prioritized over keyword search |
| `member_info` | Dots, underscores, and hyphens in keywords split using the same rules as tool names, matching `group.get_member_info` |
| `member avatar` | Tokenizes by whitespace and searches across tool names, parameter names, tool descriptions, and parameter descriptions |
| `member +user` | `+user` is a required term; candidates lacking it in name, parameter names, or descriptions are excluded up front |

Dots (`.`), underscores (`_`), and hyphens (`-`) in keywords follow the same tokenization rules as the tool-name index—for instance, `search_songs` matches `music.search_songs` without falsely hitting tools that merely mention that name in their descriptions. Results prioritize name hits, followed by parameter names and descriptions, and are stably sorted by descending score then ascending canonical name. `max_results` can only narrow the configured upper bound and cannot expand per-search loading; `select:` is subject to the same cap.

The tool returns fixed JSON fields:

| Field | Description |
|---|---|
| `loaded` | Canonical tool names newly loaded this call that will become visible in the next round |
| `already_loaded` | Matching tools that were already loaded, including `tool_search` itself |
| `not_found` | Names missing from an exact selection, or keyword queries with zero matches |
| `truncated` | Whether total matches exceeded the per-search result cap |
| `total_deferred_tools` | Initial total count of deferred tools for this request, not the remaining count |

The model should prefer `select:` with exact names from the catalog, and always treat the actual tools schemas and names received in the new round as authoritative. Dots in tool names may be encoded into a configured separator when sent to certain model providers; that mapping does not alter local canonical names.

## Boundaries & Compatibility

- Tool Search applies only to the primary AI; sub-agents continue using their own complete, whitelist-filtered private toolsets.
- It does not alter tool registration, execution, aliases, MCP connections, or the Runtime Tool Invoke API—only the schema projection sent to the model.
- Tools with `prefetch_tools_hide = true` are hidden only after prefetch succeeds; if prefetch raises an exception or returns "not found", the current `ask()` does not automatically retry prefetch and continues exposing their schemas to the model so they can be called on demand. When `false`, their schemas are exposed in the first round regardless of prefetch outcome.
- If a real tool named `tool_search` already exists in the full registry, the request logs an error, falls back to exposing all tools, and disables Tool Search prompt rules by omitting `<available_deferred_tools>` so the model never confuses the real tool with the virtual loader.
- When no deferred tools remain after permission filtering, the request uses the full set of available tools directly without keeping a pointless search session.
- Chat Completions and Responses share the same round-by-round ordinary function-tool expansion logic without relying on provider-specific Tool Search protocols.
- When the primary AI compatibly recovers tool calls from plain model text, it still accepts only tool names already exposed in the current round; deferred tools must first be loaded via `tool_search` and wait for the next round—text wrappers cannot bypass schema projection. Supported formats and fallback rules are documented in [Model API & Compatibility Layer](model-compatibility.md#text-tool-call-fallback-parsing).

## Difference from Handler Lazy Importing

These two forms of "lazy loading" operate at different layers:

- Registry lazy importing: Reads `config.json` at startup to build local schemas and imports the corresponding `handler.py` only when a tool is executed for the first time, reducing startup cost.
- Tool Search on-demand projection: Full schemas and executable registry entries already exist in the local registry, while the model initially sees only a small subset of schemas, reducing prompt and request payload size.

Both can be active simultaneously. A Tool Search hit on a tool only makes its schema visible to the model on the next round; only when the tool is actually invoked does the registry import and execute its handler under the existing mechanism.
