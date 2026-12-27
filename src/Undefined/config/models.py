"""配置模型定义"""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
from ipaddress import ip_address
from typing import Any, TypeVar

from .access_policy import is_id_allowed_by_mode
from .api_modes import API_MODE_OPENAI_CHAT_COMPLETIONS, normalize_api_mode

HISTORIAN_MIN_POLL_INTERVAL_SECONDS: float = 0.1
DEFAULT_GROUP_LLM_QUEUE_MAX_PENDING: int = 128
PROMPT_FILE_INCLUDE_SLOTS: tuple[str, ...] = ("p0", "p1", "p2", "p3", "summary")

# 支持独立 embedding 配置的功能；顺序即文档与校验顺序
EMBEDDING_FEATURES: tuple[str, ...] = ("knowledge", "cognitive", "memes")


def format_netloc(host: str, port: int) -> str:
    """格式化 host:port 为合法 netloc，IPv6 地址自动加方括号。"""
    if ":" in host:
        return f"[{host}]:{port}"
    return f"{host}:{port}"


def resolve_bind_hosts(host: str) -> list[str]:
    """将监听地址展开为 aiohttp 绑定列表。

    Python asyncio 对 IPv6 socket 设置 ``IPV6_V6ONLY=1``，
    因此 ``::`` 只监听 IPv6。要实现双栈需同时绑定 IPv4 + IPv6。
    """
    if not host or host == "::":
        return ["0.0.0.0", "::"]
    return [host]


@dataclass
class ModelPoolEntry:
    """模型池中的单个模型条目（已合并缺省值后的完整配置）"""

    api_url: str
    api_key: str
    model_name: str
    max_tokens: int  # OpenAI 模式非正数时省略；Anthropic Messages 要求正整数
    use_proxy: bool = False
    context_window_tokens: int = 8192
    queue_interval_seconds: float = 1.0
    api_mode: str = API_MODE_OPENAI_CHAT_COMPLETIONS
    thinking_param_enabled: bool = True
    thinking_enabled: bool = False
    thinking_budget_tokens: int = 0
    thinking_include_budget: bool = True
    thinking_tool_call_compat: bool = True
    reasoning_content_replay: bool = True
    system_prompt_as_user: bool = False
    responses_tool_choice_compat: bool = False
    responses_force_stateless_replay: bool = False
    prompt_cache_enabled: bool = True
    reasoning_enabled: bool = False
    reasoning_effort: str = "medium"  # 自定义 effort；adaptive 原样透传
    stream_enabled: bool = False
    request_params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.api_mode = normalize_api_mode(self.api_mode)


@dataclass
class ModelPool:
    """模型池配置"""

    enabled: bool = True  # 是否启用模型池功能
    strategy: str = "default"  # "default" | "round_robin" | "random"
    models: list[ModelPoolEntry] = field(default_factory=list)


@dataclass
class GroupModelEntry:
    """按群覆写的全量 LLM 模型条目（已合并缺省值后的完整配置）。"""

    group_ids: tuple[int, ...]
    api_url: str
    api_key: str
    model_name: str
    max_tokens: int  # OpenAI 模式非正数时省略；Anthropic Messages 要求正整数
    use_proxy: bool = False
    context_window_tokens: int = 8192
    queue_interval_seconds: float = 1.0
    api_mode: str = API_MODE_OPENAI_CHAT_COMPLETIONS
    thinking_param_enabled: bool = True
    thinking_enabled: bool = False
    thinking_budget_tokens: int = 0
    thinking_include_budget: bool = True
    thinking_tool_call_compat: bool = True
    reasoning_content_replay: bool = True
    system_prompt_as_user: bool = False
    responses_tool_choice_compat: bool = False
    responses_force_stateless_replay: bool = False
    prompt_cache_enabled: bool = True
    reasoning_enabled: bool = False
    reasoning_effort: str = "medium"  # 自定义 effort；adaptive 原样透传
    stream_enabled: bool = False
    request_params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.api_mode = normalize_api_mode(self.api_mode)
        normalized: list[int] = []
        for gid in self.group_ids:
            if isinstance(gid, bool) or int(gid) <= 0:
                raise ValueError(f"group_ids 必须为正整数群号，发现非法值: {gid!r}")
            normalized.append(int(gid))
        self.group_ids = tuple(normalized)


@dataclass
class PrivateModelEntry:
    """按私聊覆写的全量 LLM 模型条目（已合并缺省值后的完整配置）。"""

    private_ids: tuple[int, ...]
    api_url: str
    api_key: str
    model_name: str
    max_tokens: int  # OpenAI 模式非正数时省略；Anthropic Messages 要求正整数
    use_proxy: bool = False
    context_window_tokens: int = 8192
    queue_interval_seconds: float = 1.0
    api_mode: str = API_MODE_OPENAI_CHAT_COMPLETIONS
    thinking_param_enabled: bool = True
    thinking_enabled: bool = False
    thinking_budget_tokens: int = 0
    thinking_include_budget: bool = True
    thinking_tool_call_compat: bool = True
    reasoning_content_replay: bool = True
    system_prompt_as_user: bool = False
    responses_tool_choice_compat: bool = False
    responses_force_stateless_replay: bool = False
    prompt_cache_enabled: bool = True
    reasoning_enabled: bool = False
    reasoning_effort: str = "medium"  # 自定义 effort；adaptive 原样透传
    stream_enabled: bool = False
    request_params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.api_mode = normalize_api_mode(self.api_mode)
        normalized: list[int] = []
        for uid in self.private_ids:
            if isinstance(uid, bool) or int(uid) <= 0:
                raise ValueError(f"private_ids 必须为正整数私聊ID，发现非法值: {uid!r}")
            normalized.append(int(uid))
        self.private_ids = tuple(normalized)


