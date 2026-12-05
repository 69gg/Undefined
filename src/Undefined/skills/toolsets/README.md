<p align="center">
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="README.zh-CN.md">简体中文</a></sub>
</p>

# Toolsets

> 👈 **[Back to Skills Center](../README.md)** | **[Read Detailed Extension Development Guide](../../../../docs/development.md)**

Toolsets organize related tools by functional category for grouped management and consistent structured naming.

## Directory Structure

```
toolsets/
├── attachments/             # Attachment UID and URL mutual lookup
├── automation/              # Condition-driven automation
│   ├── list/ get/ create/ update/ delete/ set_enabled/
├── cognitive/               # Cognitive memory retrieval (get_profile / search_events / search_profiles)
├── commands/                # Slash command lookup (text matching, no RAG)
│   ├── search/              # Search all commands by name/alias/description/docs
│   └── get/                 # Fetch a single command's permissions, rate limit, usage, and README
├── contacts/                # Friend and group list queries (query_friends / query_groups)
├── group/                   # Group info and member capabilities (get_member_info / get_avatar, etc.)
├── group_analysis/          # In-depth group chat analysis
├── mcp/                     # MCP toolset integration
├── memes/                   # Meme toolset
│   ├── search_memes/        # Meme search
│   └── send_meme_by_uid/    # Send meme by uid
├── memory/                  # Long-term memory
├── messages/                # Message sending
├── music/                   # lxmusic2api high-level music capabilities (10 tools, see list below)
├── notices/                 # Notice sending
└── render/                  # Rendering toolset
    ├── render_html/         # HTML rendering
    ├── render_latex/        # LaTeX rendering
    └── render_markdown/     # Markdown rendering
```

## Naming Conventions

- **Directory structure**: `toolsets/{category}/{tool_name}/`
- **Registered name**: `{category}.{tool_name}`
- **Examples**:
  - `toolsets/render/render_html/` → registered as `render.render_html`
  - `toolsets/automation/create/` → registered as `automation.create`

## Exposing to Agents (`callable.json`)

By default, toolset tools are visible only to the main AI. They can be exposed to Agents via an allowlist in `callable.json`:

**Single tool** (placed inside the tool directory):

```
toolsets/{category}/{tool_name}/callable.json
```

**Entire category** (placed inside the category directory; parent overrides child):

```
toolsets/{category}/callable.json
```

```json
{
    "enabled": true,
    "allowed_callers": ["*"]
}
```

The registered name is `{category}.{tool_name}`. When both category-level and tool-level files exist, category-level takes precedence. See [docs/callable.md](../../../../docs/callable.md) for details.

## Adding a New Tool

1. Create a new directory under the corresponding category directory
2. Add `config.json` (tool definition using OpenAI function calling format)
3. Add `handler.py` (execution logic; must define `async def execute(args, context)`)
4. Automatically discovered and registered by `ToolRegistry`

## Runtime Characteristics

- **Lazy loading**: `handler.py` is imported only on first invocation.
- **Timeout & cancellation**: A single execution defaults to a 480-second timeout (`ToolSetRegistry` does not override `timeout_seconds`); timeouts return a notice and record statistics.
- **Structured logging**: Consistently outputs fields such as `event=execute` and `status=success/timeout/error`.
- **Hot reload**: Automatically reloads when changes under `toolsets/` are detected.

Hot-reload parameters can be configured in the `[skills]` section of `config.toml`; environment variables with matching names are also supported as overrides.

## Example: Adding a New Tool

### 1. Create the Directory

```bash
mkdir -p toolsets/my_category/my_new_tool
```

### 2. Create `config.json`

```json
{
    "type": "function",
    "function": {
        "name": "my_new_tool",
        "description": "Tool description",
        "parameters": {
            "type": "object",
            "properties": {
                "param1": {
                    "type": "string",
                    "description": "Parameter description"
                }
            },
            "required": ["param1"]
        }
    }
}
```

### 3. Create `handler.py`

```python
from typing import Any
import logging

logger = logging.getLogger(__name__)

async def execute(args: dict[str, Any], context: dict[str, Any]) -> str:
    """Execute tool logic"""
    param1 = args.get("param1")

    # Get callback function from context
    send_message_callback = context.get("send_message_callback")

    # Execute your logic
    result = f"Processing result: {param1}"

    return result
```

## Context Parameters

The `context` dictionary contains the following available parameters:

