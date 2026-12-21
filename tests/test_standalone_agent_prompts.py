"""独立智能体提示词契约测试（reply_judge / silent_memory / message_polish）。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import pytest

REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
PROMPTS_DIR: Final[Path] = REPO_ROOT / "res" / "prompts"

#: 与 tests/test_prompt_structure.py 保持一致的禁用文本工具协议标记。
FORBIDDEN_TOOL_PROTOCOL_MARKERS: Final[tuple[str, ...]] = (
    '{"tool"',
    "<tool name=",
    "<tool_execution>",
    "<function_calls>",
    "<invoke name=",
    "<function=",
    "<parameter=",
    " params=",
    " parameters=",
)

_TOP_SECTION: Final[re.Pattern[str]] = re.compile(
    r"^  <(?!/)([a-zA-Z_][\w.-]*)(?:\s|>)", re.MULTILINE
)
_TAG: Final[re.Pattern[str]] = re.compile(r"</?([a-zA-Z_][\w.-]*)(?:\s[^>]*)?/?>")

REPLY_JUDGE_PROMPT: Final[Path] = PROMPTS_DIR / "reply_judge.xml"
SILENT_MEMORY_PROMPT: Final[Path] = PROMPTS_DIR / "silent_memory.xml"
MESSAGE_POLISH_PROMPT: Final[Path] = PROMPTS_DIR / "message_polish.xml"

STANDALONE_PROMPTS: Final[tuple[tuple[Path, tuple[str, ...]], ...]] = (
    (
        REPLY_JUDGE_PROMPT,
        (
            "history_archive",
            "current_input_batch",
            "submit_reply_judge_decision",
            "should_reply",
            "Undefined",
        ),
    ),
    (
        SILENT_MEMORY_PROMPT,
        (
            "history_archive",
            "current_input_batch",
            "submit_silent_memory",
            "observations",
            "QQ号",
            "group:",
            "Undefined",
        ),
    ),
    (
        MESSAGE_POLISH_PROMPT,
        (
            "history_archive",
            "current_input_batch",
            "outbound_draft",
            "⟦U_KEEP_",
            "qq_group",
            "wechat",
            "webui",
            "Undefined",
        ),
    ),
)


def _read_prompt(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _top_sections(path: Path) -> list[str]:
    return [m.group(1) for m in _TOP_SECTION.finditer(_read_prompt(path))]


def _standalone_section_closers(path: Path) -> list[str]:
    closers: list[str] = []
    for line in _read_prompt(path).splitlines():
        match = re.fullmatch(r"  </([a-zA-Z_][\w.-]*)>", line)
        if match:
            closers.append(match.group(1))
    return closers


def _count_tag_mismatches(path: Path) -> int:
    stack: list[str] = []
    mismatches = 0
    for line in _read_prompt(path).splitlines():
        for match in _TAG.finditer(line):
            raw, tag = match.group(0), match.group(1)
            if raw.startswith("</"):
                if stack and stack[-1] == tag:
                    stack.pop()
                else:
                    mismatches += 1
            elif not raw.endswith("/>"):
                stack.append(tag)
    return mismatches


@pytest.mark.parametrize(
    "path", (REPLY_JUDGE_PROMPT, SILENT_MEMORY_PROMPT, MESSAGE_POLISH_PROMPT)
)
def test_standalone_prompt_exists_and_has_substantive_length(path: Path) -> None:
    """独立提示词文件必须存在、非空且行数合理（大于 50 行）。"""
    assert path.is_file(), f"缺少提示词文件：{path}"
    text = _read_prompt(path)
    assert text.strip(), f"{path.name} 内容为空"
    line_count = len(text.splitlines())
    assert line_count > 50, f"{path.name} 行数过少：{line_count}（应大于 50 行）"


@pytest.mark.parametrize(
    "path", (REPLY_JUDGE_PROMPT, SILENT_MEMORY_PROMPT, MESSAGE_POLISH_PROMPT)
)
def test_standalone_prompt_has_no_forbidden_tool_protocol_markers(path: Path) -> None:
    """不得包含文本形式的工具调用协议痕迹。"""
    text = _read_prompt(path)
    hits = [marker for marker in FORBIDDEN_TOOL_PROTOCOL_MARKERS if marker in text]
    assert not hits, f"{path.name} 出现了禁用工具协议标记：{hits}"


@pytest.mark.parametrize(("path", "required_markers"), STANDALONE_PROMPTS)
def test_standalone_prompt_contains_required_contract_markers(
    path: Path, required_markers: tuple[str, ...]
) -> None:
    """各独立提示词必须包含对应的输入块、输出契约与核心标记。"""
    text = _read_prompt(path)
    missing = [marker for marker in required_markers if marker not in text]
    assert not missing, f"{path.name} 缺少关键契约标记：{missing}"


@pytest.mark.parametrize(
    "path", (REPLY_JUDGE_PROMPT, SILENT_MEMORY_PROMPT, MESSAGE_POLISH_PROMPT)
)
def test_standalone_prompt_xml_tags_are_paired(path: Path) -> None:
    """XML 标签必须严格配对，且顶层小节开闭一致、无重复。"""
    mismatches = _count_tag_mismatches(path)
    assert mismatches == 0, f"{path.name} 存在 {mismatches} 处 XML 标签不匹配"

    openers = _top_sections(path)
    closers = _standalone_section_closers(path)
    assert openers, f"{path.name} 未识别到任何顶层小节"
    assert openers == closers, (
        f"{path.name} 顶层小节开闭不配对：openers={openers}, closers={closers}"
    )
    duplicates = sorted({name for name in openers if openers.count(name) > 1})
    assert not duplicates, f"{path.name} 存在重复顶层小节：{duplicates}"


def test_reply_judge_covers_key_aliases_and_regression_cases() -> None:
    """reply_judge.xml 须覆盖核心称呼与关键收件人/相关性/连续消息回归案例。"""
    text = _read_prompt(REPLY_JUDGE_PROMPT)
    for alias in ("Undefined", "undf", "udf", "und", "心理委员", "ud酱"):
        assert alias in text, f"reply_judge.xml 缺少称呼：{alias}"
    for case_id in (
        "mandatory_at_mention",
        "forbidden_other_mentions",
        "forbidden_pronoun_without_recipient_evidence",
        "optional_name_call_clear_context",
        "optional_name_call_uncertain",
        "technical_share_without_request",
        "old_participation_not_current_recipient",
        "resolved_open_question_no_extra_reply",
        "unresolved_explicit_open_request",
        "direct_followup_uses_current_context",
        "mixed_batch_preserves_recipients",
        "parameter_revision_followup",
    ):
        assert f'id="{case_id}"' in text, f"reply_judge.xml 缺少回归案例：{case_id}"


def test_silent_memory_covers_all_memory_regression_cases() -> None:
    """silent_memory.xml 须覆盖全部 5 个 class="memory" 回归案例。"""
    text = _read_prompt(SILENT_MEMORY_PROMPT)
    for case_id in (
        "joking_identity_not_biography",
        "repeated_claim_not_corroboration",
        "serious_self_report_is_eligible",
        "mixed_joke_and_real_preference",
        "correct_previous_joke_misrecording",
    ):
        assert f'id="{case_id}"' in text, f"silent_memory.xml 缺少回归案例：{case_id}"