_LLMModelT = TypeVar(
    "_LLMModelT",
    "ChatModelConfig",
    "VisionModelConfig",
    "SecurityModelConfig",
    "AgentModelConfig",
    "SearchModelConfig",
)


def _find_group_model_entry(
    entries: Sequence[GroupModelEntry], group_id: int | None
) -> GroupModelEntry | None:
    if group_id is None:
        return None
    target_gid = int(group_id)
    if target_gid <= 0:
        return None
    for entry in entries:
        if target_gid in entry.group_ids:
            return entry
    return None


def _find_private_model_entry(
    entries: Sequence[PrivateModelEntry], user_id: int | None
) -> PrivateModelEntry | None:
    if user_id is None:
        return None
    target_uid = int(user_id)
    if target_uid <= 0:
        return None
    for entry in entries:
        if target_uid in entry.private_ids:
            return entry
    return None


def _build_llm_config_from_override_entry(
    primary: _LLMModelT,
    entry: GroupModelEntry | PrivateModelEntry,
) -> _LLMModelT:
    """用全量 ``GroupModelEntry`` / ``PrivateModelEntry`` 构造同类型模型配置（跳过默认 pool）。"""
    kwargs: dict[str, Any] = {
        "api_url": entry.api_url,
        "api_key": entry.api_key,
        "model_name": entry.model_name,
        "max_tokens": entry.max_tokens,
        "use_proxy": entry.use_proxy,
        "context_window_tokens": entry.context_window_tokens,
        "queue_interval_seconds": entry.queue_interval_seconds,
        "api_mode": entry.api_mode,
        "thinking_param_enabled": entry.thinking_param_enabled,
        "thinking_enabled": entry.thinking_enabled,
        "thinking_budget_tokens": entry.thinking_budget_tokens,
        "thinking_include_budget": entry.thinking_include_budget,
        "thinking_tool_call_compat": entry.thinking_tool_call_compat,
        "reasoning_content_replay": entry.reasoning_content_replay,
        "system_prompt_as_user": entry.system_prompt_as_user,
        "responses_tool_choice_compat": entry.responses_tool_choice_compat,
        "responses_force_stateless_replay": entry.responses_force_stateless_replay,
        "prompt_cache_enabled": entry.prompt_cache_enabled,
        "reasoning_enabled": entry.reasoning_enabled,
        "reasoning_effort": entry.reasoning_effort,
        "stream_enabled": entry.stream_enabled,
        "request_params": deepcopy(entry.request_params),
        "group_models": [],
        "private_models": [],
    }
    if isinstance(primary, (ChatModelConfig, AgentModelConfig)):
        kwargs["pool"] = None
    return type(primary)(**kwargs)


def _build_llm_config_from_group_entry(
    primary: _LLMModelT,
    entry: GroupModelEntry,
) -> _LLMModelT:
    """兼容辅助别名：委托至 ``_build_llm_config_from_override_entry``。"""
    return _build_llm_config_from_override_entry(primary, entry)


@dataclass
class ChatModelConfig:
    """对话模型配置"""

    api_url: str
    api_key: str
    model_name: str
    max_tokens: int  # OpenAI 模式非正数时省略；Anthropic Messages 要求正整数
    use_proxy: bool = False
    context_window_tokens: int = 8192
    queue_interval_seconds: float = 1.0
    api_mode: str = API_MODE_OPENAI_CHAT_COMPLETIONS  # 请求 API 模式
    thinking_param_enabled: bool = (
        True  # 是否发送 thinking_enabled 自动生成的 thinking 参数
    )
    thinking_enabled: bool = False  # 是否启用 thinking
    thinking_budget_tokens: int = 20000  # 思维预算 token 数量
    thinking_include_budget: bool = True  # 是否在请求中发送 budget_tokens
    thinking_tool_call_compat: bool = (
        True  # 思维链 + 工具调用兼容（本地回填 reasoning_content）
    )
    reasoning_content_replay: bool = True  # 多轮工具调用时向上游续传 CoT
    system_prompt_as_user: bool = (
        False  # 将 system 合并注入首条 user（openai.chat_completions）
    )
    responses_tool_choice_compat: bool = (
        False  # Responses API 的 tool_choice 兼容模式（降级为字符串 required）
    )
    responses_force_stateless_replay: bool = False  # Responses API 续轮强制降级为 stateless replay（不使用 previous_response_id）
    prompt_cache_enabled: bool = True  # 是否启用自动 prompt_cache_key
    reasoning_enabled: bool = False  # 是否启用 reasoning.effort
    reasoning_effort: str = "medium"  # 自定义 effort；adaptive 原样透传
    stream_enabled: bool = False  # 是否对上游启用流式请求
    request_params: dict[str, Any] = field(default_factory=dict)
    pool: ModelPool | None = None  # 模型池配置
    group_models: list[GroupModelEntry] = field(default_factory=list)
    private_models: list[PrivateModelEntry] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.api_mode = normalize_api_mode(self.api_mode)

    def has_group_override(self, group_id: int | None) -> bool:
        return _find_group_model_entry(self.group_models, group_id) is not None

    def resolve_for_group(self, group_id: int | None) -> "ChatModelConfig":
        entry = _find_group_model_entry(self.group_models, group_id)
        if entry is None:
            return self
        return _build_llm_config_from_override_entry(self, entry)

    def has_private_override(self, user_id: int | None) -> bool:
        return _find_private_model_entry(self.private_models, user_id) is not None

    def resolve_for_private(self, user_id: int | None) -> "ChatModelConfig":
        entry = _find_private_model_entry(self.private_models, user_id)
        if entry is None:
            return self
        return _build_llm_config_from_override_entry(self, entry)


