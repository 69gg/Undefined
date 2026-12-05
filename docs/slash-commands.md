<p align="center">
  <a href="slash-commands.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="slash-commands.zh-CN.md">简体中文</a></sub>
</p>

# Command System and Slash Commands

Undefined provides a powerful Slash Commands system. Administrators can use simple prefixed commands (such as `/help`) in group or private chats to quickly manage Bot status, query statistics, or assign permissions.

This document is divided into two parts—a **Usage Guide** and a **Custom Development Guide**—to help you master the command system.

---

## 👨‍💻 Part 1: Detailed Slash Commands Usage Guide

### Permissions and Invocation Rules

- All administrative slash commands require the sender to have Admin or Superadmin permissions (configured in `config.local.json` or dynamically added via `/admin add`).
- Regular users attempting to run such commands will receive an insufficient-permission notice.
- In private chats, only commands that explicitly declare `"allow_in_private": true` in `config.json` can be executed directly; unavailable commands will prompt that private chat usage is currently not supported.

### Built-in Commands List and Detailed Usage

#### 1. Basic Help and Status Queries
- **/help [command]**
  - **Description**:
    - Without arguments, renders a quick-reference cheat sheet of all available commands as an image by default.
    - With a command name, renders standardized help for that command as an image by default (command metadata + content of the `README.md` inside the command's directory).
    - The `README.md` in the command directory is rendered as Markdown into the image rather than displayed as raw source text.
  - **Parameters**:

    | Parameter | Required | Description |
    |------|----------|------|
    | `command` | Optional | Target command name, with or without leading `/`, e.g., `stats` or `/stats` |
    | `-t` | Optional | Sends plain-text help directly without image rendering |

  - **Examples**:
    ```
    /help
    /help -t
    /help stats
    /help /faq
    /help stats -t
    ```

- **/copyright**
  - **Description**: Views project copyright information, open-source license, and risk disclaimer.
  - **Aliases**: `/license`, `/about`, `/disclaimer`
  - **Parameters**: None
  - **Examples**:
    ```
    /copyright
    /license
    ```

- **/version**
  - **Description**: Views the current Undefined version number and the latest release change title.
  - **Aliases**: `/v`
  - **Parameters**: None
  - **Examples**:
    ```
    /version
    /v
    ```

- **/changelog [list [count] | show <version> | latest]**
  - **Description**:
    - Views the version history maintained in the repository's `CHANGELOG.md`.
    - Without arguments, lists the latest 8 versions by default, showing only version numbers and titles to avoid flooding the chat.
    - `show`/`latest` displays the title, summary, and bullet points for a single version.
  - **Parameters**:

    | Parameter | Required | Description |
    |------|----------|------|
    | `list` | Optional | Lists multiple recent versions; omitting defaults to `/changelog` |
    | `count` | Optional | Number of versions returned in `list` mode, default 8, max 20 |
    | `show` | Optional | Views details of a specified version |
    | `version` | Required for `show` | Target version number, supports `v3.2.6` or `3.2.6` |
    | `latest` | Optional | Directly views details of the latest version |

  - **Output**:
    - `list`: A compact list of version numbers + titles, prompting users to run `/changelog show <version>` for details.
    - `show` / `latest`: Version title, summary, and bulleted change items.
  - **Edge Cases**:
    - A `list` count exceeding 20 is automatically capped at 20.
    - Returns a clear error message if the version does not exist, parameter format is invalid, or `CHANGELOG.md` is malformed.
  - **Examples**:
    ```
    /changelog
    /changelog list 12
    /changelog show v3.2.6
    /changelog show 3.2.6
    /changelog latest
    ```

#### 2. Message Summarization and Profile Inspection

- **/profile [group] [-f|-r|-t] [target_ID]**
  - **Description**: Views the cognitive profile of a user or group chat. Profiles are automatically generated and updated by the system based on chat history.
  - **Aliases**: `/me`, `/p`
  - **Parameters**:

    | Parameter | Required | Description |
    |------|----------|------|
    | `group` / `g` | Optional | Views the group chat profile (available in group chats only) |
    | `-f` / `--forward` | Optional | Outputs in merged-forward mode |
    | `-r` / `--render` | Optional | Renders and sends as an image (default) |
    | `-t` / `--text` | Optional | Sends directly as a text message |
    | `<QQ_ID>` | Optional | 🔒 Superadmin only: views the profile of a specified user |
    | `g <group_ID>` | Optional | 🔒 Superadmin only: views the profile of a specified group chat |

  - **Behavior**:
    - **Private Chat**: Views your own user profile; the `group` parameter is not supported.
    - **Group Chat**: Without arguments, views your own user profile; with `group` / `g`, views the current group chat's profile.
    - **Superadmin Target**: Superadmins can pass a QQ ID or group ID to view any user/group profile; non-superadmins receive a permission denied prompt.
    - **Output Mode**: Renders as an image by default; `-f` sends as merged forward; `-t` sends as direct text.
    - **Image Structure**: No longer uses a type/ID/updated top bar; renders a YAML key-value table first (showing body length), followed by a standalone evaluation block, immediately followed by the sharp roast (a candid, sharp-tongued friend-style quip, not a second calm evaluation), and then the body rendered as Markdown. For legacy profiles lacking an evaluation or sharp roast, the corresponding block is omitted.
  - **Rate Limit**: Regular users 60s, Admins 10s, Superadmins unlimited.
  - **Examples**:
    ```
    /profile           → View your own profile (rendered image)
    /p -f              → View your own profile (merged forward)
    /p -t              → View your own profile (plain text)
    /p -r              → View your own profile (explicitly rendered image)
    /me                → Same as above (alias)
    /profile group     → View current group chat profile
    /p g               → Same as above
    /p 123456          → 🔒 Superadmin: view profile of QQ 123456
    /p g 789012        → 🔒 Superadmin: view profile of group 789012
    /p 123456 -r       → 🔒 Superadmin: view specified user profile (rendered image)
    ```

- **/summary [count|time_range] [custom_description]**
  - **Description**: Automatically fetches chat messages within the specified range and sends them directly to the `models.summary` model to generate a summary (bypassing Agents and exposing no tools). Falls back to `models.agent` if `[models.summary]` is not configured.
  - **Difference from `summary_agent`**: The slash command uses `[models.summary]`; when the main AI invokes `summary_agent` in conversation, it always uses `[models.agent]`. The two do not affect each other—see "Message Summary Model Routing" in [configuration.md](configuration.md).
  - **Alias**: `/sum`
  - **Parameters**:

    | Parameter | Required | Description |
    |------|----------|------|
    | `count` | Optional | Pure integer indicating the most recent N messages to summarize (default 50; actual upper limit in `[history].summary_fetch_limit`) |
    | `time_range` | Optional | Formats such as `1h`, `6h`, `1d`, `7d`; mutually exclusive with `count` |
    | `custom_description` | Optional | Focus direction for the summary, e.g., `"technical discussion"` or `"project progress"` |

  - **Rate Limit**: Regular users 120s, Admins 30s, Superadmins unlimited.
  - **Examples**:
    ```
    /summary                       → Summarize the most recent 50 messages
    /summary 100                   → Summarize the most recent 100 messages
    /summary 1d                    → Summarize messages from the past 1 day
    /summary 50 technical          → Summarize the most recent 50 messages focusing on technical topics
    /sum 1d project progress       → Summarize the past 1 day focusing on project progress
    ```

#### 3. Statistics and Analytics Services
- **/stats [time_range] [--ai]**
  - **Description**: Generates Token usage statistics, model consumption rankings, and input/output ratios over a past period, and outputs visual charts. AI analysis is disabled by default and triggered only when `--ai` (or `-a`) is explicitly passed.
  - **Parameters**:

    | Parameter | Required | Description |
    |------|----------|------|
    | `time_range` | Optional | Lookback duration for statistics; defaults to the last 7 days when omitted |
    | `--ai` / `-a` | Optional | Explicitly enables AI intelligent analysis (off by default) |

    **Time Range Formats:**
    - `Nd`: N days, e.g., `7d` = last 7 days, `30d` = last 30 days
    - `Nw`: N weeks, e.g., `2w` = last 14 days
    - `Nm`: N months, e.g., `1m` = last 30 days
    - `N`: Pure integer interpreted directly as days, e.g., `14` = last 14 days

    > **Range Limits**: Minimum is 1 day, maximum is 365 days. Values outside this range are automatically clamped. Unparseable formats fall back to the default of 7 days.

  - **Output**:
    - Default: A merged-forward message containing a line trend chart, model comparison bar chart, input/output pie chart, model breakdown table, and summary. WeChat private chats simulate this delivery using iLink ordered multi-item messages rather than a QQ-style expandable forward card; falls back to at least a plain-text summary if delivery fails.
    - With `--ai`: The system waits for AI analysis before rendering and delivering the chart bundle; the wait timeout is dynamically computed from current queue and model retry settings, and any timeout notice is sent inside the chart bundle.
    - Statistics reading streams records within the target time range and skips archive files whose names indicate they fall outside the window, reducing latency and memory footprint after long uptime.
  - **Examples**:
    ```
    /stats            → Last 7 days
    /stats 30d        → Last 30 days
    /stats 2w         → Last 14 days
    /stats 1m         → Last 30 days
    /stats 14         → Last 14 days
    /stats --ai       → Last 7 days with AI analysis enabled
    /stats 30d --ai   → Last 30 days with AI analysis enabled
    ```

#### 4. Permission Management (Dynamic Admin)
Dynamically manage the administrator list via commands; changes are automatically persisted to `config.local.json` without restarting. Superadmins hold the highest privileges and are statically defined in `core.super_admins` in the configuration file.

- **/admin [ls|add|del] [args]**
  - **Description**: Unified entry point for administrator management, supporting subcommands and automatic inference.
  - **Subcommands**:

    | Subcommand | Usage | Permission | Description |
    |--------|------|------|------|
    | `ls` | `/admin ls` | Admin | Lists all current administrators (Superadmins + dynamic admins) |
    | `add` | `/admin add <QQ_ID\|@user>` | **Superadmin only** | Adds the specified QQ ID as a dynamic admin |
    | `del` | `/admin del <QQ_ID\|@user>` | **Superadmin only** | Removes dynamic admin privileges from the specified QQ ID |

  - **Auto-Inference**: `/admin` with no arguments → list (`ls`).
  - **Edge Cases**:
    - `add`: If the QQ ID is not numeric, returns a format error; if the target is already an admin, returns an already-exists notice.
    - `del`: If the target is a Superadmin, the operation is rejected; if the target is not an admin, returns a "not an admin" notice.
  - **Examples**:
    - `/admin` — View admin list
    - `/admin ls` — Same as above
    - `/admin add 123456789` — Add admin
    - `/admin del @someone` — Remove admin

#### 5. Local Group-Level FAQ System
Used to search and manage frequently asked questions (FAQs). FAQs avoid calling the LLM every time, greatly saving Tokens and speeding up responses.

- **/faq [subcommand] [args]** (alias `/f`)
  - **Description**: Unified entry point for FAQ management, supporting subcommands and automatic inference.
  - **Subcommands**:

    | Subcommand | Usage | Permission | Description |
    |--------|------|------|------|
    | `ls` | `/faq ls` | Public | Lists all FAQ entries in the current group (up to 20 entries) |
    | `view` | `/faq view <ID>` | Public | Views full content of the specified FAQ ID |
    | `search` | `/faq search <keyword>` | Public | Searches FAQs by keyword (up to 10 entries) |
    | `del` | `/faq del <ID>` | Admin | Deletes the specified FAQ ID |

  - **Auto-Inference**: No need to type subcommands explicitly—the system infers intent automatically:
    - `/faq` with no arguments → list (`ls`)
    - Argument matching ID format (e.g., `20241205-001`) → view (`view`)
    - Non-ID argument (e.g., `login`) → search (`search`)
    - Explicit subcommands take precedence and are never overridden by inference
  - **Examples**:
    - `/faq` — List all FAQs
    - `/faq 20241205-001` — View FAQ (auto-inferred as `view`)
    - `/faq login` — Search FAQs (auto-inferred as `search`)
    - `/faq del 20241205-001` — Delete FAQ (Admin required)

#### 6. Troubleshooting and Feedback
- **/feedback [add|view|del] [content_or_ID]** (alias `/fb`)
  - **Description**: Public feedback board supporting submission and viewing in both group and private chats; Superadmins can view complete audit information and delete feedback.
  - **Subcommands**:

    | Subcommand | Usage | Permission | Description |
    |--------|------|------|------|
    | `add` | `/feedback add <content>` | Public | Submits a feedback entry |
    | `view` | `/feedback view [ID]` | Public | Without ID, lists the latest 20 entries; with ID, views entry details |
    | `del` | `/feedback del <ID>` | **Superadmin only** | Deletes the specified feedback entry |

  - **Auto-Inference**:
    - `/fb` with no arguments → view feedback list (`view`)
    - Argument matching ID format (e.g., `20260509-1000`) → view that feedback (`view`)
    - Any other text → submit feedback (`add`)
    - Explicit subcommands take precedence and are never overridden by inference
  - **Visibility Scope**:
    - Regular user lists and details show only feedback IDs and public content, hiding metadata such as submitter QQ, group ID, private chat user ID, and creation timestamp.
    - Superadmin lists and details display complete audit information.
    - Feedback is saved to `data/feedback/feedback.json` with IDs formatted as `YYYYMMDD-N`, incrementing from 1 within the same day with no 999 cap.
  - **Examples**:
    - `/fb` — View the latest 20 feedback entries
    - `/fb Please add a quiet night mode` — Submit feedback
    - `/fb 20260509-1` — View specified feedback
    - `/feedback del 20260509-1` — Delete feedback (Superadmin required)

- **/bugfix \<QQ_ID_1\> [QQ_ID_2...] \<start_time\> \<end_time\>**
  - **Description**: Fetches messages from specified users within a given time range from group history (including text and OCR descriptions of images), passes them to the AI to analyze and generate a Bug Fix report, and automatically saves the result to the FAQ knowledge base.
  - **Parameters**:

    | Parameter | Required | Description |
    |------|----------|------|
    | `QQ_ID_1 [QQ_ID_2...]` | Required | One or more target user QQ IDs (digits only, space-separated) |
    | `start_time` | Required | Strictly formatted as `YYYY/MM/DD/HH:MM`, e.g., `2024/12/01/09:00` |
    | `end_time` | Required | Same format as above, or `now` for up to the current moment |

  - **Edge Cases**:
    - Returns usage instructions when fewer than 3 total arguments are given.
    - Returns corresponding format error messages if QQ ID or timestamp parsing fails.
    - Returns "No matching conversation records found" when no records exist in the specified range.
    - Fetches up to 2500 historical messages per invocation.
  - **Examples**:
    ```
    /bugfix 123456 2024/12/01/09:00 now
    /bugfix 111111 222222 2024/12/01/09:00 2024/12/01/18:00
    ```

#### 7. Naga Integration Management

> **⚠️ This feature is intended for advanced integration with NagaAgent and is not recommended for general users.** Requires simultaneously enabling `[api].enabled`, `[features].nagaagent_mode_enabled`, and `[naga].enabled` in `config.toml`.

- **/naga \<subcommand\> [args]**
  - **Description**: NagaAgent binding management. Currently retains only two subcommands for initiating binding and unbinding.
  - **Prerequisites**: `api.enabled = true`, `features.nagaagent_mode_enabled = true`, and `naga.enabled = true`.

  **Subcommands List**:

  | Subcommand | Permission | Scope | Description |
  |--------|------|--------|------|
  | `bind <naga_id>` | Public | Group chat only (subject to session policy) | Submits a binding request in a group permitted by the current Naga session policy, generates a `bind_uuid`, and sends it to Naga to await callback confirmation |
  | `unbind <naga_id>` | Superadmin | Group / Private chat (subject to session policy) | Revokes the current binding and notifies the remote endpoint on a best-effort basis to sync unbinding |

  **Permission Model**: The `bind` subcommand configures `permission: public` + `allow_in_private: false` (group chat only), and `unbind` configures `permission: superadmin` (Superadmin only), both declared under `subcommands` in `config.json` and automatically checked by the dispatcher. Also constrained by `[naga].mode` session policy.

  - **Examples**:
    ```text
    /naga bind alice           ← Initiate binding in a policy-allowed group
    /naga unbind alice         ← Superadmin unbind (policy-allowed group or private chat)
    ```

  - **Additional Behavior**:
    - Both group and private chats must pass the `naga.mode` list policy; otherwise the command is invisible and silently ignored (also hidden in `/help`), unlike the Runtime API's `naga policy denied` (HTTP 403).
    - Process-level activation still requires `api.enabled`, `nagaagent_mode_enabled`, and `naga.enabled` all to be enabled.
    - Private chat list checks are bypassed for superadmins (built into implementation, independent of `[access].superadmin_bypass_*`); group chats have no superadmin bypass.
    - `bind`'s success prompt only indicates "recorded locally and attempted submission to Naga"; actual activation awaits the `bind/callback` confirmation.
    - After `unbind` succeeds, it notifies the bound user via private chat and attempts to call the remote `bind/revoke` endpoint to synchronize state.
    - See [configuration.md §4.27](configuration.md) for configuration details.

---

## 🛠️ Part 2: How to Customize / Extend New Slash Commands

Undefined features a pluggable command parsing layer, with all command implementations residing under `src/Undefined/skills/commands/` (existing as a special core system skill).

Developing a new command is very simple—just a few lines of code handle automatic registration, permission checks, and argument parsing.

### Core Structure of the Command System

```text
src/Undefined/
├── changelog.py          # Shared module for parsing and querying CHANGELOG.md
├── services/commands/
│   ├── __init__.py
│   ├── context.py        # Core context (CommandContext) definition
│   └── registry.py       # Command registry (CommandRegistry) and Meta definitions
└── skills/commands/      # Concrete implementations of all commands
    ├── __init__.py
    ├── changelog/        # Built-in command: version history query
    ├── version/          # Built-in command: version number and latest change title
    ├── help/             # Built-in command: basic help
    ├── copyright/        # Built-in command: copyright and disclaimer
    ├── faq/              # Built-in command: FAQ CRUD
    ├── feedback/         # Built-in command: public feedback board
    └── my_custom_cmd/    # 👈 Your new custom command directory (must contain config.json and handler.py)
```

### 1. Basic Template for Writing a Custom Command

Create a new command directory under `skills/commands/`, for example `skills/commands/hello_world/`, and create `config.json`, `handler.py`, and `README.md` inside it.

If a command needs to read repository-level docs or shared data sources, it is recommended—just like `/changelog`—to extract parsing logic into a shared module first and keep the command layer responsible only for argument parsing and text formatting. That way, even if another tool or API is added later, you won't duplicate parsing of the same document.

#### A. Configuration Declaration (`config.json`)
```json
{
    "name": "hello",
    "description": "Say hello to friends in the group",
    "permission": "admin",
    "allow_in_private": true,
    "rate_limit": {
        "user": 10,
        "admin": 5,
        "superadmin": 0
    },
    "show_in_help": true,
    "order": 100,
    "aliases": ["hi", "helloworld"],
    "subcommands": {
        "list": { "description": "List greeting records", "permission": "public" },
        "greet": { "description": "Send a greeting", "args": "<target>", "permission": "admin" }
    },
    "inference": {
        "default": "greet",
        "rules": [
            { "pattern": "^[a-z]+$", "subcommand": "greet" }
        ],
        "fallback": "greet"
    }
}
```
*Tip: `permission` accepts `public` / `admin` / `superadmin`.*
*Tip: `allow_in_private` controls whether the command can be triggered directly in private chats via `/command`; defaults to `false`.*
*Tip: `rate_limit` specifies per-role cooldown intervals in seconds (`0` means unlimited).*
*Tip: Optional `subcommands` declares subcommands; each subcommand can independently configure `description` (required), `permission`, `allow_in_private`, `rate_limit`, and `args` (argument format for help display), inheriting omitted fields from the parent command.*
*Tip: Optional `inference` configures automatic inference: `default` is the subcommand inferred when no arguments are given, `rules` is an ordered list of regex patterns matched against `args[0]`, and `fallback` is the subcommand inferred when no rules match.*
*Tip: Optional `help_footer` is an array of strings, primarily used by commands like `/help` to append fixed footer text on the list page.*

#### B. Execution Logic (`handler.py`)
```python
# src/Undefined/skills/commands/hello_world/handler.py
import logging
from Undefined.services.commands.context import CommandContext

logger = logging.getLogger(__name__)

async def execute(args: list[str], context: CommandContext) -> None:
    # args is a whitespace-split list of arguments
    if not args:
        target = "world"
    else:
        target = " ".join(args)
        
    # Send reply
    await context.sender.send_group_message(
        context.group_id, 
        f"👋 Hello, {target}! This command was triggered by {context.sender_id}."
    )
```

#### C. Documentation (`README.md`)
`README.md` is automatically read by `/help <command>` and rendered as Markdown into the unified help image. If plain text is needed, use `/help <command> -t`. Keep documentation concise, readable, and consistently structured (recommended sections: "Features / Usage / Parameters / Examples / Notes").

```md
# /hello Command Guide

## Features
Greet members in the group chat.

## Usage
- /hello [target]
```

### 2. Detailed `CommandContext` Reference

The injected `ctx` object contains all resources available during the command's lifecycle:

| Property | Type | Description |
|------|------|------|
| `ctx.group_id` | `int` | Group ID receiving the command. In private chats this typically maps to `0` or a specific logical pool. |
| `ctx.sender_id` | `int` | QQ ID of the user who issued the command. |
| `ctx.args` | `list[str]` | List of arguments (split by spaces), e.g., `/hello foo bar` yields `["foo", "bar"]` |
| `ctx.sender` | `MessageSender` | Message dispatcher containing `send_group_message`, `send_private_message` |
| `ctx.config` | `Config` | Core system configuration manager |
| `ctx.bot_qq` | `int` | Current Bot's own QQ ID |
| `ctx.ai` | `AIClient` | Main AI Client for LLM calls such as analysis or summarization |
| `ctx.faq_storage` | `FAQStorage` | Key-value storage entry point for FAQs |
| `ctx.cognitive_service` | `Any \| None` | Cognitive profile service exposing `get_profile(entity_type, entity_id)` |
| `ctx.history_manager` | `Any \| None` | Message history manager exposing `get_recent(chat_id, msg_type, start, end)` |

### 3. Available `permission` Levels

Commands can restrict who is allowed to execute them:

- `"superadmin"`: Executable only by users listed under `[core].superadmin_qq` in `config.toml`.
- `"admin"`: Executable by Superadmins plus dynamic admins added in `config.local.json`.
- `"public"`: Executable by any user in group or private chats (be mindful of risk control and spam abuse).

> **Visibility**: `/help` filters the command list based on the current user's permission level. `superadmin` commands are hidden from regular users, and `admin` commands are hidden from non-admins. The main AI's system prompt injects a summary of commands available to **the current message sender** (not the full catalog); `commands.search` / `commands.get` query all slash commands by default (plain-text matching, no RAG), or can accept `group_id`, `user_id`, or both to filter from that user's perspective in that group or private chat. Mention permissions when explaining commands. The AI should only introduce commands and never send slash commands on behalf of users.

### 4. Declarative Subcommand Registration and Auto-Inference

For composite commands with multiple subcommands (such as `/faq`), declare each subcommand under `subcommands` in `config.json` and configure automatic inference under `inference`.

#### Subcommand Declarations

```json
{
  "subcommands": {
    "ls":    { "description": "List all FAQs" },
    "view":  { "description": "View FAQ details", "args": "<ID>" },
    "search":{ "description": "Search FAQs", "args": "<keyword>" },
    "del":   { "description": "Delete FAQ", "permission": "admin", "args": "<ID>" }
  }
}
```

Subcommand fields (all optional except `description`; omitted fields inherit from the parent command):
- `description` — Subcommand description (required)
- `permission` — Permission level, inherits parent by default
- `allow_in_private` — Whether private chat is allowed, inherits parent by default
- `rate_limit` — Rate-limit config, inherits parent by default (overrides specified fields only)
- `args` — Argument format such as `<ID>`, displayed in `/help` details

Subcommand rate limits are tracked per `(parent command, resolved subcommand)` pair; for example, `/faq ls` and `/faq search` do not share cooldowns.

#### Auto-Inference

```json
{
  "inference": {
    "default": "ls",
    "rules": [
      { "pattern": "^\\d{8}-\\d{3}$", "subcommand": "view" }
    ],
    "fallback": "search"
  }
}
```

- `default`: Subcommand inferred when no arguments are supplied
- `rules`: Ordered list of regex rules matched against `args[0]`; when matched, infers the corresponding subcommand and preserves `args` as the subcommand's arguments
- `fallback`: Subcommand inferred when no rules match, passing all original arguments through

#### Permissions and Scope

The dispatch layer automatically handles:
- `args[0]` explicitly matches a subcommand name → uses that subcommand's metadata directly
- No explicit match → infers via `inference`, and runs permission/scope/rate-limit checks on the inferred subcommand as well
- Permission checks, scope checks, and rate limiting are all handled uniformly by the dispatch layer, so `handler` does not need to re-check them internally

### 5. Automatic Registration and Hot Reload

You do not need to write `import hello_world` in any main entrypoint!
Undefined automatically watches `skills/commands/` at runtime and hot-reloads commands whenever changes occur (new directories or edits to `config.json` / `handler.py` / `README.md` all take effect). Simply ensure the files exist and are valid:

```bash
uv run Undefined
```

Once ready, type `/help` in a group chat to see `/hello` in the list, or `/help hello` to view the detailed documentation written in `README.md`.
