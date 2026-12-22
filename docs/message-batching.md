<p align="center">
  <a href="message-batching.zh-CN.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_%E5%88%87%E6%8D%A2%E4%B8%BA%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-Simplified_Chinese-0969da?style=for-the-badge" alt="切换为简体中文" /></a>
  <br/>
  <sub><b>English</b> · <a href="message-batching.zh-CN.md">简体中文</a></sub>
</p>

# Same-Sender Short-Window Message Batching (Message Batcher)

> Scenario: A user sends two commands back-to-back, such as "Draw me a cat" followed immediately by "Change it to a dog".
> Older versions triggered two AI calls: the first drew the cat, and the second saw both in history and drew both, often producing duplicate replies.
> With this feature enabled, multiple messages from the same sender within a short window are merged into a single AI turn so the AI sees all intents at once, distinguishes "correction / supplement / independent request", and decides how to respond.

## Design Highlights

- **Scope**: Bucketed by `(scope, sender_id)`. `scope` is `group:<gid>` for group chats, `private:<uid>` for QQ private chats, and `private:wechat:<logical_QQ>` for WeChat private chats. QQ and WeChat can share logical private chat history, but they never merge into the same physical reply batch.
- **Window strategy**:
  - `extend` (default): Each new message resets the timer, capped by `max_window_seconds` as a hard ceiling.
  - `fixed`: The timer starts from the first message; the batch dispatches once the window expires.
- **Hard limits**: `max_window_seconds` prevents the window from being extended indefinitely in extreme cases (`0` = unlimited, relying only on `window_seconds` + `max_messages_per_batch` to dispatch); reaching `max_messages_per_batch` dispatches immediately (`0` = unlimited).
- **History unchanged**: Every message is still written to history by `handlers/message_flow` as usual; the batcher only decides when to invoke the AI.
- **History context freeze**: Once the current input batch is finalized and before the queue request is enqueued, the system freezes a request-level history snapshot sized by `context_recent_messages_limit`. Messages arriving later during queueing, cognitive retrieval, and LLM execution will not leak into this turn's `history_archive`.
- **Pokes always bypass**: Poke triggers never enter the batcher and are processed immediately.
- **Group `@bot` rules**:
  - Current bucket is **empty** and the new message `@bot` → enters buffer; the batch is dispatched via `add_group_mention_request` (mention priority).
  - Current bucket is **non-empty** and the new message `@bot` → does not interrupt the existing buffer; this `@bot` message is **processed individually and immediately**.
- **Shutdown**: `MessageBatcher.flush_all()` flushes all undispatched buckets before process exit and enters shutdown mode; afterward, new messages bypass buffering and dispatch immediately to avoid infinite waits or dropped buckets during shutdown. `MessageHandler.close()` waits for the queue to drain before stopping it.

## Prompt Behavior

The `<message>` blocks constructed during merging are ordered chronologically. Each group message carries a system-generated `bot_trigger`: `mention` indicates an explicit `@ Undefined` (including recognized fake `@`), `poke` indicates a poke, and `none` indicates no explicit `@` or poke was detected. `none` is not a programmatic rejection—the model can still infer direct address when Undefined's name is used as a vocative, via an explicit reply, or by immediately following up on the bot's previous message; however, it must not guess the recipient based solely on "you", imperative tone, technical relevance, or sender permissions.

The batch-level note "at least one `@`/poke" only indicates that an explicit trigger exists; per-message recipient judgment still relies on each message's `bot_trigger` and conversational flow. One `@bot` message does not automatically turn other independent messages in the same batch into messages addressed to the bot. The model must read the entire batch and provided recent history first to verify topics, coreferences, subsequent corrections, and already-given answers; temporal adjacency, shared topic, or prior participation do not independently constitute recipient evidence. When the recipient gate fails, the model calls only `end` and will not invoke sending, Tool Search, cognitive queries, or business tools.

When `count >= 2`, a "consecutive messages notice" is appended. Recipient filtering applies only to group chats; QQ and WeChat private chat batches explicitly state that the user sent the batch specifically to the bot, bypassing the group recipient gate—when intent is unclear, disambiguate across the whole batch and clarify if necessary. The group chat prompt pattern is as follows:

> Treat the entire batch of `<message>` blocks as the complete input for this turn:
> 0. These `<message>` blocks together form the "current input batch"—earlier messages in the same batch are not old historical tasks; historical messages outside the batch remain background only and must not be retroactively scavenged.
> 1. Confirm the recipient for each message individually; "do not omit" applies only to requests genuinely directed at the bot, and independent messages directed at others should not receive replies. Then distinguish [Independent Requests] from [Corrections / Negations / Supplements / Interruptions]; for corrections, follow the latest clear intent and do not execute superseded ones.
> 2. Do not reply when the recipient is unclear; when a request confirmed to be for the bot is still ambiguous between an independent intent and a correction, disambiguate across the whole batch first, and briefly ask for clarification if execution outcome would be affected rather than executing mutually conflicting requests.
> 3. Handle the entire batch once in this turn without outputting duplicate replies for the same intent.

`res/prompts/undefined.xml`, `res/prompts/undefined_nagaagent.xml`, and `res/IMPORTANT/each.md` are all adapted to the "current input batch" semantics: when the [Consecutive Messages Notice] is present, all current `<message>` blocks belong to this turn's input; when absent, the current input batch degenerates to the last message. Anti-ghost-task rules remain active, but they only isolate historical messages outside the current input batch; "nudging / are you there" does not equal a new task. The same request or delivery must not be executed repeatedly unless correction or redo conditions are met; genuinely new independent requests and new rounds of conversation are neither blocked by similar phrasing, topic, or tool names nor granted authority to reopen old tasks because of them.

Memory and historical context are likewise bounded by the current input batch: pinned memory, cognitive memory, profiles, short-term action logs, old automation tasks, and old tool parameters serve only for background understanding and disambiguation and cannot independently become instructions for this turn. Execution targets, recipients, target destinations, and tool parameters follow the current input and current session metadata; unless a cross-session target is explicitly specified, default to the current session and never reuse an old group ID or private chat address just because a semantically similar old task was recalled.

Memory priority does not change inside long tool chains: after every search, Agent, or other tool returns, the next action must re-anchor to the entire current input batch as the source of truth. Even if recalled content contains imperative phrasing, rule names, old parameters, or past successes, it cannot rewrite the user's current intent or operational parameters. Self-expressed preferences applicable to the current session that do not conflict with the current input, along with relevant factual background, may serve as read-only reference without introducing third-party or cross-session privacy leaks; resuming an old task or reusing a historical workflow or key parameters still requires an explicit request in the current input that can be unambiguously resolved. When explicitly continuing a concrete project/task or reusing its parameters, if the target task and referenced parameters are uniquely identifiable and all required parameters are complete when combined with the current input, the turn is treated as having complete parameters without restating every item; current updates take precedence, missing or ambiguous items are clarified first, and restrictions on cross-session targets and canceling/redoing in-progress tasks remain unchanged.

Prompt assembly order is designed to be cache-hit friendly: the fixed system prompt skeleton along with its five stable `[prompt.file_includes]` slots (P0/P1/P2/P3/summary), runtime environment configuration, Skills metadata, and mandatory rules are placed near the front; frequently changing sections—memory / cognitive / `end` summaries / history / optional system info / current time / current input batch—are placed toward the back. Local slot files check path and modification time on every new request build: when mtime is unchanged, loaded content is reused; when changed, it is reloaded so content edits take effect without restarting. When `system_prompt_as_user=true`, system blocks are merged into the first user message, yet the merged text preserves this same ordering with the current input batch still at the end.

In particular, `history` uses the deep-copied snapshot frozen at batch dispatch rather than re-reading live history after slow cognitive retrieval finishes. The snapshot preferentially strips the current input batch's own records from any position by `message_id`, so even if other users' messages arrive between or after messages in the batch, the current input is never injected twice. Current-input parsing recognizes only message blocks where `<content>` follows the opening tag with only optional whitespace (spaces, tabs, or newlines) in between, preventing `<message>` literals inside `@`/poke prefix text from swallowing the first real message's sender and message ID; explicit calls to `messages.get_recent_messages` still read live history at tool execution time.

`end.memo` / `end.observations` follow the same semantics: when the current input batch contains multiple consecutive messages, short-term `memo` should summarize the handling result of the entire batch. Cognitive `observations` allow only two factual sources: (1) substantive facts appearing directly in the current input batch; (2) verifiable, valuable self-action outcomes that actually occurred this turn (such as what problem was solved for whom). Prefer quality over quantity—use an empty array when there are no such facts, and never pad with process decisions, negative checklists, meta-commentary, or casual chatter. These observations do not need to be bot-related or long-term stable, but they must be worth retrieving later. Historical messages, cognitive memory, profiles, and recent message references serve only for disambiguation and cannot serve as sources of new facts for `observations`. The `source_message` received by the background Historian lists all `<message>` items in this batch chronologically rather than taking only the last one.