@dataclass
class VisionModelConfig:
    """视觉模型配置"""

    api_url: str
    api_key: str
    model_name: str
    max_tokens: int = 8192  # OpenAI 模式非正数时省略；Anthropic Messages 要求正整数
    use_proxy: bool = False
    context_window_tokens: int = 8192
    queue_interval_seconds: float = 1.0
    api_mode: str = API_MODE_OPENAI_CHAT_COMPLETIONS  # 请求 API 模式
    thinking_param_enabled: bool = (
        True  # 是否发送 thinking_enabled 自动生成的 thinking 参数
    )
    thinking_enabled: bool = False  # 是否启用 thinking
    thinking_budget_tokens: int = 20000  # 思维预算 token 数量
    thinking_include_budget: bool = True  # 是否在请求中发送 budget_tokens
    thinking_tool_call_compat: bool = (
        True  # 思维链 + 工具调用兼容（本地回填 reasoning_content）
    )
    reasoning_content_replay: bool = True
    system_prompt_as_user: bool = False
    responses_tool_choice_compat: bool = (
        False  # Responses API 的 tool_choice 兼容模式（降级为字符串 required）
    )
    responses_force_stateless_replay: bool = False  # Responses API 续轮强制降级为 stateless replay（不使用 previous_response_id）
    prompt_cache_enabled: bool = True  # 是否启用自动 prompt_cache_key
    reasoning_enabled: bool = False  # 是否启用 reasoning.effort
    reasoning_effort: str = "medium"  # 自定义 effort；adaptive 原样透传
    stream_enabled: bool = False  # 是否对上游启用流式请求
    request_params: dict[str, Any] = field(default_factory=dict)
    group_models: list[GroupModelEntry] = field(default_factory=list)
    private_models: list[PrivateModelEntry] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.api_mode = normalize_api_mode(self.api_mode)

    def has_group_override(self, group_id: int | None) -> bool:
        return _find_group_model_entry(self.group_models, group_id) is not None

    def resolve_for_group(self, group_id: int | None) -> "VisionModelConfig":
        entry = _find_group_model_entry(self.group_models, group_id)
        if entry is None:
            return self
        return _build_llm_config_from_override_entry(self, entry)

    def has_private_override(self, user_id: int | None) -> bool:
        return _find_private_model_entry(self.private_models, user_id) is not None

    def resolve_for_private(self, user_id: int | None) -> "VisionModelConfig":
        entry = _find_private_model_entry(self.private_models, user_id)
        if entry is None:
            return self
        return _build_llm_config_from_override_entry(self, entry)


