<p align="center">
  <a href="README.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_Switch_to_English-English-0969da?style=for-the-badge" alt="Switch to English" /></a>
  <br/>
  <sub><a href="README.md">English</a> · <b>简体中文</b></sub>
</p>

# 基础工具 (Tools)

> 👈 **[返回技能中心主页](../README.zh-CN.md)** | **[阅读详细扩展开发指南](../../../../docs/development.zh-CN.md)**

本项目采用模块化工具架构，所有基础工具位于 `src/Undefined/skills/tools/` 目录下。每个工具都是单一功能的独立原子载体，包含配置与执行逻辑。

## 目录结构

```text
skills/tools/
├── __init__.py          # 工具注册表
├── README.md            # 本说明文件
└── tool_name/           # 工具名称
    ├── config.json      # 工具定义 (OpenAI 格式)
    ├── callable.json    # 可选：允许哪些 Agent 调用该主工具
    └── handler.py       # 工具逻辑实现
```

`callable.json` 为可选文件：
- 不存在：仅主 AI 可调用该工具（默认，最安全）
- 存在且 `enabled=true`：按 `allowed_callers` 暴露给 Agent

## 如何添加新工具

### 1. 创建工具目录
在 `src/Undefined/skills/tools/` 下创建一个新文件夹，例如 `my_new_tool`。

### 2. 编写 `config.json`
该文件定义工具的名称、描述与参数结构（遵循 OpenAI 函数调用格式）。

```json
{
    "type": "function",
    "function": {
        "name": "my_new_tool",
        "description": "这里写工具的功能描述",
        "parameters": {
            "type": "object",
            "properties": {
                "arg1": {
                    "type": "string",
                    "description": "参数1的描述"
                }
            },
            "required": ["arg1"]
        }
    }
}
```

### 3. 编写 `handler.py`
实现工具的具体逻辑。必须包含一个异步函数 `execute(args, context)`。

```python
from typing import Any

async def execute(args: dict[str, Any], context: dict[str, Any]) -> str:
    # 1. 获取参数
    val = args.get("arg1")
    
    # 2. 执行逻辑
    result = f"处理结果: {val}"
    
    # 3. 返回字符串结果给 AI
    return result
```

## 关于上下文对象

`context` 参数包含机器人运行时的上下文与回调函数，常用项如下：

| 键名 | 类型 | 说明 |
| :--- | :--- | :--- |
| `sender` | `MessageSender` | **推荐**：统一消息发送接口（自动记录历史） |
| `history_manager` | `MessageHistoryManager` | 统一历史记录管理器 |
| `send_message_callback` | `Callable` | 发送群消息的回调（建议使用 sender） |
| `send_private_message_callback` | `Callable` | 发送私聊消息的回调（建议使用 sender） |
| `send_image_callback` | `Callable` | 发送图片的回调 |
| `get_recent_messages_callback` | `Callable` | 获取历史消息的回调（建议使用 history_manager） |
| `fetch_session_messages_callback` | `Callable` | 拉取当前会话消息用于总结（`/summary` 与 `summary_agent` 的 `fetch_messages` 子工具） |
| `memory_storage` | `MemoryStorage` | 记忆存储实例 |
| `ai_client` | `AIClient` | AI 客户端实例（用于调用图片描述等） |
| `base_path` | `Path` | 默认基础路径（通常锁定在 `code/NagaAgent`） |

## 自动发现

工具注册表 (`ToolRegistry`) 会在初始化时自动扫描目录下的所有文件夹。只要文件夹内同时存在 `config.json` 和 `handler.py`，工具就会被自动加载并提供给 AI 使用，**无需手动修改任何导入代码**。

当某个 Agent 初始化其工具注册表（`AgentToolRegistry`）时，系统也会扫描 `skills/tools/*/callable.json`：
- 通过白名单将主工具注入到该 Agent 的工具列表
- 若 Agent 本地 `tools/` 中存在同名工具，则**本地优先**，共享主工具会被跳过

示例（对所有 Agent 开放）：

```json
{
    "enabled": true,
    "allowed_callers": ["*"]
}
```

示例（只开放给部分 Agent）：

```json
{
    "enabled": true,
    "allowed_callers": ["web_agent", "info_agent"]
}
```

## 运行特性

- **延迟加载 (Lazy Load)**：`handler.py` 仅在首次调用时导入，减少启动耗时。
- **超时与取消**：单次执行默认 480s 超时（`ToolRegistry` 未覆写 `timeout_seconds`）；超时会返回提示并记录统计。
- **结构化日志**：统一输出 `event=execute`、`status=success/timeout/error` 等字段，便于检索与统计。
- **热重载**：检测到工具变更会自动重新加载（默认开启）。

可通过环境变量控制热重载：

（也可通过 `config.toml` 的 `[skills]` 段配置；环境变量用于覆盖或临时调试。）

- `SKILLS_HOT_RELOAD`：`true/false`，默认 `true`
- `SKILLS_HOT_RELOAD_INTERVAL`：扫描间隔，默认 `2.0` 秒
- `SKILLS_HOT_RELOAD_DEBOUNCE`：去抖时间，默认 `0.5` 秒

## 开发建议

1. **返回字符串**：工具的返回值必须是字符串。如果是复杂数据，请将其转为 JSON 字符串或格式化的文本。
2. **错误处理**：在 `handler.py` 中使用 `try...except` 捕获异常并返回友好的错误信息，这样 AI 可以理解发生了什么并尝试修复。
3. **安全限制**：如果涉及文件操作，务必校验路径是否在 `base_path` 范围内，防止路径穿越攻击。
