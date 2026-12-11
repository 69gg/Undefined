<p align="center">
  <a href="automations.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="automations.zh-CN.md">简体中文</a></sub>
</p>

# Automations

Automations let you describe "**when a condition is met, what the bot should automatically do**" using a visual flowchart: when a message matches keywords or an `@` mention, someone sends a poke, a member joins or leaves a group, or a scheduled time arrives, the workflow executes tool calls, template processing, LLM generation, and conditional branches step by step according to the graph nodes, and can also directly take over the current AI reply.

Each graph consists of three parts:

- **Trigger (`start`)**: when the workflow runs;
- **Nodes**: what each step does (invoke a tool, format text, generate content, evaluate branches, loop);
- **Edges (`edges`)**: the execution order between nodes.

Capability boundaries: Automations do not provide HTTP request nodes, arbitrary code execution nodes, manual approval steps, or separate sub-workflow files; when you need more complex external calls, encapsulate them as tools and invoke them inside the workflow.

## Typical Use Cases

| Scenario | Recommended Approach |
|---|---|
| Scheduled reminders / daily briefings | `cron` / `daily` trigger + an LLM or template node |
| Keyword / `@` auto-replies | `message` trigger with `mentions` and text matching configured; enable "Take over current AI reply" when needed |
| Group welcome / farewell notices | `member_join` / `member_leave` trigger, with `{{trigger.nickname}}` ready to use |
| Poke Easter eggs | `poke` trigger |
| Multi-step task chains | Multiple nodes chained sequentially, passing results via variables |

## Three Ways to Create

1. **Conversational creation**: Tell the AI directly what you want—for example, "Send me a to-do reminder every morning at 8:30"—and the AI will call `automation.create` to set it up.
2. **WebUI canvas editor**: Create or edit workflows on the "Automations" page by dragging/adding nodes from the palette, clicking source ports and targets to draw edges, and filling in parameters in the right-side inspector. See the [WebUI Guide](webui-guide.md).
3. **API calls**: Create, read, update, and delete via the `/api/v1/automations` endpoints of the Runtime API; see [OpenAPI Reference](openapi.md) for field details.

Management entrypoints are unified around six tools / API actions: `automation.list` / `get` / `create` / `update` / `delete` / `set_enabled`. Besides submitting a full flowchart (`nodes` + `edges`), simple scenarios can use the "short command" form—declaring just a trigger condition plus one action (a prompt, a tool, or an Agent).

## Triggers (`start`)

Each graph has exactly one `start` node. Message-based triggers must specify active `channels` (multi-select): `group` (QQ group chat), `private` (QQ private chat), and `wechat` (WeChat private chat), and can further narrow targets with `group_ids` / `user_ids`. Time-based triggers ignore `channels`; their target destination is determined by the task's `address` (such as `qq:<QQ_ID>`, `group:<GROUP_ID>`, `wechat:<LOGICAL_QQ_ID>`).

| kind | Meaning | Notes |
|---|---|---|
| `message` | Group / private / WeChat message | Requires `channels` |
| `poke` | Poke | Group chat and QQ private chat only |
| `member_join` / `member_leave` | Member join / leave | Group chat only |
| `cron` | 5-field crontab schedule | e.g., `0 9 * * *` |
| `daily` | Fixed time every day | Zero-padded `HH:MM` (`00:00`–`23:59`) |
| `at` | One-shot schedule | ISO-8601 datetime, optional timezone |
| `interval` | Fixed-interval loop | Positive integer seconds |

Time formats are validated on save; invalid configurations fail immediately instead of "saving successfully and never executing."
`clock.after` / `clock.before` in message triggers and `branch.if` must also be valid `HH:MM` values; invalid windows are never treated as "unconfigured." Task-level `max_executions` may only be a positive integer or `null` (to clear the limit).

### `@` Matching Rules (`message` only)

Before matching, `@` mentions in a message look like `[@10001]` or `[@10001(nickname)]`:

- `mentions: ["10001"]` means the workflow requires `@10001` to appear and strips that mention from the text; `"*"` consumes any single not-yet-consumed `@`; multiple entries can be listed and consumed in order.
- Only `@` mentions that are listed and matched are stripped; all other `@` mentions remain intact in the text.
- Omitting `mentions` imposes no `@` condition, and the full original text is matched.
- `pass_text` determines whether downstream nodes receive `{{trigger.text}}` as the original full text (`original`) or the mention-stripped text (`stripped`); defaults to `stripped` when `mentions` is specified.
- Text matching supports `contains` / `keyword` / `regex` modes (`text_match` + `text`).
- `regex` matching enforces an engine-level timeout; if backtracking times out, it is treated as non-matching without blocking the event loop.

### Taking Over the Current AI Reply

By default, messages matching a workflow are still passed to the main AI for reply as usual, while the workflow runs in the background. If you want the message handled exclusively by the workflow to avoid duplicate replies, explicitly enable "Take over current AI reply" (`consume_ai_loop=true`) in `start`. Workflows do not automatically send the final node value; outbound messages are sent only by template / LLM nodes with `emit` checked or by message-sending tools.

Two hard prerequisites: the corresponding message-processing toggles must be enabled (`should_process_*` for group/private chats, `process_poke_message` for pokes), otherwise events never enter automation matching; messages sent by the bot itself also never trigger automations. Group messages, pokes, and member join/leave notices all pass through group allowlist/blocklist access control first—unauthorized groups will not launch workflows or query member nicknames. Additionally, automations process messages one by one, before same-sender message batching; see [Message Batching](message-batching.md).