@dataclass
class SecurityModelConfig:
    """安全模型配置（用于防注入检测和注入后的回复生成）"""

    api_url: str
    api_key: str
    model_name: str
    max_tokens: int  # OpenAI 模式非正数时省略；Anthropic Messages 要求正整数
    use_proxy: bool = False
    context_window_tokens: int = 8192
    queue_interval_seconds: float = 1.0
    api_mode: str = API_MODE_OPENAI_CHAT_COMPLETIONS  # 请求 API 模式
    thinking_param_enabled: bool = (
        True  # 是否发送 thinking_enabled 自动生成的 thinking 参数
    )
    thinking_enabled: bool = False  # 是否启用 thinking
    thinking_budget_tokens: int = 0  # 思维预算 token 数量
    thinking_include_budget: bool = True  # 是否在请求中发送 budget_tokens
    thinking_tool_call_compat: bool = (
        True  # 思维链 + 工具调用兼容（本地回填 reasoning_content）
    )
    reasoning_content_replay: bool = True
    system_prompt_as_user: bool = False
    responses_tool_choice_compat: bool = (
        False  # Responses API 的 tool_choice 兼容模式（降级为字符串 required）
    )
    responses_force_stateless_replay: bool = False  # Responses API 续轮强制降级为 stateless replay（不使用 previous_response_id）
    prompt_cache_enabled: bool = True  # 是否启用自动 prompt_cache_key
    reasoning_enabled: bool = False  # 是否启用 reasoning.effort
    reasoning_effort: str = "medium"  # 自定义 effort；adaptive 原样透传
    stream_enabled: bool = False  # 是否对上游启用流式请求
    request_params: dict[str, Any] = field(default_factory=dict)
    group_models: list[GroupModelEntry] = field(default_factory=list)
    private_models: list[PrivateModelEntry] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.api_mode = normalize_api_mode(self.api_mode)

    def has_group_override(self, group_id: int | None) -> bool:
        return _find_group_model_entry(self.group_models, group_id) is not None

    def resolve_for_group(self, group_id: int | None) -> "SecurityModelConfig":
        entry = _find_group_model_entry(self.group_models, group_id)
        if entry is None:
            return self
        return _build_llm_config_from_override_entry(self, entry)

    def has_private_override(self, user_id: int | None) -> bool:
        return _find_private_model_entry(self.private_models, user_id) is not None

    def resolve_for_private(self, user_id: int | None) -> "SecurityModelConfig":
        entry = _find_private_model_entry(self.private_models, user_id)
        if entry is None:
            return self
        return _build_llm_config_from_override_entry(self, entry)


@dataclass
class EmbeddingModelConfig:
    """嵌入模型配置"""

    api_url: str
    api_key: str
    model_name: str
    use_proxy: bool = False
    context_window_tokens: int = 8192
    queue_interval_seconds: float = 0.0
    dimensions: int | None = None
    query_instruction: str = ""  # 查询端指令前缀（如 Qwen3-Embedding 需要）
    document_instruction: str = ""  # 文档端指令前缀（如 E5 系列需要 "passage: "）
    request_params: dict[str, Any] = field(default_factory=dict)


@dataclass
class EmbeddingFeatureOverride:
    """`[models.embedding.features.<name>]` 的按功能覆写配置。

    字段的哨兵值表示“继承 ``[models.embedding]`` 默认值”：

    - ``api_url`` / ``api_key`` / ``model_name`` / ``query_instruction`` /
      ``document_instruction``：空字符串表示继承；
    - ``use_proxy``：``None`` 表示继承；
    - ``context_window_tokens``：``<=0`` 表示继承；
    - ``queue_interval_seconds``：``<0`` 表示继承（``0`` 为请求到达立即发车）；
    - ``dimensions``：``<0`` 表示继承（``0`` 为模型默认维度）；
    - ``request_params``：按 key 合并到默认配置之上，同名以本表为准。

    ``use_default=True`` 时整段忽略，直接使用默认配置。
    """

    use_default: bool = True
    api_url: str = ""
    api_key: str = ""
    model_name: str = ""
    use_proxy: bool | None = None
    context_window_tokens: int = 0
    queue_interval_seconds: float = -1.0
    dimensions: int = -1
    query_instruction: str = ""
    document_instruction: str = ""
    request_params: dict[str, Any] = field(default_factory=dict)

    def resolve(self, default: EmbeddingModelConfig) -> EmbeddingModelConfig:
        """把覆写合并到默认配置上，返回该功能实际生效的 embedding 配置。"""
        if self.use_default:
            return default
        request_params = dict(default.request_params)
        request_params.update(self.request_params)
        return replace(
            default,
            api_url=self.api_url or default.api_url,
            api_key=self.api_key or default.api_key,
            model_name=self.model_name or default.model_name,
            use_proxy=default.use_proxy if self.use_proxy is None else self.use_proxy,
            context_window_tokens=(
                default.context_window_tokens
                if self.context_window_tokens <= 0
                else self.context_window_tokens
            ),
            queue_interval_seconds=(
                default.queue_interval_seconds
                if self.queue_interval_seconds < 0
                else self.queue_interval_seconds
            ),
            dimensions=(
                default.dimensions if self.dimensions < 0 else (self.dimensions or None)
            ),
            query_instruction=self.query_instruction or default.query_instruction,
            document_instruction=(
                self.document_instruction or default.document_instruction
            ),
            request_params=request_params,
        )