> **Important**: The current main prompts are designed assuming MessageBatcher is enabled by default. `[message_batcher].enabled = true` is the recommended and default setting; if you disable the batcher, consecutive supplements/corrections degrade into separate per-message AI calls, the prompt's "current input batch" semantics may no longer cover consecutive messages, and you will need to adjust the prompts separately or accept legacy per-message triggering behavior.

## Configuration

`config.toml`:

```toml
[message_batcher]
# Master switch
enabled = true
# Wait window (seconds); messages from the same sender within the window merge into one turn
window_seconds = 5.0
# Strategy: extend = each new message resets the window; fixed = fixed window from the first message
strategy = "extend"
# Hard ceiling: maximum wait time from the first message
max_window_seconds = 30.0
# Max messages per batch (0 = unlimited); reaching this dispatches immediately
max_messages_per_batch = 0
# Whether to enable batching in group chats
group_enabled = true
# Whether to enable batching in private chats
private_enabled = true
# Whether hitting a slash command flushes the sender's current buffer first (default false, keeping commands independent)
flush_on_command = false
# Speculative pre-fire threshold (seconds). When 0 < pre_send_seconds < window_seconds, "speculative pre-fire" is enabled:
# once silent for this threshold, the current batch is sent to the LLM early to save latency, while the batch still waits until window_seconds to finalize
pre_send_seconds = 0.0
# Whether a new message arriving after the speculative call has already sent any message to the user still cancels that inflight call (default false: do not cancel)
allow_cancel_after_send = false
```

Hot-reloadable: after editing, reload the config via WebUI or `SIGHUP` to take effect; queued buckets adopt the updated config parameters.

## Behavior Matrix

| Scenario | Behavior |
|---|---|
| Consecutive normal group messages (no `@`, no poke) | Enters batcher, merges and dispatches on window expiration (normal queue) |
| First group message `@bot` | Enters batcher, dispatches via `add_group_mention_request` |
| Group buffer non-empty + new `@bot` message | That `@bot` bypasses immediately for standalone handling; buffer keeps waiting |
| Group poke | Always bypasses, handled immediately |
| Consecutive private messages | Enters batcher, merges on expiration |
| Private poke | Always bypasses, handled immediately |
| Superadmin messages | Enters batcher just like regular users, dispatches to superadmin queue |
| `enabled=false` | All messages bypass, reverting to legacy behavior |

## Interaction with Multi-Model Pool

The private chat path calls `model_pool.select_chat_config(...)` at dispatch time as usual; batching only changes "when to call the AI", not "which model to use".

## Related Files

- Implementation: [src/Undefined/services/message_batcher/](../src/Undefined/services/message_batcher/)
- Integration: `handle_auto_reply` / `handle_private_reply` / `_dispatch_grouped_request` in [src/Undefined/services/coordinator/](../src/Undefined/services/coordinator/)
- Creation / injection: [src/Undefined/handlers/message_flow.py](../src/Undefined/handlers/message_flow.py)
- Shutdown flush: [src/Undefined/main.py](../src/Undefined/main.py)
- Hot reload: [src/Undefined/config/hot_reload.py](../src/Undefined/config/hot_reload.py)
- Prompts: [res/prompts/undefined.xml](../res/prompts/undefined.xml), [res/prompts/undefined_nagaagent.xml](../res/prompts/undefined_nagaagent.xml)
- Tests: [tests/test_message_batcher.py](../tests/test_message_batcher.py)

## Speculative Pre-fire

> Goal: Start LLM processing early when the user pauses while typing, instead of waiting for the full `window_seconds` silence before beginning.

### Dual-Timer State Machine

Each `(scope, sender_id)` bucket maintains two independent "silence timers":

- **T1 = `window_seconds`** — typing silence threshold deciding when the batch ends.
- **T2 = `pre_send_seconds`** — speculative pre-fire threshold, strictly requiring `0 < T2 < T1`.
  When T2 fires, the current batch is sent early to the LLM ("speculative pre-fire"), but the batch **does not end** until T1 fires.

Bucket phases:

| Phase | Meaning |
|---|---|
| `TYPING` | Waiting for T1/T2 silence |
| `SPECULATING` | T2 fired; request is queued or inflight LLM is running; T1 has not elapsed yet |
| `FINALIZING` | T1 elapsed; waiting for inflight (if any) to finish naturally |

### Decisions When a New Message Arrives