## Node Types

| Type | Purpose |
|---|---|
| `tool` | Invokes a tool or Agent; arguments support `{{ }}` variables |
| `template` | Formats text with a template without consuming LLM calls |
| `llm.blank` | Freeform LLM: picks an allowlist of tools / toolsets / Agents for it to call |
| `llm.agent` | Delegates processing to an existing Agent |
| `llm.main` | Runs the full main AI pipeline (formerly "self-supervision" mode) |
| `branch.if` | `if / else if` conditional branching; an `else` outgoing edge is required |
| `branch.llm` | Lets the model choose one option from several candidates; the selected option determines the branch |
| `loop.times` / `loop.each` | Loops over a group of child nodes, bounded by the configured loop cap (default 25, configurable higher), with `{{index}}` / `{{item}}` available |

`loop.times.count` must be a non-negative integer: `0` skips the loop body and continues along the exit path, and omitting it uses the configured loop limit. Negative numbers, booleans, strings, and other non-integer types are rejected during creation, update, or enabling; the actual iteration count remains bounded by `max_iterations` and the configured limit.

Legacy archives loaded directly with `count: null` are treated at runtime as omitted, using the configured loop limit; this compatibility does not relax write validation for new tasks, nor does it turn an explicit `0` into the default count.

A tool node's `args` is a JSON object; the WebUI inspector edits each argument as a JSON value, so numbers, booleans, arrays, objects, `null`, and strings preserve their original types (strings can be entered as JSON strings, and inputs that cannot be parsed as JSON are saved as strings). Names in `llm.blank.tools` are first matched exactly against registry names, including bare compatibility aliases such as `send_message`; only when no exact match exists is a short name resolved unambiguously by basename. Full namespaced names never fall back to basename matching.

Execution semantics in one sentence: wait when there are dependencies—normal parallel joins wait for all valid upstream nodes to finish; conditional branches activate only the chosen path and propagate "skipped" along unselected paths, so mutually exclusive cases can merge safely either directly or downstream. Nodes with no pending dependencies execute in parallel immediately once ready. Loop `index` / `item` values live in a per-loop, per-iteration local context, so nested or parallel loops never overwrite one another. When a loop finishes, it writes back only outputs added or updated during that loop, never overwriting results already published by parallel branches with a pre-loop snapshot. Only LLM and template nodes support checking `emit` to send directly to the session (message triggers send to the current session; time triggers send to the task `address`); tool node return values are only passed via variables and are never sent directly to a chat, nor are internal status texts (such as max-iteration notices) emitted. Any node failure stops the entire graph; only graphs migrated from legacy scheduled tasks retain the historical compatibility behavior of continuing after tool failure.

## Variable System

- Upstream outputs can be referenced by default via `{{node_id}}`.
- Node IDs must be identifiers starting with a letter or underscore, cannot contain dots, and cannot use runtime reserved words.
- Tool and LLM nodes can check "Store as variable" (`store_output` + `output_var`) so downstream nodes can read `{{name}}`; names cannot use reserved words `trigger` / `nodes` / `index` / `item` / `vars` / `start` / `else`.
- All three LLM node types also support variable extraction (`extract_vars`): declare "name + description" pairs, and at runtime corresponding `extract_<name>` tools are injected for the model to call and populate while answering.
- Every trigger provides `{{trigger.*}}`: `channel`, `sender_id`, `nickname`, `group_id`, `address`, `time`, etc.; regular messages additionally provide `message_id`, `attachments`, `message_content`, and `reply_context` for the current message. For join/leave events, `{{trigger.nickname}}` resolves to the new member's group card / QQ nickname.

## Upgrading from Legacy Scheduled Tasks

At startup, if `data/automations.json` does not yet exist while a legacy `scheduled_tasks.json` is present, legacy tasks are automatically converted into the flowchart format and written to the new file; the legacy file is left untouched and dual-writing is no longer performed afterward. The old `/api/v1/schedules` endpoints and `scheduler.*` tools have been retired in favor of `/api/v1/automations` and `automation.*`.

Task edits, deletions, and run-result saves share a serial write lock, freezing a full snapshot and atomically replacing the file on each write. Concurrent saves cannot let a stale snapshot overwrite a subsequent deletion or addition; if cancellation arrives while waiting for the save lock or during a write, in-memory changes that have already occurred still finish persisting before releasing the lock and propagating cancellation. Because callers already mutate the shared task dictionary before entering the save path, waiting for the save lock must also be protected from cancellation; protecting only the final disk flush would cause memory and disk to diverge after cancellation, potentially resurrecting deleted tasks on restart. The trade-off is that shutdown must wait for pending writes to settle.

## Configuration and Limits

The `[automations]` configuration section controls the master switch, maximum node count (`30`), global concurrency (`16`, hot-reloadable), per-node / whole-graph timeouts (`600s` / `1200s`), loop cap (default `25`, no built-in hard ceiling), and more; see [Configuration Guide](configuration.md) for all fields. Event-driven workflows have no cooldown by default.

Disabling a task immediately cancels its next scheduled run, and re-enabling it performs a full validation first; legacy tasks that fail validation are neither deleted nor rewritten, but must be fixed to be valid before they can be re-enabled or saved after editing.
