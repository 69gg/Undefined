<p align="center">
  <a href="message-batching.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_Switch_to_English-English-0969da?style=for-the-badge" alt="Switch to English" /></a>
  <br/>
  <sub><a href="message-batching.md">English</a> · <b>简体中文</b></sub>
</p>

# 同 sender 短时消息合并（Message Batcher）

> 出现场景：用户连续发送两条命令，例如先 "帮我画一只猫"、紧接着 "改成狗"。
> 老版本会触发两次 AI 调用：第一次画完猫、第二次又因 history 出现两条都画一遍，且容易回复重复。
> 启用本特性后，短窗口内同一发送者的多条消息会合并为同一轮 AI 调用，AI 一次性看到全部意图，识别"修正/补充/独立请求"自行决定如何回应。

## 设计要点

- **作用域**：按 `(scope, sender_id)` 分桶。`scope` 群聊为 `group:<gid>`，QQ 私聊为 `private:<uid>`，微信私聊为 `private:wechat:<逻辑QQ号>`。QQ 与微信可以共享逻辑私聊历史，但不会合并到同一个物理回复批次。
- **窗口策略**：
  - `extend`（默认）：每条新消息重置定时器，并以 `max_window_seconds` 作为硬顶。
  - `fixed`：定时器从首条算起；窗口期结束统一发车。
- **硬顶**：`max_window_seconds` 防止极端情况下窗口被无限延长（`0` = 不限制，仅靠 `window_seconds` + `max_messages_per_batch` 触发发车）；`max_messages_per_batch` 达到立即发车（`0` = 不限）。
- **历史记录不变**：每条消息照旧由 `handlers/message_flow` 写入 history；batcher 只决定何时调用 AI。
- **历史上下文冻结**：当前输入批次确定后、队列请求入队前，系统按 `context_recent_messages_limit` 冻结请求级历史快照。排队、认知检索和 LLM 执行期间后来到达的消息不会穿透到本轮 `history_archive`。
- **拍一拍永远旁路**：拍一拍触发不进入 batcher，直接立即处理。
- **群聊 @bot 规则**：
  - 当前桶**为空**且新消息 @bot → 进入 buffer，本批走 `add_group_mention_request`（提及优先级）。
  - 当前桶**非空**且新消息 @bot → 不打断现有 buffer，**单独立即处理**这条 @bot 消息。
- **关停**：`MessageBatcher.flush_all()` 在进程退出前 flush 所有未发车的桶，并进入 shutdown 模式；之后新消息不再进入缓冲桶，而是立即直送，避免关停期间出现无限等待或漏桶。`MessageHandler.close()` 会在停止队列前等待队列 drain 完成。

## Prompt 行为

合并时构造的 `<message>` 块按时间先后排列。每条群消息会额外携带系统生成的 `bot_trigger`：`mention` 表示明确 @ Undefined（含已识别的假 @），`poke` 表示拍一拍，`none` 表示未检测到显式 @/拍一拍。`none` 不是程序级拒绝，模型仍可通过把 Undefined 名字用作呼语、明确回复或紧邻承接 Bot 上一条发言来判断直接对话；但不能仅凭“你”、命令语气、技术相关性或发送者权限猜测收件人。

批次级的“至少一条 @/拍一拍”说明只用于提示存在显式触发，逐条收件人仍以各自 `bot_trigger` 和对话流为准。一条消息 @bot 不会把同批其他独立消息自动改成对 Bot 说话。模型须先读完整批与已提供的最近历史，核对话题、指代、后续修正与已有答案；时间相邻、话题相同或此前参与过，都不单独构成收件人证据。收件人闸门未通过时，模型只调用 `end`，不会调用发送、Tool Search、认知查询或业务工具。

当 `count >= 2` 时追加"连续消息说明"。收件人筛选仅用于群聊；QQ、微信私聊批次会明确说明用户专门向 Bot 发送本批消息，不套用群聊收件人闸门，意图不明时结合整批消歧、必要时澄清。群聊示意如下：

> 把整批 `<message>` 视作本轮的全部输入：
> 0. 这些 `<message>` 共同构成"当前输入批次"，同批前几条不是历史旧任务；批次之外的历史消息仍只作为背景，不能回溯拾荒。
> 1. 先逐条确认收件人；“不要遗漏”只适用于确实向 Bot 提出的请求，指向其他人的独立消息不回应。再区分【独立请求】与【修正/否定/补充/打断】，修正类以最后一次明确意图为准，旧的不再执行。
> 2. 收件人不明时不回应；已确定向 Bot 提出的请求仍难区分独立意图与修正时，先结合整批消歧，影响执行结果时简短澄清，不把互相冲突的要求都执行。
> 3. 整批在本轮一次性处理完，不要为同一意图重复输出。

