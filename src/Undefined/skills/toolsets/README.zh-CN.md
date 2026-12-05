<p align="center">
  <a href="README.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_Switch_to_English-English-0969da?style=for-the-badge" alt="Switch to English" /></a>
  <br/>
  <sub><a href="README.md">English</a> · <b>简体中文</b></sub>
</p>

# 工具集 (Toolsets)

> 👈 **[返回技能中心主页](../README.zh-CN.md)** | **[阅读详细扩展开发指南](../../../../docs/development.zh-CN.md)**

工具集用于按功能分类组织互相有关联的工具，便于分组管理与统一结构化命名。

## 目录结构

```
toolsets/
├── attachments/             # 附件 UID 与 URL 互查
├── automation/              # 条件驱动自动化
│   ├── list/ get/ create/ update/ delete/ set_enabled/
├── cognitive/               # 认知记忆检索（get_profile / search_events / search_profiles）
├── commands/                # 斜杠命令查询（文本匹配，不接 RAG）
│   ├── search/              # 按名称/别名/说明/文档检索全部命令
│   └── get/                 # 取单条命令的权限、限流、用法和 README
├── contacts/                # 好友与群列表查询（query_friends / query_groups）
├── group/                   # 群信息与成员能力（get_member_info / get_avatar 等）
├── group_analysis/          # 群聊深度分析
├── mcp/                     # MCP 工具集接入
├── memes/                   # 表情包工具集
│   ├── search_memes/        # 表情包检索
│   └── send_meme_by_uid/    # 按 uid 发送表情包
├── memory/                  # 长期记忆
├── messages/                # 消息发送
├── music/                   # lxmusic2api 高层音乐能力（10 个工具，见下文清单）
├── notices/                 # 通知发送
└── render/                  # 渲染工具集
    ├── render_html/         # HTML 渲染
    ├── render_latex/        # LaTeX 渲染
    └── render_markdown/     # Markdown 渲染
```

## 命名规范

- **目录结构**: `toolsets/{category}/{tool_name}/`
- **注册名称**: `{category}.{tool_name}`
- **示例**:
  - `toolsets/render/render_html/` → 注册为 `render.render_html`
  - `toolsets/automation/create/` → 注册为 `automation.create`

## 暴露给 Agent（callable.json）

默认情况下，工具集工具仅主 AI 可见。可通过 `callable.json` 按白名单暴露给 Agent：

**单个工具**（放在工具目录下）：

```
toolsets/{category}/{tool_name}/callable.json
```

**整个分类**（放在分类目录下，上级覆盖下级）：

```
toolsets/{category}/callable.json
```

```json
{
    "enabled": true,
    "allowed_callers": ["*"]
}
```

注册名为 `{category}.{tool_name}`。分类级与工具级同时存在时，分类级优先。详见 [docs/callable.md](../../../../docs/callable.zh-CN.md)。

## 添加新工具

1. 在对应分类目录下创建新目录
2. 添加 `config.json`（工具定义，使用 OpenAI 函数调用格式）
3. 添加 `handler.py`（执行逻辑，必须包含 `async def execute(args, context)`）
4. 自动被 `ToolRegistry` 发现和注册

## 运行特性

- **延迟加载**：仅在首次调用时导入 `handler.py`。
- **超时与取消**：单次执行默认 480 秒超时（`ToolSetRegistry` 未覆写 `timeout_seconds`），超时会返回提示并记录统计。
- **结构化日志**：统一输出 `event=execute`、`status=success/timeout/error` 等字段。
- **热重载**：检测到 `toolsets/` 中的变更会自动重新加载。

热重载参数可通过 `config.toml` 的 `[skills]` 段配置；也支持同名环境变量覆盖。

## 示例：添加一个新工具

### 1. 创建目录

```bash
mkdir -p toolsets/my_category/my_new_tool
```

### 2. 创建 config.json

```json
{
    "type": "function",
    "function": {
        "name": "my_new_tool",
        "description": "工具描述",
        "parameters": {
            "type": "object",
            "properties": {
                "param1": {
                    "type": "string",
                    "description": "参数描述"
                }
            },
            "required": ["param1"]
        }
    }
}
```

### 3. 创建 handler.py

```python
from typing import Any
import logging

logger = logging.getLogger(__name__)

async def execute(args: dict[str, Any], context: dict[str, Any]) -> str:
    """执行工具逻辑"""
    param1 = args.get("param1")

    # 获取上下文中的回调函数
    send_message_callback = context.get("send_message_callback")

    # 执行你的逻辑
    result = f"处理结果: {param1}"

    return result
```

## 上下文参数

`context` 字典包含以下可用参数：

