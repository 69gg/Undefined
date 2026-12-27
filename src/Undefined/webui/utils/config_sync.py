from __future__ import annotations

import copy
import dataclasses
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from Undefined.config.loader import CONFIG_PATH
from Undefined.utils.io import write_text_sync

from .comment import CommentMap, parse_comment_map_text
from .config_io import (
    CONFIG_EXAMPLE_PATH,
    _resolve_config_example_path,
    config_write_lock,
)
from .toml_render import TomlData, merge_defaults, render_toml

_PASSTHROUGH_KEYS = {"request_params"}


@dataclass(frozen=True)
class ConfigTemplateSyncResult:
    content: str
    added_paths: list[str]
    removed_paths: list[str]
    comments: CommentMap
    updated_comment_paths: list[str] = dataclasses.field(default_factory=list)


def _parse_toml_text(content: str, *, label: str) -> TomlData:
    if not content.strip():
        return {}
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{label} TOML parse error: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{label} TOML root must be a table")
    return data


def _collect_added_paths(
    defaults: TomlData, current: TomlData, prefix: str = ""
) -> list[str]:
    added: list[str] = []
    for key, default_value in defaults.items():
        path = f"{prefix}.{key}" if prefix else key
        if key not in current:
            added.append(path)
            continue
        current_value = current[key]
        if isinstance(default_value, dict) and isinstance(current_value, dict):
            added.extend(_collect_added_paths(default_value, current_value, path))
        elif _is_array_of_tables(default_value) and _is_array_of_tables(current_value):
            if not default_value or not current_value:
                continue
            template_item = default_value[0]
            for index, current_item in enumerate(current_value):
                default_item = (
                    default_value[index]
                    if index < len(default_value)
                    else template_item
                )
                added.extend(
                    _collect_added_paths(
                        default_item,
                        current_item,
                        f"{path}[{index}]",
                    )
                )
    return added


def _collect_removed_paths(
    defaults: TomlData, current: TomlData, prefix: str = ""
) -> list[str]:
    """收集存在于 current 但不在 defaults 中的路径（与 _collect_added_paths 互逆）。"""
    removed: list[str] = []
    for key, current_value in current.items():
        path = f"{prefix}.{key}" if prefix else key
        if key not in defaults:
            removed.append(path)
            continue
        default_value = defaults[key]
        if isinstance(current_value, dict) and isinstance(default_value, dict):
            if _should_skip_passthrough_recursion(key, default_value):
                continue
            removed.extend(_collect_removed_paths(default_value, current_value, path))
        elif _is_array_of_tables(current_value) and _is_array_of_tables(default_value):
            template_item = default_value[0]
            for index, current_item in enumerate(current_value):
                default_item = (
                    default_value[index]
                    if index < len(default_value)
                    else template_item
                )
                removed.extend(
                    _collect_removed_paths(
                        default_item,
                        current_item,
                        f"{path}[{index}]",
                    )
                )
    return removed


def _prune_to_template(
    data: TomlData, template: TomlData, prefix: str = ""
) -> TomlData:
    """递归移除 data 中不存在于 template 的键。"""
    pruned: TomlData = {}
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else key
        if key not in template:
            continue
        template_value = template[key]
        if isinstance(value, dict) and isinstance(template_value, dict):
            if _should_skip_passthrough_recursion(key, template_value):
                pruned[key] = value
            else:
                pruned[key] = _prune_to_template(value, template_value, path)
        elif _is_array_of_tables(value) and _is_array_of_tables(template_value):
            tpl_item = template_value[0]
            pruned[key] = [
                _prune_to_template(
                    item,
                    template_value[idx] if idx < len(template_value) else tpl_item,
                    f"{path}[{idx}]",
                )
                for idx, item in enumerate(value)
            ]
        else:
            pruned[key] = value
    return pruned


def _should_skip_passthrough_recursion(key: str, template_value: TomlData) -> bool:
    return not template_value and key in _PASSTHROUGH_KEYS


def _is_array_of_tables(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(item, dict) for item in value)
    )


def _get_nested_value(data: TomlData, path: tuple[str, ...]) -> Any:
    node: Any = data
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
        if node is None:
            return None
    return node


_POOL_MODEL_KINDS: tuple[str, ...] = (
    "chat",
    "agent",
    "reply_judge",
    "silent_memory",
    "message_polish",
)
_GROUP_MODEL_KINDS: tuple[str, ...] = (
    "chat",
    "vision",
    "security",
    "naga",
    "agent",
    "historian",
    "summary",
    "reply_judge",
    "silent_memory",
    "message_polish",
    "search",
)
_PRIVATE_MODEL_KINDS: tuple[str, ...] = (
    "chat",
    "vision",
    "security",
    "naga",
    "agent",
    "historian",
    "summary",
    "message_polish",
    "search",
)
_NON_MODEL_ENTRY_KEYS: frozenset[str] = frozenset(
    {"pool", "group_models", "private_models", "reviewers", "enabled"}
)


def _iter_aot_template_specs() -> list[tuple[tuple[str, ...], str, dict[str, Any]]]:
    """返回 ``(target_path_tuple, source_model_kind, extra_leading_fields)`` 列表。"""
    specs: list[tuple[tuple[str, ...], str, dict[str, Any]]] = []
    for model_kind in _POOL_MODEL_KINDS:
        specs.append((("models", model_kind, "pool", "models"), model_kind, {}))
    for model_kind in _GROUP_MODEL_KINDS:
        specs.append(
            (("models", model_kind, "group_models"), model_kind, {"group_ids": []})
        )
    for model_kind in _PRIVATE_MODEL_KINDS:
        specs.append(
            (("models", model_kind, "private_models"), model_kind, {"private_ids": []})
        )
    specs.append(
        (
            ("models", "reply_judge", "reviewers"),
            "reply_judge",
            {"name": "", "group_ids": []},
        )
    )
    return specs


