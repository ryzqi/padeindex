"""树搜索与问答流程的公共助手函数。"""

from __future__ import annotations

import json
from typing import Iterable


def strip_fields(data, drop_keys: Iterable[str] = ("text",)):
    """递归删除指定字段，常用于为树搜索提示去除正文。"""
    drop_keys = set(drop_keys)
    if isinstance(data, dict):
        return {
            k: strip_fields(v, drop_keys)
            for k, v in data.items()
            if k not in drop_keys
        }
    if isinstance(data, list):
        return [strip_fields(item, drop_keys) for item in data]
    return data


def build_tree_search_prompt(question: str, tree_without_text) -> str:
    """构造树搜索提示，引导模型返回 {"thinking", "node_list"} JSON。"""
    return (
        "你将获得用户问题和文档的目录树。目录树包含节点标题、摘要和 node_id。"
        "请先推理哪些节点最有可能包含答案，仅输出 JSON。\n\n"
        f"问题：{question}\n\n"
        "目录树：\n"
        f"{json.dumps(tree_without_text, ensure_ascii=False, indent=2)}\n\n"
        "请用如下 JSON 回复：\n"
        "{\n"
        '  "thinking": "<你的推理过程>",\n'
        '  "node_list": ["node_id_1", "node_id_2", "..."]\n'
        "}\n"
        "直接输出 JSON，勿添加多余内容。"
    )


def collect_node_context(
    node_ids: Iterable[str],
    node_mapping: dict[str, dict],
    *,
    max_total_chars: int = 6000,
) -> str:
    """根据 node_id 汇总正文，缺失正文回退摘要，并在超长时裁剪。"""
    blocks: list[str] = []
    for node_id in node_ids:
        node = node_mapping.get(node_id)
        if not node:
            continue
        title = node.get("title", "")
        text = node.get("text") or node.get("summary") or ""
        if text:
            blocks.append(f"## {title}\n{text}")

    context = "\n\n".join(blocks).strip()
    if max_total_chars and len(context) > max_total_chars:
        context = context[:max_total_chars]
    return context


def build_answer_prompt(
    context: str, question: str, *, max_context_chars: int = 6000
) -> str:
    """构造最终问答提示，输入超长时进行截断。"""
    trimmed = context.strip()
    if max_context_chars and len(trimmed) > max_context_chars:
        trimmed = trimmed[:max_context_chars]
    return (
        "请基于下方节点内容回答问题，使用中文简洁作答，拒绝编造。\n\n"
        f"节点内容：\n{trimmed}\n\n"
        f"问题：{question}\n回答："
    )