@dataclass
class RerankModelConfig:
    """重排模型配置"""

    api_url: str
    api_key: str
    model_name: str
    use_proxy: bool = False
    context_window_tokens: int = 8192
    queue_interval_seconds: float = 0.0
    query_instruction: str = ""  # 查询端指令前缀（如部分 rerank 模型需要）
    request_params: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentModelConfig:
    """Agent 模型配置（用于执行 agents）"""

    api_url: str
    api_key: str
    model_name: str
    max_tokens: int = 4096  # OpenAI 模式非正数时省略；Anthropic Messages 要求正整数
    use_proxy: bool = False
    context_window_tokens: int = 8192
    queue_interval_seconds: float = 1.0
    api_mode: str = API_MODE_OPENAI_CHAT_COMPLETIONS  # 请求 API 模式
    thinking_param_enabled: bool = (
        True  # 是否发送 thinking_enabled 自动生成的 thinking 参数
    )
    thinking_enabled: bool = False  # 是否启用 thinking
    thinking_budget_tokens: int = 0  # 思维预算 token 数量
    thinking_include_budget: bool = True  # 是否在请求中发送 budget_tokens
    thinking_tool_call_compat: bool = (
        True  # 思维链 + 工具调用兼容（本地回填 reasoning_content）
    )
    reasoning_content_replay: bool = True
    system_prompt_as_user: bool = False
    responses_tool_choice_compat: bool = (
        False  # Responses API 的 tool_choice 兼容模式（降级为字符串 required）
    )
    responses_force_stateless_replay: bool = False  # Responses API 续轮强制降级为 stateless replay（不使用 previous_response_id）
    prompt_cache_enabled: bool = True  # 是否启用自动 prompt_cache_key
    reasoning_enabled: bool = False  # 是否启用 reasoning.effort
    reasoning_effort: str = "medium"  # 自定义 effort；adaptive 原样透传
    stream_enabled: bool = False  # 是否对上游启用流式请求
    request_params: dict[str, Any] = field(default_factory=dict)
    pool: ModelPool | None = None  # 模型池配置
    group_models: list[GroupModelEntry] = field(default_factory=list)
    private_models: list[PrivateModelEntry] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.api_mode = normalize_api_mode(self.api_mode)

    def has_group_override(self, group_id: int | None) -> bool:
        return _find_group_model_entry(self.group_models, group_id) is not None

    def resolve_for_group(self, group_id: int | None) -> "AgentModelConfig":
        entry = _find_group_model_entry(self.group_models, group_id)
        if entry is None:
            return self
        return _build_llm_config_from_override_entry(self, entry)

    def has_private_override(self, user_id: int | None) -> bool:
        return _find_private_model_entry(self.private_models, user_id) is not None

    def resolve_for_private(self, user_id: int | None) -> "AgentModelConfig":
        entry = _find_private_model_entry(self.private_models, user_id)
        if entry is None:
            return self
        return _build_llm_config_from_override_entry(self, entry)


@dataclass
class SearchModelConfig:
    """联网搜索模型配置（供 ai_search 使用，需配置支持联网搜索的模型）"""

    api_url: str
    api_key: str
    model_name: str
    max_tokens: int = 8192  # OpenAI 模式非正数时省略；Anthropic Messages 要求正整数
    use_proxy: bool = False
    context_window_tokens: int = 8192
    queue_interval_seconds: float = 1.0
    api_mode: str = API_MODE_OPENAI_CHAT_COMPLETIONS
    thinking_param_enabled: bool = (
        True  # 是否发送 thinking_enabled 自动生成的 thinking 参数
    )
    thinking_enabled: bool = False  # 是否启用 thinking
    thinking_budget_tokens: int = 20000  # 思维预算 token 数量
    thinking_include_budget: bool = True  # 是否在请求中发送 budget_tokens
    thinking_tool_call_compat: bool = True
    reasoning_content_replay: bool = True
    system_prompt_as_user: bool = False
    responses_tool_choice_compat: bool = False
    responses_force_stateless_replay: bool = False
    prompt_cache_enabled: bool = True  # 是否启用自动 prompt_cache_key
    reasoning_enabled: bool = False  # 是否启用 reasoning.effort
    reasoning_effort: str = "medium"  # 自定义 effort；adaptive 原样透传
    stream_enabled: bool = False  # 是否对上游启用流式请求
    request_params: dict[str, Any] = field(default_factory=dict)
    group_models: list[GroupModelEntry] = field(default_factory=list)
    private_models: list[PrivateModelEntry] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.api_mode = normalize_api_mode(self.api_mode)

    def has_group_override(self, group_id: int | None) -> bool:
        return _find_group_model_entry(self.group_models, group_id) is not None

    def resolve_for_group(self, group_id: int | None) -> "SearchModelConfig":
        entry = _find_group_model_entry(self.group_models, group_id)
        if entry is None:
            return self
        return _build_llm_config_from_override_entry(self, entry)

    def has_private_override(self, user_id: int | None) -> bool:
        return _find_private_model_entry(self.private_models, user_id) is not None

    def resolve_for_private(self, user_id: int | None) -> "SearchModelConfig":
        entry = _find_private_model_entry(self.private_models, user_id)
        if entry is None:
            return self
        return _build_llm_config_from_override_entry(self, entry)


@dataclass
class ImageGenModelConfig:
    """生图模型配置（放在 [models] 下，与 chat/vision 平级）

    空字符串 api_key/api_url 会在 handler 中降级到主模型配置。
    """

    api_url: str = ""
    api_key: str = ""
    model_name: str = ""
    use_proxy: bool = False
    context_window_tokens: int = 0
    request_params: dict[str, Any] = field(default_factory=dict)


