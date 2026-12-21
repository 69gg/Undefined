"""独立智能体提示词结构契约测试（reply_judge / silent_memory / message_polish）。

遵循 ``tests/test_prompt_structure.py`` 与 ``tests/test_source_assertion_budget.py`` 约定：
断言解析提取后的结构（顶层小节、标签配对、回归案例 ID、工具/通道契约标识），
而非对原文做脆弱的子串包含检测。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import pytest

REPO_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
PROMPTS_DIR: Final[Path] = REPO_ROOT / "res" / "prompts"

REPLY_JUDGE_PROMPT: Final[Path] = PROMPTS_DIR / "reply_judge.xml"
SILENT_MEMORY_PROMPT: Final[Path] = PROMPTS_DIR / "silent_memory.xml"
MESSAGE_POLISH_PROMPT: Final[Path] = PROMPTS_DIR / "message_polish.xml"

_TOP_SECTION: Final[re.Pattern[str]] = re.compile(
    r"^  <(?!/)([a-zA-Z_][\w.-]*)(?:\s|>)", re.MULTILINE
)
_TAG: Final[re.Pattern[str]] = re.compile(r"</?([a-zA-Z_][\w.-]*)(?:\s[^>]*)?/?>")
_CASE_ID_RE: Final[re.Pattern[str]] = re.compile(r'<case\s+id="([^"]+)"')
_FORBIDDEN_PROTOCOL_RE: Final[re.Pattern[str]] = re.compile(
    r'\{"tool"|<tool name=|<tool_execution>|<function_calls>|<invoke name='
    r"|<function=|<parameter=| params=| parameters="
)
_CONTRACT_TOKEN_RE: Final[re.Pattern[str]] = re.compile(
    r"history_archive|current_input_batch|outbound_draft"
    r"|submit_reply_judge_decision|submit_silent_memory"
    r"|should_reply|observations|QQ号|group:|⟦U_KEEP_"
    r"|qq_group|wechat|webui|Undefined"
)
_ALIAS_TOKEN_RE: Final[re.Pattern[str]] = re.compile(
    r"Undefined|undf|udf|und|心理委员|ud酱"
)

EXPECTED_TOP_SECTIONS: Final[tuple[tuple[Path, tuple[str, ...]], ...]] = (
    (
        REPLY_JUDGE_PROMPT,
        (
            "role_and_scope",
            "identity_aliases",
            "input_and_isolation",
            "context_review_and_recipient_gate",
            "response_trigger_logic",
            "readonly_tools_policy",
            "decision_regression_cases",
            "output_contract",
        ),
    ),
    (
        SILENT_MEMORY_PROMPT,
        (
            "role_and_scope",
            "input_and_isolation",
            "observation_extraction_rules",
            "examples",
            "memory_regression_cases",
            "readonly_tools_policy",
            "output_contract",
        ),
    ),
    (
        MESSAGE_POLISH_PROMPT,
        (
            "role_and_scope",
            "input_and_fidelity",
            "channel_formatting_rules",
            "identity_and_persona",
            "speaking_style",
            "readonly_tools_policy",
            "output_contract",
        ),
    ),
)

EXPECTED_CONTRACT_TOKENS: Final[tuple[tuple[Path, frozenset[str]], ...]] = (
    (
        REPLY_JUDGE_PROMPT,
        frozenset(
            {
                "history_archive",
                "current_input_batch",
                "submit_reply_judge_decision",
                "should_reply",
                "Undefined",
            }
        ),
    ),
    (
        SILENT_MEMORY_PROMPT,
        frozenset(
            {
                "history_archive",
                "current_input_batch",
                "submit_silent_memory",
                "observations",
                "QQ号",
                "group:",
                "Undefined",
            }
        ),
    ),
    (
        MESSAGE_POLISH_PROMPT,
        frozenset(
            {
                "history_archive",
                "current_input_batch",
                "outbound_draft",
                "⟦U_KEEP_",
                "qq_group",
                "wechat",
                "webui",
                "Undefined",
            }
        ),
    ),
)


def _top_sections(path: Path) -> list[str]:
    return [m.group(1) for m in _TOP_SECTION.finditer(path.read_text(encoding="utf-8"))]


def _standalone_section_closers(path: Path) -> list[str]:
    closers: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"  </([a-zA-Z_][\w.-]*)>", line)
        if match:
            closers.append(match.group(1))
    return closers


def _count_tag_mismatches(path: Path) -> int:
    stack: list[str] = []
    mismatches = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        for match in _TAG.finditer(line):
            raw, tag = match.group(0), match.group(1)
            if raw.startswith("</"):
                if stack and stack[-1] == tag:
                    stack.pop()
                else:
                    mismatches += 1
            elif not raw.endswith("/>"):
                stack.append(tag)
    return mismatches + len(stack)


@pytest.mark.parametrize(
    "path", (REPLY_JUDGE_PROMPT, SILENT_MEMORY_PROMPT, MESSAGE_POLISH_PROMPT)
)
def test_standalone_prompt_exists_and_has_substantive_length(path: Path) -> None:
    """独立提示词文件必须存在、非空且行数合理（大于 50 行）。"""
    assert path.is_file(), f"缺少提示词文件：{path}"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) > 50, f"{path.name} 行数过少：{len(lines)}（应大于 50 行）"


@pytest.mark.parametrize(
    "path", (REPLY_JUDGE_PROMPT, SILENT_MEMORY_PROMPT, MESSAGE_POLISH_PROMPT)
)
def test_standalone_prompt_has_no_forbidden_tool_protocol_markers(path: Path) -> None:
    """不得包含文本形式的工具调用协议痕迹。"""
    hits = _FORBIDDEN_PROTOCOL_RE.findall(path.read_text(encoding="utf-8"))
    assert hits == [], f"{path.name} 出现了禁用工具协议标记：{hits}"


@pytest.mark.parametrize(("path", "expected_sections"), EXPECTED_TOP_SECTIONS)
def test_standalone_prompt_top_sections_and_tag_pairing(
    path: Path, expected_sections: tuple[str, ...]
) -> None:
    """顶层小节顺序、开闭配对与全文 XML 标签配对必须严格一致。"""
    assert _count_tag_mismatches(path) == 0, f"{path.name} 存在 XML 标签不匹配"
    openers = _top_sections(path)
    closers = _standalone_section_closers(path)
    assert tuple(openers) == expected_sections
    assert openers == closers


@pytest.mark.parametrize(("path", "required_tokens"), EXPECTED_CONTRACT_TOKENS)
def test_standalone_prompt_contract_tokens(
    path: Path, required_tokens: frozenset[str]
) -> None:
    """各独立提示词必须包含对应的输入块、输出工具契约与核心标识。"""
    found = set(_CONTRACT_TOKEN_RE.findall(path.read_text(encoding="utf-8")))
    missing = sorted(required_tokens - found)
    assert not missing, f"{path.name} 缺少关键契约标识：{missing}"


def test_reply_judge_covers_key_aliases_and_regression_cases() -> None:
    """reply_judge.xml 须覆盖核心称呼与 12 个关键回归案例 ID。"""
    content = REPLY_JUDGE_PROMPT.read_text(encoding="utf-8")
    aliases = set(_ALIAS_TOKEN_RE.findall(content))
    expected_aliases = {"Undefined", "undf", "udf", "und", "心理委员", "ud酱"}
    assert expected_aliases <= aliases

    case_ids = set(_CASE_ID_RE.findall(content))
    expected_cases = {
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
    }
    assert expected_cases <= case_ids


def test_tag_mismatch_counter_detects_unclosed_root_tag(tmp_path: Path) -> None:
    """未闭合根标签在 EOF 时也必须计为不匹配。"""
    sample = tmp_path / "unclosed.xml"
    sample.write_text("<system_prompt>\n  <rule>ok</rule>\n", encoding="utf-8")
    assert _count_tag_mismatches(sample) == 1


def test_silent_memory_covers_all_memory_regression_cases() -> None:
    """silent_memory.xml 须覆盖全部 5 个 class="memory" 回归案例 ID。"""
    case_ids = set(
        _CASE_ID_RE.findall(SILENT_MEMORY_PROMPT.read_text(encoding="utf-8"))
    )
    expected_cases = {
        "joking_identity_not_biography",
        "repeated_claim_not_corroboration",
        "serious_self_report_is_eligible",
        "mixed_joke_and_real_preference",
        "correct_previous_joke_misrecording",
    }
    assert expected_cases <= case_ids
