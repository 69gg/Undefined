"""Summary generation helpers."""

from __future__ import annotations

import logging
from string import Formatter
from typing import Any

import aiofiles

from Undefined.ai.llm import ModelRequester
from Undefined.ai.parsing import extract_choices_content
from Undefined.ai.tokens import TokenCounter
from Undefined.ai.transports import API_MODE_ANTHROPIC_MESSAGES, get_api_mode
from Undefined.config import AgentModelConfig, ChatModelConfig
from Undefined.utils.logging import log_debug_json
from Undefined.utils.resources import read_text_resource

logger = logging.getLogger(__name__)

_SUMMARY_FIXED_OVERHEAD_TOKENS = 512


def _resolve_summary_max_tokens(model_config: Any, default: int = 8192) -> int:
    raw = getattr(model_config, "max_tokens", default)
    if raw is None or isinstance(raw, bool):
        resolved = default
    else:
        resolved = int(raw)
    if get_api_mode(model_config) == API_MODE_ANTHROPIC_MESSAGES and resolved <= 0:
        return default
    return resolved


def _template_fields(template: str) -> list[str]:
    fields: list[str] = []
    try:
        for _, field_name, _, _ in Formatter().parse(template):
            if field_name:
                fields.append(field_name)
    except ValueError:
        return []
    return fields