`res/prompts/undefined.xml`、`res/prompts/undefined_nagaagent.xml` 与 `res/IMPORTANT/each.md` 均按"当前输入批次"适配：有【连续消息说明】时整批当前 `<message>` 都属于本轮输入；没有连续说明时，当前输入批次退化为最后一条消息。防幽灵任务规则仍然生效，但它只隔离当前输入批次之外的历史消息；「催促/在吗」不等于新任务。同一请求或同一交付在未满足修正或重做条件时不得重复执行；独立的新请求和新一轮聊天不因措辞、话题或工具名相似而被阻止，也不因此获得重开旧任务的授权。

记忆与历史上下文同样受当前输入批次约束：memory、认知记忆、侧写、短期行动记录、旧自动化任务和旧工具参数只用于背景理解与消歧，不能独立成为本轮指令。执行目标、收件人、发送地址和工具参数以当前输入及当前会话元数据为准；未明确指定跨会话目标时默认使用当前会话，不能因召回了语义相似的旧任务就套用旧群号或私聊地址。

长工具链中的记忆优先级不会改变：每次搜索、Agent 或其他工具返回后，下一步行动仍应重新以整个当前输入批次为事实基准。召回内容即使带有命令语气、规则名称、旧参数或历史成功结果，也不能替用户改写本轮意图或操作参数。适用于当前会话且不与当前输入冲突的本人表达偏好、相关事实背景可作为只读参考，不引入第三方或跨会话隐私；恢复旧任务、沿用历史操作方案或关键参数仍需当前输入明确要求并能消歧。明确继续具体项目/任务或沿用其参数，能唯一定位对应任务与被引用的参数，且结合当前输入后必要参数完整时，视为本轮已提供完整参数，无需逐项重述；当前更新优先，缺项或歧义先澄清，跨会话目标与进行中任务的取消/重做限制不变。

Prompt 构建顺序按缓存命中友好设计：固定系统提示词骨架及其中 P0/P1/P2/P3/summary 五个稳定的 `[prompt.file_includes]` 插槽、运行环境配置、Skills 元数据和强制规则尽量放在前面；会频繁变化的 memory / cognitive / end 摘要 / history / 可选系统信息 / 当前时间 / 当前输入批次放在后面。本地插槽文件会在每次新请求构建时检查路径与修改时间；修改时间未变时复用已加载内容，变化时重新读取，内容修改无需重启。`system_prompt_as_user=true` 时，系统块会合并进首条 user，但合并后的文本仍保留这个顺序，且当前输入批次仍在最后。

其中 history 使用批次发车时冻结的深拷贝快照，而不是在慢速认知检索结束后重新读取实时历史。快照会优先按 `message_id` 从任意位置剔除当前输入批次自身的记录，因此即使批次消息之间或其后出现其他人的消息，也不会把当前输入重复注入。当前输入解析只识别开标签后跟随 `<content>` 的消息块，二者之间仅允许可选的空白字符（如空格、制表符或换行），避免 @/拍一拍前缀等说明文字中的 `<message>` 吞掉首条真实消息的发送者与消息 ID；显式调用 `messages.get_recent_messages` 仍按工具调用时读取实时历史。

`end.memo` / `end.observations` 也按同一语义适配：当前输入批次包含多条连续消息时，短期 memo 要概括整批处理结果。认知 observations 只允许两类写实来源：(1) 当前输入批次中直接出现的实质事实；(2) 本轮已实际发生、可核验的有价值自身行为结果（如帮谁解决了什么）。宁缺毋滥，无此类事实时用空数组，禁止硬凑流程决策/否定清单/元评论/闲聊碎碎念。这些观察不要求与 bot 相关，也不要求长期稳定，但必须值得日后检索。历史消息、认知记忆、侧写和最近消息参考只用于消歧，不能作为 observations 的新事实来源。后台史官收到的 `source_message` 会按时间顺序列出本批所有 `<message>`，不会只取最后一条。

> **重要**：当前主提示词按 MessageBatcher 默认开启设计。`[message_batcher].enabled = true` 是推荐和默认配置；如果关闭 batcher，连续补充/修正会退化为逐条独立 AI 调用，提示词中的"当前输入批次"语义可能不再覆盖这些连续消息，需要单独调整提示词或接受旧版逐条触发行为。

## 配置

`config.toml`：