- **TYPING**: Append to `items`, reset T1/T2.
- **SPECULATING**:
  - Check whether the inflight call has already sent any message to the user (from `RequestContext.get_resource("message_sent_this_turn")`).
  - Inflight **has not sent a message** → call `inflight_task.cancel()`, revert bucket to `TYPING`, append the new message, and reset T1/T2; the inflight coroutine cleans up in `RequestContext` and exits **without writing reply history**.
  - T2 already enqueued the request, but the coordinator has not registered inflight yet → cancel the old `BatchDispatchToken`; even if the old request is dequeued later, it skips at the entry of `execute_reply`, while the new message continues merging into the reset batch.
  - Inflight **has already sent a message** and `allow_cancel_after_send=False` (safe default) → do not cancel inflight; **start a new batch for the new message** (the old bucket cleans up after inflight finishes naturally).
  - The speculative call has already replied and completed → immediately finalize the old batch; subsequent messages within the window also start a new batch instead of re-merging and replaying already-answered messages. Since the task is already complete, `allow_cancel_after_send` does not alter this behavior. A speculative call that finished without replying retains the original messages so subsequent follow-ups can re-merge.
  - When `[reply_judge]` is enabled, reply judging and silent memory follow these exact same native speculative cancellation and `was_message_sent` rules without altering `MessageBatcher`. If a speculative silent pass already committed memory before a follow-up message re-merges the bucket, the coordinator carries those bucket-level extracted memories into the next silent-memory or main-AI turn to prevent duplicate extraction while still capturing facts from the new message (stored in a bounded in-memory cache: TTL automatically covers the configured batch window with a 600s minimum, up to 256 active buckets).
- **FINALIZING**: The old batch has reached T1; if a new message arrives now, start a new bucket directly without blocking the old inflight wrap-up.
- `allow_cancel_after_send=True` cancels even after inflight has sent a message, which may cause truncated replies, duplicate replies, or torn context; enable only in extreme scenarios.

### Race-Condition Prevention

- All bucket state transitions occur inside `MessageBatcher._lock`; LLM/queue waits never occur under the lock.
- Each batch dispatch freezes recent history independently and passes it with the queue request; queue retries reuse the original snapshot, whereas when a speculative request is canceled by a new message and re-dispatched, a fresh snapshot is taken. Snapshot failures log a warning and use an authoritative empty history rather than falling back to live messages later.
- When a timer fires, `asyncio.create_task` spawns the flush coroutine and keeps a strong reference in `_pending_tasks: set[Task]`, cleaned via `task.add_done_callback(self._pending_tasks.discard)` (per `asyncio` docs to prevent GC).
- T2 pre-fire attaches a `BatchDispatchToken` to the queue request. When a new message preempts it, the old token is canceled first; if the old request is already queued but not yet executing, `AICoordinator.execute_reply()` skips it directly to prevent stale replies during queue congestion.
- If T2's `flush_callback` raises or is canceled, the bucket rolls back from `SPECULATING` to `TYPING` with a new token and retains the original `items` for normal retry at T1, avoiding silent message loss.
- When T1 expires on a batch already speculatively dispatched by T2, it only finalizes the bucket / waits on the known inflight task without invoking `flush_callback` again, preventing duplicate enqueueing of the same batch.
- Inflight registration must carry the current batch's `BatchDispatchToken` and verify both token object identity and cancellation state; standalone bypassed `@bot` or poke replies from the same sender neither overwrite the speculative task nor get mistakenly canceled by follow-up batch supplements.
- `unregister_inflight(scope, sender_id, task, token=...)` validates both `token` and `task` identity; an old task's `finally` block cannot accidentally clear a newly registered inflight task from the next round.
- `flush_all()` sets the shutdown flag on exit, loops over all buckets executing the equivalent T1 path, and `await`s all unfinished flush tasks; if new buckets appear during wrap-up, it keeps draining until no pending buckets remain. New messages after shutdown dispatch directly without opening buffering buckets.
- `MessageHandler.close()` executes in order: stop auto-pipeline hot reload → `message_batcher.flush_all()` → `queue_manager.drain()` to let queued/in-flight replies converge naturally → `queue_manager.stop()` → flush history to disk.
- During reply execution, the coordinator calls `register_inflight(scope, sender_id, task, ctx, token=...)` and only unregisters the task with that same token in `finally` if registration succeeded; `asyncio.CancelledError` is recognized as "speculative preemption", logged at info level without retrying.
- Canceling or timing out a primary call also cancels its LLM sub-requests: sub-requests not yet executed or waiting to retry skip model calls, and in-flight model tasks receive cancellation. Requests already sent upstream cannot be recalled, but they will not keep queueing retries or spawn unconsumed new calls.

### Backward Compatibility Fallback

When `pre_send_seconds <= 0` or `>= window_seconds`, speculative mode disables automatically and behavior reverts to the legacy "dispatch only after T1 silence expires". When `enabled=false`, the entire mechanism falls back to per-message triggering.