class SummaryService:
    def __init__(
        self,
        requester: ModelRequester,
        chat_config: ChatModelConfig | AgentModelConfig,
        token_counter: TokenCounter,
        summarize_prompt_path: str = "res/prompts/summarize.txt",
        merge_prompt_path: str = "res/prompts/merge_summaries.txt",
        title_prompt_path: str = "res/prompts/generate_title.txt",
        message_summary_prompt_path: str = "res/prompts/message_summary.txt",
        message_merge_prompt_path: str = "res/prompts/merge_message_summaries.txt",
    ) -> None:
        self._requester = requester
        self._chat_config = chat_config
        self._token_counter = token_counter
        self._summarize_prompt_path = summarize_prompt_path
        self._merge_prompt_path = merge_prompt_path
        self._title_prompt_path = title_prompt_path
        self._message_summary_prompt_path = message_summary_prompt_path
        self._message_merge_prompt_path = message_merge_prompt_path

    async def _load_message_summary_prompt(self) -> str:
        try:
            return read_text_resource(self._message_summary_prompt_path)
        except Exception:
            async with aiofiles.open(
                self._message_summary_prompt_path, "r", encoding="utf-8"
            ) as f:
                return await f.read()

    async def build_message_summary_messages(
        self,
        messages_text: str,
        instruction: str = "",
    ) -> list[dict[str, str]]:
        system_prompt = await self._load_message_summary_prompt()
        cleaned_instruction = instruction.strip() or "请总结下方聊天记录。"
        user_content = (
            "【总结任务】\n"
            f"{cleaned_instruction}\n\n"
            "【原始聊天记录】\n"
            "以下 XML 是唯一信息来源。每条 <message> 代表一条消息，正文在 <content> 内；"
            "只能依据这些内容总结，不得编造、推测或补全。\n\n"
            f"{messages_text.strip()}\n\n"
            "【输出要求】\n"
            "直接输出总结正文，不要复述 XML，不要输出任务说明或过程描述。"
        )
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

    async def _load_message_merge_prompt(self) -> str:
        try:
            return read_text_resource(self._message_merge_prompt_path)
        except Exception:
            async with aiofiles.open(
                self._message_merge_prompt_path, "r", encoding="utf-8"
            ) as f:
                return await f.read()

    async def build_message_merge_messages(
        self, summaries: list[str]
    ) -> list[dict[str, str]]:
        segments = [f"分段 {i + 1}:\n{s.strip()}" for i, s in enumerate(summaries)]
        segments_text = "\n---\n".join(segments)
        system_prompt = await self._load_message_summary_prompt()
        merge_prompt = await self._load_message_merge_prompt()
        user_content = f"{merge_prompt.rstrip()}\n\n{segments_text}"
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

    def _resolve_context_window_tokens(self, model_config: Any = None) -> int:
        active_cfg = model_config or self._chat_config
        configured = int(getattr(active_cfg, "context_window_tokens", 8192))
        return max(1, configured)

    async def resolve_message_input_budget(
        self, instruction: str = "", *, model_config: Any = None
    ) -> int:
        """Estimate how many input tokens are available for raw chat history text."""
        active_cfg = model_config or self._chat_config
        system_prompt = await self._load_message_summary_prompt()
        output_reserve = max(512, int(getattr(active_cfg, "max_tokens", 4096)))
        prompt_overhead = (
            self._token_counter.count(system_prompt)
            + self._token_counter.count(instruction)
            + _SUMMARY_FIXED_OVERHEAD_TOKENS
        )
        budget = (
            self._resolve_context_window_tokens(active_cfg)
            - output_reserve
            - prompt_overhead
        )
        return max(1024, budget)

    async def summarize_chat(
        self,
        messages: str,
        context: str = "",
        *,
        model_config: Any = None,
    ) -> str:
        """对聊天记录进行总结

        参数:
            messages: 待总结的聊天记录文本
            context: 前文摘要背景信息 (可选)

        返回:
            总结出的文本内容
        """
        try:
            system_prompt = read_text_resource(self._summarize_prompt_path)
        except Exception:
            async with aiofiles.open(
                self._summarize_prompt_path, "r", encoding="utf-8"
            ) as f:
                system_prompt = await f.read()
        logger.debug(
            "[总结] summarize_prompt_len=%s path=%s",
            len(system_prompt),
            self._summarize_prompt_path,
        )

        user_message = messages
        if context:
            user_message = f"前文摘要：\n{context}\n\n当前对话记录：\n{messages}"

        active_cfg = model_config or self._chat_config
        try:
            result = await self._requester.request(
                model_config=active_cfg,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_message},
                ],
                max_tokens=_resolve_summary_max_tokens(active_cfg),
                call_type="summarize",
            )
            content = extract_choices_content(result)
            logger.info(f"[总结] 生成完成, length={len(content)}")
            if logger.isEnabledFor(logging.DEBUG):
                log_debug_json(logger, "[总结] 输出内容", content)
            return content
        except Exception as exc:
            logger.exception(f"[总结] 聊天记录总结失败: {exc}")
            return f"总结失败: {exc}"

    async def build_merge_messages(self, summaries: list[str]) -> list[dict[str, str]]:
        segments = [f"分段 {i + 1}:\n{s}" for i, s in enumerate(summaries)]
        segments_text = "---".join(segments)
        logger.debug(
            "[总结] merge_segments=%s total_len=%s", len(segments), len(segments_text)
        )

        try:
            prompt = read_text_resource(self._merge_prompt_path)
        except Exception:
            async with aiofiles.open(
                self._merge_prompt_path, "r", encoding="utf-8"
            ) as f:
                prompt = await f.read()
        logger.debug(
            "[总结] merge_prompt_len=%s path=%s",
            len(prompt),
            self._merge_prompt_path,
        )
        prompt += segments_text
        return [{"role": "user", "content": prompt}]

    async def merge_summaries(
        self,
        summaries: list[str],
        *,
        model_config: Any = None,
    ) -> str:
        """将多个分段总结整合为一个最终总结

        参数:
            summaries: 分段总结列表

        返回:
            合并后的最终总结
        """
        if len(summaries) == 1:
            return summaries[0]

        messages = await self.build_merge_messages(summaries)
        active_cfg = model_config or self._chat_config

        try:
            result = await self._requester.request(
                model_config=active_cfg,
                messages=messages,
                max_tokens=_resolve_summary_max_tokens(active_cfg),
                call_type="merge_summaries",
            )
            content = extract_choices_content(result)
            if logger.isEnabledFor(logging.DEBUG):
                log_debug_json(logger, "[总结] 合并输出", content)
            return content
        except Exception as exc:
            logger.exception(f"合并总结失败: {exc}")
            return "\n\n---\n\n".join(summaries)

    def _split_text_by_tokens(self, text: str, max_tokens: int) -> list[str]:
        if max_tokens <= 0:
            return [text] if text else []
        if self._token_counter.count(text) <= max_tokens:
            return [text]

        parts: list[str] = []
        start = 0
        text_len = len(text)
        while start < text_len:
            lo = start + 1
            hi = text_len
            best = start + 1
            while lo <= hi:
                mid = (lo + hi) // 2
                segment = text[start:mid]
                if self._token_counter.count(segment) <= max_tokens:
                    best = mid
                    lo = mid + 1
                else:
                    hi = mid - 1
            if best <= start:
                best = min(start + 1, text_len)
            parts.append(text[start:best])
            start = best
        return parts

    def split_messages_by_tokens(self, messages: str, max_tokens: int) -> list[str]:
        """按 token 限制切分长消息

        参数:
            messages: 原始消息文本
            max_tokens: 最大允许的 token 数

        返回:
            切分后的消息段列表
        """
        effective_max = max(256, max_tokens - 500)
        lines = messages.split("\n")
        chunks: list[str] = []
        current_chunk: list[str] = []
        current_tokens = 0

        for line in lines:
            for segment in self._split_text_by_tokens(line, effective_max):
                segment_tokens = self._token_counter.count(segment)
                if current_tokens + segment_tokens > effective_max and current_chunk:
                    chunks.append("\n".join(current_chunk))
                    current_chunk = []
                    current_tokens = 0

                current_chunk.append(segment)
                current_tokens += segment_tokens

        if current_chunk:
            chunks.append("\n".join(current_chunk))

        return chunks

    async def generate_title(
        self,
        summary: str,
        *,
        model_config: Any = None,
    ) -> str:
        """根据总结内容生成标题

        参数:
            summary: 总结文本

        返回:
            生成的简短标题
        """
        summary_text = summary[:2000]
        prompt_template = (
            "请根据以下 Bug 修复分析报告，生成一个简短、准确的标题（不超过 20 字），用于 FAQ 索引。\n"
            "只返回标题文本，不要包含任何前缀或引号。\n\n"
            "分析报告：\n{summary}"
        )

        logger.debug(
            "[总结] 开始生成标题: summary_len=%s truncated_len=%s",
            len(summary),
            len(summary_text),
        )

        try:
            loaded_prompt_template = read_text_resource(self._title_prompt_path).strip()
            if loaded_prompt_template:
                prompt_template = loaded_prompt_template
                logger.debug(
                    "[总结] 使用标题提示词文件: path=%s len=%s fields=%s",
                    self._title_prompt_path,
                    len(prompt_template),
                    _template_fields(prompt_template),
                )
        except Exception:
            try:
                async with aiofiles.open(
                    self._title_prompt_path, "r", encoding="utf-8"
                ) as f:
                    loaded_prompt_template = (await f.read()).strip()
                if loaded_prompt_template:
                    prompt_template = loaded_prompt_template
                    logger.debug(
                        "[总结] 使用标题提示词文件(异步兜底): path=%s len=%s fields=%s",
                        self._title_prompt_path,
                        len(prompt_template),
                        _template_fields(prompt_template),
                    )
            except Exception:
                logger.debug(
                    "[总结] 标题提示词读取失败，使用内置模板: %s",
                    self._title_prompt_path,
                )

        try:
            template_fields = _template_fields(prompt_template)
            if "summary" not in template_fields:
                logger.warning(
                    "[总结] 标题提示词缺少 {summary} 占位符: path=%s fields=%s",
                    self._title_prompt_path,
                    template_fields,
                )
            prompt = prompt_template.format(summary=summary_text)
            logger.debug(
                "[总结] 标题模板渲染成功: fields=%s prompt_len=%s",
                template_fields,
                len(prompt),
            )
        except Exception:
            logger.warning(
                "[总结] 标题模板渲染失败，回退内置模板: path=%s fields=%s",
                self._title_prompt_path,
                _template_fields(prompt_template),
            )
            prompt = (
                "请根据以下 Bug 修复分析报告，生成一个简短、准确的标题（不超过 20 字），用于 FAQ 索引。\n"
                "只返回标题文本，不要包含任何前缀或引号。\n\n"
                "分析报告：\n" + summary_text
            )

        active_cfg = model_config or self._chat_config
        try:
            result = await self._requester.request(
                model_config=active_cfg,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=100,
                call_type="generate_title",
            )
            title = extract_choices_content(result).strip()
            logger.debug("[总结] 标题生成完成: title_len=%s", len(title))
            return title
        except Exception as exc:
            logger.exception(f"生成标题失败: {exc}")
            return "未命名问题"