@dataclass
class ImageGenConfig:
    """生图工具配置

    provider:
      - "xingzhige": 使用免费星之阁 API（api_xingzhige_base_url）
      - "models": 使用 [models.image_gen] 配置的 OpenAI 兼容接口

    OpenAI 兼容参数（openai_size/quality/style）空字符串不传，由上游 API 使用默认值。
    """

    # 生图 provider: "xingzhige" | "models"
    provider: str = "xingzhige"
    use_proxy: bool = False
    # xingzhige 模式下的默认图片比例
    xingzhige_size: str = "1:1"
    # models 模式下的 OpenAI 兼容参数（空字符串表示不传该字段）
    openai_size: str = ""
    openai_quality: str = ""
    openai_style: str = ""
    # models 模式请求超时（秒）
    openai_timeout: float = 120.0


@dataclass
class NagaConfig:
    """Naga 集成配置

    面向与 NagaAgent 对接的高级场景，普通用户不建议开启。

    开关分层：
    - ``features.nagaagent_mode_enabled`` — 进程总闸：是否具备 NagaAgent AI 能力
    - ``naga.enabled`` — 进程总闸：是否启用外部网关集成
    - ``naga.mode`` + 群/私聊名单 — 会话级策略（对齐 ``[access]``）

    可单独开启 ``nagaagent_mode_enabled`` 获得 NagaAgent 解答能力，
    无需启用外部回调联动。
    """

    enabled: bool = False
    api_url: str = ""
    api_key: str = ""
    use_proxy: bool = False
    moderation_enabled: bool = True
    # 会话级访问控制：off / blacklist / allowlist（语义对齐 [access]）
    mode: str = "off"
    allowed_group_ids: frozenset[int] = field(default_factory=frozenset)
    blocked_group_ids: frozenset[int] = field(default_factory=frozenset)
    allowed_private_ids: frozenset[int] = field(default_factory=frozenset)
    blocked_private_ids: frozenset[int] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        normalized = str(self.mode or "off").strip().lower()
        if normalized not in {"off", "blacklist", "allowlist"}:
            normalized = "off"
        object.__setattr__(self, "mode", normalized)
        object.__setattr__(
            self, "allowed_group_ids", frozenset(int(x) for x in self.allowed_group_ids)
        )
        object.__setattr__(
            self, "blocked_group_ids", frozenset(int(x) for x in self.blocked_group_ids)
        )
        object.__setattr__(
            self,
            "allowed_private_ids",
            frozenset(int(x) for x in self.allowed_private_ids),
        )
        object.__setattr__(
            self,
            "blocked_private_ids",
            frozenset(int(x) for x in self.blocked_private_ids),
        )

    def group_denied_reason(self, group_id: int) -> str | None:
        """群聊 Naga 会话策略拒绝原因。

        返回:
            - ``"blacklist"``: 命中 blocked_group_ids
            - ``"allowlist"``: allowlist 模式下名单为空，或不在 allowed_group_ids
            - ``None``: 允许

        allowlist 说明（较 ``[access]`` 更严格）:
            - ``allowed_group_ids`` 为空表示拒绝全部群（fail closed）
            - 名单非空时，仅名单内的群允许
        """
        gid = int(group_id)
        if self.mode == "off":
            return None
        if self.mode == "blacklist":
            if gid in self.blocked_group_ids:
                return "blacklist"
            return None
        # allowlist：空名单 = 拒绝全部
        if not self.allowed_group_ids:
            return "allowlist"
        if gid not in self.allowed_group_ids:
            return "allowlist"
        return None

    def private_denied_reason(
        self, user_id: int, *, is_superadmin: bool = False
    ) -> str | None:
        """私聊 Naga 会话策略拒绝原因。

        当 ``is_superadmin=True`` 时绕过私聊名单（调用方传入；当前网关/AI
        策略路径对超管固定传 True，无独立 naga 配置开关）。

        返回:
            - ``"blacklist"``: 命中 blocked_private_ids
            - ``"allowlist"``: allowlist 模式下名单为空，或不在 allowed_private_ids
            - ``None``: 允许

        allowlist 说明（较 ``[access]`` 更严格）:
            - ``allowed_private_ids`` 为空表示拒绝全部私聊（fail closed）
            - 名单非空时，仅名单内的用户允许
        """
        if is_superadmin:
            return None
        uid = int(user_id)
        if self.mode == "off":
            return None
        if self.mode == "blacklist":
            if uid in self.blocked_private_ids:
                return "blacklist"
            return None
        # allowlist：空名单 = 拒绝全部
        if not self.allowed_private_ids:
            return "allowlist"
        if uid not in self.allowed_private_ids:
            return "allowlist"
        return None

    def is_group_allowed(self, group_id: int) -> bool:
        """群聊是否通过 Naga 会话名单策略。"""
        return self.group_denied_reason(group_id) is None

    def is_private_allowed(self, user_id: int, *, is_superadmin: bool = False) -> bool:
        """私聊是否通过 Naga 会话名单策略。"""
        return self.private_denied_reason(user_id, is_superadmin=is_superadmin) is None