- `send_message_callback`: 发送消息的回调函数
- `send_image_callback`: 发送图片的回调函数
- `db`: 数据库连接
- 其他自定义上下文

## 现有工具集

### Render（渲染）

- `render.render_html`: 将 HTML 渲染为普通图片或指定宽度的单张长图
- `render.render_latex`: 将 LaTeX 渲染为图片；常见公式本地渲染，复杂内容回退 MathJax + Playwright
- `render.render_markdown`: 将 Markdown 渲染为普通图片或指定宽度的单张长图

### Memes（表情包）

- `memes.search_memes`: 支持 `keyword` / `semantic` / `hybrid` 三种检索模式
- `memes.send_meme_by_uid`: 根据统一图片 `uid` 发送独立表情包消息

### Automation（条件驱动自动化）

- `automation.list` / `automation.get` / `automation.create` / `automation.update` / `automation.delete` / `automation.set_enabled`
- 短命令支持 `channels`、`mentions`、`text`、`pass_text`；全图传 `nodes` + `edges`

### Messages（消息）

- `messages.send_message`: 发送文本、图片或普通文件附件
- `messages.send_voice`: 将当前会话可访问的音频附件 UID 显式作为语音发送；QQ 使用 `CQ:record`，微信使用原生 iLink 语音

### Music（音乐）

音乐工具集对接独立部署的 [lxmusic2api](https://github.com/69gg/lxmusic2api)。配置 `[lxmusic2api].base_url` 和 `api_key` 后，主 AI 可使用歌曲/歌单搜索、热搜、歌单与排行榜浏览、歌词、封面、评论、跨平台匹配和音频附件等高层能力。

- `music.search_songs` / `music.search_playlists` / `music.get_hot_search`
- `music.browse_playlists` / `music.browse_rankings`
- `music.get_lyrics` / `music.get_cover` / `music.get_comments`
- `music.find_song_matches` / `music.get_audio`

该分类没有 `callable.json`，因此默认仅主 AI 可见；同时不注册下载任务或作业管理类底层工具（例如 `music.download_jobs`、`music.create_download`）。搜索、歌单详情、排行榜详情和匹配结果会把完整 Track 保存到本次 AI 任务共享的 `MusicTrackReferenceStore`，只向模型返回精简候选及 `track_ref`；后续歌曲工具通过引用恢复原始 Track。

`track_ref` 可以跨同一次 `ask()` 内的工具轮次和 `tool_search`，任务结束即释放，不落盘也不跨用户消息。公开工具 schema 只包含 `track_ref`；执行层在未提供 `track_ref` 时暂时兼容旧的完整 `track` 参数，供已有代码和灰度调用使用，但这不是面向模型的公开契约。若两者同时存在，以 `track_ref` 为准。

音乐搜索与音频获取都不会自行发送消息。用户明确要音频时，主 AI 会根据搜索结果中的歌名、歌手、专辑、版本标记和 `qualities` 灵活选择原唱标准版及其最高可用音质，不固定第一条、平台或音质；用户已有具体要求时以其要求为准，只有没有结果或无法可靠判断原唱/目标版本时才追问。选定后把 `track_ref` 交给 `music.get_audio` 登记附件；普通音频把返回的 `<attachment uid="..."/>` 原样交给 `messages.send_message`，只有用户明确要求原生语音时才把返回的 `uid` 交给 `messages.send_voice`。

`music.get_audio` 登记的附件会附带 `semantic_kind="music"` 和仅供历史上下文使用的歌曲描述。描述保留名称、歌手/作者、专辑、时长、最终平台与音质、格式、大小和回退信息，发送时不会自动展示给用户；纯附件、图文混合、跨会话文件以及原生语音路径都会把这份元数据写入目标会话历史。最终解析结果由新版 lxmusic2api 的流响应头提供，旧版服务缺少响应头时安全回退为“所选平台/请求音质”。

### Group Analysis（群聊深度分析）

- `group_analysis.member_structure`: 统计成员结构事实
- `group_analysis.message_mix`: 统计消息构成事实
- `group_analysis.member_activity`: 区分最近发言、历史窗口消息数及混合指标排行；统计口径见 [group_analysis/README.md](group_analysis/README.zh-CN.md)
- `group_analysis.rank_members`: 对群成员进行多维度排名
- `group_analysis.filter_members`: 按条件过滤群成员
- `group_analysis.inactive_risk`: 检测长期潜水或新成员沉默等活跃风险
- `group_analysis.activity_trend`: 分析群活跃趋势变化
- `group_analysis.level_distribution`: 统计群成员等级分布
- `group_analysis.member_messages`: 分析指定成员消息情况
- `group_analysis.join_statistics`: 统计群成员加入趋势
- `group_analysis.new_member_activity`: 分析新成员活跃度变化