```toml
[message_batcher]
# 总开关
enabled = true
# 等待窗口（秒），同一 sender 在窗口内的消息合并到同一轮
window_seconds = 5.0
# 策略：extend = 新消息重置窗口；fixed = 从首条算起的固定窗口
strategy = "extend"
# 硬顶：从首条算起最多等多久
max_window_seconds = 30.0
# 单批最多条数（0 = 不限）；达到立即发车
max_messages_per_batch = 0
# 群聊是否启用合并
group_enabled = true
# 私聊是否启用合并
private_enabled = true
# 命中斜杠命令时是否先 flush 当前 sender 的 buffer（默认关闭，保持命令独立执行）
flush_on_command = false
# 投机预发送阈值（秒）。0 < pre_send_seconds < window_seconds 时启用 "speculative pre-fire"：
# 静默到该阈值就先把当前 batch 提前发给 LLM 抢时间，但 batch 仍要等到 window_seconds 才结束
pre_send_seconds = 0.0
# 投机调用已经向用户发出过任何消息后，新消息到达是否仍然取消该 inflight 调用（默认 false：不取消）
allow_cancel_after_send = false
```

支持热更新：修改后通过 WebUI 或 SIGHUP 重新加载配置即可生效，正在排队的桶会沿用新配置参数。

## 行为矩阵

| 场景 | 行为 |
|---|---|
| 群聊普通消息（无 @、无拍一拍）连续发 | 进入 batcher，窗口到期合并发车（普通队列） |
| 群聊首条 @bot | 进入 batcher，发车时走 `add_group_mention_request` |
| 群聊 buffer 已有 + 新条 @bot | 该 @bot 立即旁路单独处理；buffer 继续等待 |
| 群聊拍一拍 | 永远旁路，立即处理 |
| 私聊连续消息 | 进入 batcher，到期合并 |
| 私聊拍一拍 | 永远旁路，立即处理 |
| 超管消息 | 与普通用户一致进入 batcher，发车时走超管队列 |
| `enabled=false` | 全部旁路，行为退化为旧版 |

## 与多模型池的协作

私聊路径在发车时调用 `model_pool.select_chat_config(...)` 选模型，逻辑保持不变；合并仅影响"何时调用 AI"，不影响"用哪个模型"。

## 相关文件

- 实现：[src/Undefined/services/message_batcher/](../src/Undefined/services/message_batcher/)
- 接入：[src/Undefined/services/coordinator/](../src/Undefined/services/coordinator/) 中 `handle_auto_reply` / `handle_private_reply` / `_dispatch_grouped_request`
- 创建/注入：[src/Undefined/handlers/message_flow.py](../src/Undefined/handlers/message_flow.py)
- 关停 flush：[src/Undefined/main.py](../src/Undefined/main.py)
- 热更新：[src/Undefined/config/hot_reload.py](../src/Undefined/config/hot_reload.py)
- 提示词：[res/prompts/undefined.xml](../res/prompts/undefined.xml)、[res/prompts/undefined_nagaagent.xml](../res/prompts/undefined_nagaagent.xml)
- 测试：[tests/test_message_batcher.py](../tests/test_message_batcher.py)

## 投机预发送（Speculative Pre-fire）

> 目标：当用户处于"打字停顿"状态时，让 LLM 抢先开始处理，而不必等到完整的 `window_seconds` 静默才开始。

### 双计时器状态机

每个 `(scope, sender_id)` 桶维护两条独立的"静默计时器"：

- **T1 = `window_seconds`** —— 打字静默阈值，决定 batch 何时结束。
- **T2 = `pre_send_seconds`** —— 投机预发送阈值，要求严格 `0 < T2 < T1`。
  达到 T2 时把当前 batch 提前发给 LLM（"speculative pre-fire"），但 batch **不结束**，T1 才正式结束。

桶状态：

| Phase | 含义 |
|---|---|
| `TYPING` | 等待 T1/T2 静默 |
| `SPECULATING` | T2 已触发，请求已入队或 inflight LLM 在跑；T1 仍未到 |
| `FINALIZING` | T1 已到，等 inflight（若有）自然结束 |

### 新消息到来时的决策