@dataclass
class CognitiveConfig:
    """认知记忆系统配置"""

    enabled: bool = True
    # 史官改写时 bot 自身的称呼（仅影响认知记忆事件文本，不影响主提示词）
    bot_name: str = "Undefined"
    vector_store_path: str = "data/cognitive/chromadb"
    vector_store_scheduler_foreground_burst: int = 8
    queue_path: str = "data/cognitive/queues"
    profiles_path: str = "data/cognitive/profiles"
    auto_top_k: int = 3
    # 自动注入检索时每个 scope 的候选扩展倍数（最终候选≈auto_top_k*该值）。
    # Candidate expansion multiplier per scope for auto retrieval (candidates ~= auto_top_k * this value).
    auto_scope_candidate_multiplier: int = 2
    # 群聊自动检索中，当前群命中条目的额外权重系数（>1 更偏向当前群）。
    # Extra score multiplier for current-group hits in group auto retrieval (>1 favors current group).
    auto_current_group_boost: float = 1.15
    # 私聊自动检索中，当前私聊命中条目的额外权重系数（>1 更偏向当前私聊）。
    # Extra score multiplier for current-private hits in private auto retrieval (>1 favors current private chat).
    auto_current_private_boost: float = 1.25
    enable_rerank: bool = True
    # When cognitive is enabled, also inject last N end action summaries as short-term working memory.
    # 0 disables this injection.
    recent_end_summaries_inject_k: int = 30
    time_decay_enabled: bool = True
    time_decay_half_life_days_auto: float = 14.0
    time_decay_half_life_days_tool: float = 60.0
    time_decay_boost: float = 0.2
    time_decay_min_similarity: float = 0.35
    tool_default_top_k: int = 12
    profile_top_k: int = 8
    poll_interval_seconds: float = 1.0
    stale_job_timeout_seconds: float = 300.0
    profile_revision_keep: int = 5
    failed_max_age_days: int = 30
    failed_max_files: int = 500
    failed_cleanup_interval: int = 100
    rerank_candidate_multiplier: int = 3
    job_max_retries: int = 3
    # Historian reference context shaping.
    # Number of recent messages attached to historian jobs for disambiguation.
    historian_recent_messages_inject_k: int = 12
    # Max characters per recent message line attached to historian jobs.
    historian_recent_message_line_max_len: int = 240
    # Max characters for the current source message attached to historian jobs.
    historian_source_message_max_len: int = 800
    # Historian worker 同时在途处理的任务上限。
    historian_max_concurrency: int = 4


@dataclass
class MemeConfig:
    """表情包库配置。"""

    enabled: bool = True
    query_default_mode: str = "hybrid"
    max_source_image_bytes: int = 500 * 1024
    blob_dir: str = "data/memes/blobs"
    preview_dir: str = "data/memes/previews"
    db_path: str = "data/memes/memes.sqlite3"
    vector_store_path: str = "data/memes/chromadb"
    queue_path: str = "data/memes/queues"
    max_items: int = 10000
    max_total_bytes: int = 5 * 1024 * 1024 * 1024
    allow_gif: bool = True
    auto_ingest_group: bool = True
    auto_ingest_private: bool = True
    keyword_top_k: int = 30
    semantic_top_k: int = 30
    rerank_top_k: int = 20
    worker_max_concurrency: int = 4
    gif_analysis_mode: str = "grid"
    gif_analysis_frames: int = 6


@dataclass
class MessageBatcherConfig:
    """同 sender 短时多消息合并器配置。

    将同一 sender 在 ``window_seconds`` 内连续发送的消息合并到同一轮 AI 触发，
    避免重复回复 / 行为打架。详见 ``services/message_batcher.py``。
    """

    enabled: bool = True
    window_seconds: float = 5.0
    strategy: str = "extend"  # extend | fixed
    max_window_seconds: float = 30.0
    max_messages_per_batch: int = 0  # 0 = 不限制
    group_enabled: bool = True
    private_enabled: bool = True
    flush_on_command: bool = False
    # 投机预发送：在 window_seconds 静默达到 pre_send_seconds（< window_seconds）时，
    # 提前把当前批次发给 LLM 抢时间；若 LLM 出结果前又来新消息，则取消该投机调用并重新计时。
    # 设为 0 或 >= window_seconds 时关闭投机模式（行为退化为旧版：仅 window_seconds 触发）。
    pre_send_seconds: float = 0.0
    # 投机调用已发出过消息后再来新消息时是否仍取消该调用：
    # false（默认安全）— LLM 已经发出消息就不再取消，新消息开新 batch；
    # true  — 仍取消（可能导致重复发送，仅在极端场景启用）。
    allow_cancel_after_send: bool = False


@dataclass
class AutomationsConfig:
    """条件驱动自动化（青春版工作流）配置。"""

    enabled: bool = True
    max_nodes: int = 30
    max_concurrent: int = 16
    node_timeout_seconds: float = 600.0
    workflow_timeout_seconds: float = 1200.0
    blank_llm_max_iterations: int = 100
    loop_max_iterations: int = 25
    default_cooldown_seconds: int = 0


@dataclass
class ReplyJudgeReviewerEntry:
    """回复评审团中的单个评审员条目。"""

    config: AgentModelConfig
    name: str = ""
    count: int | None = None
    group_ids: tuple[int, ...] = ()