def _prepare_pool_model_templates(
    example_data: TomlData,
    current_data: TomlData,
) -> TomlData:
    prepared = copy.deepcopy(example_data)

    for target_path, model_kind, extra_fields in _iter_aot_template_specs():
        current_models = _get_nested_value(current_data, target_path)
        example_models = _get_nested_value(prepared, target_path)
        model_table = _get_nested_value(prepared, ("models", model_kind))
        parent_table = _get_nested_value(prepared, target_path[:-1])

        if not (_is_array_of_tables(current_models) and current_models):
            continue
        if example_models != []:
            continue
        if not isinstance(model_table, dict) or not isinstance(parent_table, dict):
            continue

        current_model_table = _get_nested_value(current_data, ("models", model_kind))
        template: dict[str, Any] = copy.deepcopy(extra_fields)
        for key, value in model_table.items():
            if key in _NON_MODEL_ENTRY_KEYS:
                continue
            if isinstance(current_model_table, dict) and key in current_model_table:
                template[key] = copy.deepcopy(current_model_table[key])
            else:
                template[key] = copy.deepcopy(value)
        parent_table[target_path[-1]] = [template]

    return prepared


def _augment_pool_model_comments(
    example_comments: CommentMap,
    example_data: TomlData,
    current_data: TomlData,
) -> CommentMap:
    merged: CommentMap = dict(example_comments)
    for target_path, model_kind, extra_fields in _iter_aot_template_specs():
        current_models = _get_nested_value(current_data, target_path)
        example_models = _get_nested_value(example_data, target_path)
        if not (_is_array_of_tables(current_models) and current_models):
            continue
        if example_models != []:
            continue

        source_prefix = f"models.{model_kind}"
        target_prefix = ".".join(target_path)
        if "group_ids" in extra_fields:
            merged.setdefault(
                f"{target_prefix}.group_ids",
                {
                    "zh": "生效的目标群号列表（正整数，逗号分隔）。",
                    "en": "Target group IDs (positive integers, comma-separated).",
                },
            )
        if "private_ids" in extra_fields:
            merged.setdefault(
                f"{target_prefix}.private_ids",
                {
                    "zh": "生效的目标私聊 QQ 号列表（正整数，逗号分隔；WebChat 为 42）。",
                    "en": "Target private chat user IDs (positive integers, comma-separated; 42 for WebChat).",
                },
            )
        for path, value in example_comments.items():
            if path == source_prefix:
                merged[target_prefix] = dict(value)
                continue
            if not path.startswith(f"{source_prefix}."):
                continue
            suffix = path.removeprefix(source_prefix)
            first_key = suffix.lstrip(".").split(".", 1)[0]
            if first_key in _NON_MODEL_ENTRY_KEYS:
                continue
            merged[f"{target_prefix}{suffix}"] = dict(value)

    return merged


def _collect_updated_comment_paths(
    current: CommentMap, example: CommentMap
) -> list[str]:
    """收集在 example 与 current 中都存在、但注释文本不同的路径。"""
    return [
        key
        for key, example_value in example.items()
        if key in current and current[key] != example_value
    ]


def _merge_comment_maps(current: CommentMap, example: CommentMap) -> CommentMap:
    merged: CommentMap = dict(current)
    for key, value in example.items():
        merged[key] = dict(value)
    return merged


def sync_config_text(
    current_text: str,
    example_text: str,
    *,
    prune: bool = False,
) -> ConfigTemplateSyncResult:
    current_data = _parse_toml_text(current_text, label="current config")
    example_data = _parse_toml_text(example_text, label="config example")
    prepared_example_data = _prepare_pool_model_templates(example_data, current_data)
    added_paths = _collect_added_paths(prepared_example_data, current_data)
    removed_paths = _collect_removed_paths(prepared_example_data, current_data)
    merged = merge_defaults(prepared_example_data, current_data)
    if prune and removed_paths:
        merged = _prune_to_template(merged, prepared_example_data)
    example_comments = parse_comment_map_text(example_text)
    current_comments = parse_comment_map_text(current_text)
    augmented_example_comments = _augment_pool_model_comments(
        example_comments, example_data, current_data
    )
    updated_comment_paths = _collect_updated_comment_paths(
        current_comments, augmented_example_comments
    )
    comments = _merge_comment_maps(current_comments, augmented_example_comments)
    content = render_toml(merged, comments=comments)
    return ConfigTemplateSyncResult(
        content=content,
        added_paths=added_paths,
        removed_paths=removed_paths,
        comments=comments,
        updated_comment_paths=updated_comment_paths,
    )


def sync_config_file(
    config_path: Path = CONFIG_PATH,
    example_path: Path = CONFIG_EXAMPLE_PATH,
    *,
    write: bool = True,
    prune: bool = False,
) -> ConfigTemplateSyncResult:
    resolved_example = _resolve_config_example_path(example_path)
    if resolved_example is None or not resolved_example.exists():
        raise FileNotFoundError(f"config example not found: {example_path}")

    with config_write_lock(config_path):
        current_text = (
            config_path.read_text(encoding="utf-8") if config_path.exists() else ""
        )
        example_text = resolved_example.read_text(encoding="utf-8")
        result = sync_config_text(current_text, example_text, prune=prune)
        if write:
            write_text_sync(config_path, result.content, use_lock=False)
        return result