- **TYPING**：append 到 items，重置 T1/T2。
- **SPECULATING**：
  - 检查 inflight 是否已经向用户发出过任何消息（来自 `RequestContext.get_resource("message_sent_this_turn")`）。
  - inflight **尚未发消息** → 调 `inflight_task.cancel()`，桶回到 `TYPING`，新消息追加进去，重置 T1/T2；inflight 协程在 `RequestContext` 里清理后退出，**不写入回复历史**。
  - T2 已经把请求入队但 coordinator 还没注册 inflight → 取消旧 `BatchDispatchToken`；旧请求即使稍后被队列取出，也会在 `execute_reply` 入口跳过，新消息继续合并进重新计时的 batch。
  - inflight **已经发过消息** 且 `allow_cancel_after_send=False`（默认安全） → 不取消 inflight，**新消息开新 batch**（旧桶在 inflight 自然结束后清理）。
  - 投机调用已经回复并完成 → 立即结束旧 batch；窗口内后续消息也会开启新 batch，不再把已回答的旧消息合并重放。此时任务已经完成，`allow_cancel_after_send` 不改变该行为。尚未回复就完成的投机仍保留原消息，允许后续补充重新合并。
  - 启用 `[reply_judge]` 时，回复评审与静默记忆完全沿用上述原生投机取消与 `was_message_sent` 规则，不对 `MessageBatcher` 做任何特殊改动；若某轮投机静默已成功提交记忆，随后窗口内新消息触发合并重跑，协调器会把该桶已提取的记忆透传给下一轮静默记忆或主对话，防止重复提取同时保留对新消息的提取能力（内存缓存有界：TTL 自动覆盖配置的批处理窗口且不低于 600s，最多保留 256 个活跃桶）。
- **FINALIZING**：旧 batch 已到 T1，若此时又来新消息，直接开新桶，不阻塞旧 inflight 收尾。
- `allow_cancel_after_send=True` 会在 inflight 已发过消息后仍取消，可能造成半截回复、重复回复或上下文撕裂，仅极端场景启用。

### 防竞态设计

- 所有桶状态变更在 `MessageBatcher._lock` 内完成；LLM/队列等待不会发生在锁内。
- 每次批次发车都会独立冻结最近历史并随队列请求传递；队列重试复用原快照，投机请求被新消息取消并重新发车时则重新拍摄快照。快照失败会记录 warning 并使用权威空历史，不会在稍后回退读取实时消息。
- timer 触发后由 `asyncio.create_task` 创建 flush 协程，强引用挂到 `_pending_tasks: set[Task]`，`task.add_done_callback(self._pending_tasks.discard)` 清理（asyncio 文档要求避免被 GC）。
- T2 预发送会给队列请求附带 `BatchDispatchToken`。新消息抢占时先取消旧 token；若旧请求已入队但尚未执行，`AICoordinator.execute_reply()` 会直接跳过，避免队列拥堵窗口里的陈旧回复。
- T2 的 `flush_callback` 若异常或被取消，桶会从 `SPECULATING` 回滚到 `TYPING` 并换新 token，保留原 items 等 T1 正常重试，避免静默丢消息。
- T1 到期时如果 batch 已经被 T2 投机发出，只负责结束 bucket/等待已知 inflight，不会再次调用 `flush_callback`，避免同一批消息重复入队。
- inflight 注册必须携带当前批次的 `BatchDispatchToken`，并校验 token 对象身份与取消状态；同一发送者独立旁路的 `@bot`、拍一拍回复不会覆盖投机任务，也不会被后续批次补充误取消。
- `unregister_inflight(scope, sender_id, task, token=...)` 同时校验 token 和 task 身份；旧任务的 `finally` 不会误清理新一轮已注册的 inflight。
- `flush_all()` 在关停时设置 shutdown 标记，循环遍历所有桶执行等价 T1 路径，并 `await` 所有未完成的 flush task；若收尾过程中又出现新桶，会继续清空直到没有 pending bucket。shutdown 之后的新消息直接发车，不再开缓冲桶。
- `MessageHandler.close()` 的顺序是：停止自动管线热重载 → `message_batcher.flush_all()` → `queue_manager.drain()` 等待已入队/在途回复自然收敛 → `queue_manager.stop()` → flush 历史落盘。
- coordinator 在执行回复时调用 `register_inflight(scope, sender_id, task, ctx, token=...)`，仅注册成功后才在 `finally` 注销同一 token 的任务；`asyncio.CancelledError` 被识别为 "投机抢占"，仅记录信息日志且不重试。
- 主调用取消或等待超时会同步取消其 LLM 子请求：尚未执行或正在等待重试的子请求会跳过模型调用，已执行的模型任务会收到取消。已经发到上游的请求无法撤回，但不会继续排队重试或产生无人消费的新调用。

### 兼容回退

`pre_send_seconds <= 0` 或 `>= window_seconds` 时投机模式自动关闭，行为退化为旧版"T1 静默到期才发车"。`enabled=false` 时整体退化为逐条触发。