- `send_message_callback`: Callback function for sending messages
- `send_image_callback`: Callback function for sending images
- `db`: Database connection
- Other custom context values

## Built-in Toolsets

### Render

- `render.render_html`: Renders HTML into a regular image or a single long image of specified width
- `render.render_latex`: Renders LaTeX into an image; common formulas render locally, while complex content falls back to MathJax + Playwright
- `render.render_markdown`: Renders Markdown into a regular image or a single long image of specified width

### Memes

- `memes.search_memes`: Supports `keyword` / `semantic` / `hybrid` search modes
- `memes.send_meme_by_uid`: Sends a standalone meme message by unified image `uid`

### Automation (Condition-Driven Automation)

- `automation.list` / `automation.get` / `automation.create` / `automation.update` / `automation.delete` / `automation.set_enabled`
- Shorthand commands support `channels`, `mentions`, `text`, and `pass_text`; full graphs pass `nodes` + `edges`

### Messages

- `messages.send_message`: Sends text, images, or regular file attachments
- `messages.send_voice`: Explicitly sends an audio attachment UID accessible to the current session as voice; QQ uses `CQ:record`, and WeChat uses native iLink voice

### Music

The Music toolset integrates with a separately deployed [lxmusic2api](https://github.com/69gg/lxmusic2api). Once `[lxmusic2api].base_url` and `api_key` are configured, the main AI gains high-level capabilities including song/playlist search, trending searches, playlist and chart browsing, lyrics, covers, comments, cross-platform matching, and audio attachments.

- `music.search_songs` / `music.search_playlists` / `music.get_hot_search`
- `music.browse_playlists` / `music.browse_rankings`
- `music.get_lyrics` / `music.get_cover` / `music.get_comments`
- `music.find_song_matches` / `music.get_audio`

This category has no `callable.json`, so it is visible only to the main AI by default; low-level download task or job-management tools (such as `music.download_jobs`, `music.create_download`) are not registered. Searches, playlist details, chart details, and match results store full `Track` objects in a `MusicTrackReferenceStore` shared across the current AI task, returning only streamlined candidates and a `track_ref` to the model; subsequent music tools restore the original `Track` via the reference.

`track_ref` works across tool rounds and `tool_search` within the same `ask()` invocation, is released when the task finishes, and is neither persisted to disk nor shared across user messages. Public tool schemas include only `track_ref`; when `track_ref` is omitted, the execution layer temporarily supports the legacy full `track` parameter for existing code and canary callers, though this is not a public model-facing contract. When both are present, `track_ref` takes precedence.

Neither music search nor audio retrieval sends messages automatically. When a user explicitly asks for audio, the main AI flexibly chooses the standard original version and its highest available quality based on song title, artist, album, version tags, and `qualities` in search results, rather than fixing the first entry, platform, or quality; when the user states specific requirements, those take precedence, and follow-up questions are asked only when there are no results or the original/target version cannot be reliably identified. Once selected, `track_ref` is passed to `music.get_audio` to register the attachment; for regular audio, the returned `<attachment uid="..."/>` is passed verbatim to `messages.send_message`, and only when the user explicitly requests native voice is the returned `uid` passed to `messages.send_voice`.

Attachments registered by `music.get_audio` carry `semantic_kind="music"` and a song description intended solely for history context. The description preserves title, artist/author, album, duration, final platform and quality, format, size, and fallback info without being automatically displayed to the user on send; pure attachments, mixed image/text, cross-session files, and native voice paths all write this metadata into target session history. Final resolution details are provided by newer lxmusic2api stream response headers, safely falling back to "selected platform / requested quality" when older servers omit those headers.

### Group Analysis

- `group_analysis.member_structure`: Computes member structure facts
- `group_analysis.message_mix`: Computes message composition facts
- `group_analysis.member_activity`: Distinguishes recent speakers, history-window message counts, and hybrid indicator rankings; see [group_analysis/README.md](group_analysis/README.md) for statistical semantics
- `group_analysis.rank_members`: Ranks group members across multiple dimensions
- `group_analysis.filter_members`: Filters group members by conditions
- `group_analysis.inactive_risk`: Detects inactivity risks such as long-term lurkers or silent new members
- `group_analysis.activity_trend`: Analyzes group activity trends
- `group_analysis.level_distribution`: Computes group member level distribution
- `group_analysis.member_messages`: Analyzes message activity for a specified member
- `group_analysis.join_statistics`: Computes group member join trends
- `group_analysis.new_member_activity`: Analyzes activity changes of new members