@dataclass
class ReplyJudgeConfig:
    """回复评审团与静默记忆提取配置。"""

    enabled: bool = False
    mode: str = "off"
    allowed_group_ids: list[int] = field(default_factory=list)
    blocked_group_ids: list[int] = field(default_factory=list)
    reviewer_count: int = 2
    silence_pass_percent: float = 100.0
    queue_interval_seconds: float = 1.0
    timeout_seconds: float = 30.0
    max_tool_iterations: int = 2
    recent_messages_limit: int = 12
    silent_memory_queue_interval_seconds: float | None = None
    silent_memory_timeout_seconds: float = 45.0
    silent_memory_max_tool_iterations: int = 3

    def is_group_allowed(self, group_id: int) -> bool:
        """群聊是否允许启用回复评审与静默记忆提取（对齐 [access] 语义）。"""
        return is_id_allowed_by_mode(
            group_id,
            mode=self.mode,
            allowed_ids=self.allowed_group_ids,
            blocked_ids=self.blocked_group_ids,
        )


@dataclass
class MessagePolishConfig:
    """外发消息人格润色配置。"""

    enabled: bool = False
    mode: str = "off"
    allowed_group_ids: list[int] = field(default_factory=list)
    blocked_group_ids: list[int] = field(default_factory=list)
    allowed_private_ids: list[int] = field(default_factory=list)
    blocked_private_ids: list[int] = field(default_factory=list)
    queue_interval_seconds: float | None = None
    timeout_seconds: float = 30.0
    max_tool_iterations: int = 2
    recent_messages_limit: int = 8

    def is_group_allowed(self, group_id: int) -> bool:
        """群聊是否允许启用外发消息人格润色（对齐 [access] 语义）。"""
        return is_id_allowed_by_mode(
            group_id,
            mode=self.mode,
            allowed_ids=self.allowed_group_ids,
            blocked_ids=self.blocked_group_ids,
        )

    def is_private_allowed(self, user_id: int) -> bool:
        """私聊是否允许启用外发消息人格润色（对齐 [access] 语义）。"""
        return is_id_allowed_by_mode(
            user_id,
            mode=self.mode,
            allowed_ids=self.allowed_private_ids,
            blocked_ids=self.blocked_private_ids,
        )


@dataclass
class PromptSystemInfoConfig:
    """Prompt 中的运行系统信息注入配置。"""

    enabled: bool = False
    show_os: bool = True
    show_runtime: bool = True
    show_host: bool = True
    show_cpu: bool = True
    show_cpu_usage: bool = True
    show_memory: bool = True
    show_swap: bool = True
    show_disks: bool = True
    show_network: bool = True
    show_process: bool = True
    show_uptime: bool = True


@dataclass
class RenderCacheConfig:
    """HTML 渲染结果缓存配置。

    缓存单例由 :func:`Undefined.utils.render_cache.get_render_cache` 加载，
    在程序退出时通过 :func:`close_render_cache` 强制刷盘。
    """

    enabled: bool = True
    max_entries: int = 50
    max_size_mb: int = 50
    flush_interval_seconds: float = 2.0


@dataclass
class APIConfig:
    """主进程 OpenAPI/Runtime API 配置"""

    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 8788
    auth_key: str = "changeme"
    openapi_enabled: bool = True
    tool_invoke_enabled: bool = False
    tool_invoke_expose: str = "tools+toolsets"
    tool_invoke_allowlist: list[str] = field(default_factory=list)
    tool_invoke_denylist: list[str] = field(default_factory=list)
    tool_invoke_timeout: int = 120
    tool_invoke_callback_timeout: int = 10
    tool_invoke_callback_use_proxy: bool = False

    @property
    def loopback_url(self) -> str:
        """同机代理用的回环 URL（通配地址映射到 127.0.0.1 / ::1）。"""
        host = self.host
        if not host:
            host = "127.0.0.1"
        else:
            try:
                addr = ip_address(host)
            except ValueError:
                pass  # 域名，原样
            else:
                if addr.is_unspecified:
                    host = "127.0.0.1" if addr.version == 4 else "::1"
        return f"http://{format_netloc(host, self.port)}"

    @property
    def display_url(self) -> str:
        """用于日志和展示的格式化 URL（保留原始 host，仅处理 IPv6 方括号）。"""
        return f"http://{format_netloc(self.host or '0.0.0.0', self.port)}"


@dataclass
class WeixinConfig:
    """微信 iLink 私聊接入配置。"""

    enabled: bool = False
    state_dir: str = "data/weixin"
    long_poll_timeout_seconds: float = 35.0
    stale_token_pause_seconds: float = 3600.0
    retry_delay_seconds: float = 2.0
    failure_backoff_seconds: float = 30.0
    failures_before_backoff: int = 3
    media_max_size_mb: int = 100
    media_upload_attempts: int = 3
    media_upload_concurrency: int = 3
    multi_item_messages_enabled: bool = True
    multi_item_max_items: int = 10
    login_session_ttl_seconds: float = 300.0
    privileged_confirmation_ttl_seconds: float = 300.0
    pending_max_records: int = 100
    audit_max_records: int = 1000
