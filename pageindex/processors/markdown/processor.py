"""Markdown 文档处理器实现。"""

import asyncio
import logging
import os
import re
from typing import Any

from ...config import Config
from ...errors import ConfigError
from ...utils.asyncio_utils import run_coroutine_in_new_loop

from ...encoding import count_tokens
from ...tree import (
    write_node_id,
    structure_to_list,
    create_clean_structure_for_description,
    format_structure,
)
from ...tree.summary import (
    generate_node_summary,
    generate_doc_description,
    generate_doc_description_async,
)


class MarkdownProcessor:
    """Markdown 文档处理器，实现 DocumentProcessor 协议。"""

    def process(self, doc_path: str, llm: Any, config: Config) -> dict:
        """同步处理 Markdown 文档。

        注意：若当前线程已有运行中的事件循环，请改用 aprocess()/AsyncPageIndex。
        """
        return run_coroutine_in_new_loop(
            self.aprocess(doc_path, llm, config),
            running_loop_error="检测到正在运行的事件循环，请使用 AsyncPageIndex 或 aprocess()",
            aclose_targets=(llm,),
        )

    async def process_async(self, doc_path: str, llm: Any, config: Config) -> dict:
        """异步处理 Markdown 文档（aprocess 的别名，便于统一调用）。"""
        return await self.aprocess(doc_path, llm, config)

    async def aprocess(self, doc_path: str, llm: Any, config: Config) -> dict:
        """异步处理 Markdown 文档。"""
        if config is None:
            raise ConfigError("缺少 Config 配置")
        if not isinstance(config, Config):
            raise TypeError("config 必须为 pageindex.config.Config")
        doc_path = _validate_md_path(doc_path)
        with open(doc_path, "r", encoding="utf-8") as f:
            markdown_content = f.read()

        logging.info("开始提取 Markdown 节点")
        node_list, markdown_lines = extract_nodes_from_markdown(markdown_content)

        logging.info("开始提取节点文本内容")
        nodes_with_content = _extract_node_text_content(node_list, markdown_lines)

        if config.if_thinning:
            threshold = config.min_token_threshold
            if threshold is None:
                threshold = 5000
            if not isinstance(threshold, int) or threshold <= 0:
                raise ConfigError("min_token_threshold 必须为正整数")

            nodes_with_content = _update_node_list_with_text_token_count(
                nodes_with_content, model=config.model, encoding_name=config.encoding_name
            )
            logging.info("开始执行 thinning（树精简）")
            nodes_with_content = tree_thinning_for_index(
                nodes_with_content,
                threshold,
                model=config.model,
                encoding_name=config.encoding_name,
            )

        logging.info("开始构建树结构")
        tree_structure = build_tree_from_nodes(nodes_with_content)

        if config.if_add_node_id == "yes":
            write_node_id(tree_structure)

        logging.info("开始格式化输出结构")

        if config.if_add_node_summary == "yes":
            tree_structure = format_structure(
                tree_structure,
                order=["title", "node_id", "summary", "prefix_summary", "text", "line_num", "nodes"],
            )

            logging.info("开始为每个节点生成摘要")
            tree_structure = await generate_summaries_for_structure_md(
                tree_structure,
                llm,
                summary_token_threshold=config.summary_token_threshold,
                model=config.model,
                encoding_name=config.encoding_name,
            )

            if config.if_add_node_text == "no":
                tree_structure = format_structure(
                    tree_structure,
                    order=["title", "node_id", "summary", "prefix_summary", "line_num", "nodes"],
                )

            if config.if_add_doc_description == "yes":
                logging.info("开始生成文档描述")
                clean_structure = create_clean_structure_for_description(tree_structure)
                doc_description = await generate_doc_description_async(
                    clean_structure, llm, model=config.model
                )
                return {
                    "doc_name": os.path.splitext(os.path.basename(doc_path))[0],
                    "doc_description": doc_description,
                    "structure": tree_structure,
                }
        else:
            if config.if_add_node_text == "yes":
                tree_structure = format_structure(
                    tree_structure,
                    order=["title", "node_id", "summary", "prefix_summary", "text", "line_num", "nodes"],
                )
            else:
                tree_structure = format_structure(
                    tree_structure,
                    order=["title", "node_id", "summary", "prefix_summary", "line_num", "nodes"],
                )

        return {
            "doc_name": os.path.splitext(os.path.basename(doc_path))[0],
            "structure": tree_structure,
        }


def _validate_md_path(md_path: str) -> str:
    """校验 Markdown 路径，仅接受存在的 .md 文件。"""
    path_str = str(md_path)
    if not path_str.lower().endswith(".md"):
        raise ValueError(f"仅支持 .md Markdown 文件：{path_str}")
    if not os.path.isfile(path_str):
        raise ValueError(f"Markdown 文件不存在：{path_str}")
    return path_str


async def _get_node_summary(node, llm, summary_token_threshold=200, model=None, encoding_name=None):
    """获取节点摘要。若文本 token 数低于阈值则直接返回原文，否则调用 LLM 生成摘要。"""
    node_text = node.get("text")
    num_tokens = count_tokens(node_text, model=model, encoding_name=encoding_name)
    if num_tokens < summary_token_threshold:
        return node_text
    else:
        return await generate_node_summary(node, llm, model=model)


async def generate_summaries_for_structure_md(
    structure, llm, summary_token_threshold, model=None, encoding_name=None
):
    """为树形结构中的所有节点并发生成摘要。叶子节点存入 summary，非叶子节点存入 prefix_summary。"""
    nodes = structure_to_list(structure)
    tasks = [
        _get_node_summary(
            node,
            llm,
            summary_token_threshold=summary_token_threshold,
            model=model,
            encoding_name=encoding_name,
        )
        for node in nodes
    ]
    summaries = await asyncio.gather(*tasks)

    for node, summary in zip(nodes, summaries):
        if not node.get("nodes"):
            node["summary"] = summary
        else:
            node["prefix_summary"] = summary
    return structure


def extract_nodes_from_markdown(markdown_content):
    """从 Markdown 内容中提取所有标题节点。跳过代码块内的标题。"""
    header_pattern = r"^(#{1,6})\s+(.+)$"
    code_block_pattern = r"^```"
    node_list = []

    lines = markdown_content.split("\n")
    in_code_block = False

    for line_num, line in enumerate(lines, 1):
        stripped_line = line.strip()

        if re.match(code_block_pattern, stripped_line):
            in_code_block = not in_code_block
            continue

        if not stripped_line:
            continue

        if not in_code_block:
            match = re.match(header_pattern, stripped_line)
            if match:
                title = match.group(2).strip()
                node_list.append({"node_title": title, "line_num": line_num})

    return node_list, lines


def _extract_node_text_content(node_list, markdown_lines):
    """提取每个节点的文本内容，包括标题行到下一个标题之间的所有内容。"""
    all_nodes = []
    for node in node_list:
        line_content = markdown_lines[node["line_num"] - 1]
        header_match = re.match(r"^(#{1,6})", line_content)

        if header_match is None:
            logging.warning(
                "检测到无效标题行，已跳过：line=%s content=%s",
                node["line_num"],
                line_content,
            )
            continue

        processed_node = {
            "title": node["node_title"],
            "line_num": node["line_num"],
            "level": len(header_match.group(1)),
        }
        all_nodes.append(processed_node)

    for i, node in enumerate(all_nodes):
        start_line = node["line_num"] - 1
        if i + 1 < len(all_nodes):
            end_line = all_nodes[i + 1]["line_num"] - 1
        else:
            end_line = len(markdown_lines)

        node["text"] = "\n".join(markdown_lines[start_line:end_line]).strip()
    return all_nodes


def _update_node_list_with_text_token_count(node_list, model=None, encoding_name=None):
    """线性计算每个节点 text 的 token 数。

    Markdown 节点文本本身已覆盖其子段落范围，避免再次拼接子节点文本，
    从而消除 O(n^2) 的字符串累加热点。
    """
    result_list = node_list.copy()
    for node in result_list:
        node["text_token_count"] = count_tokens(
            node.get("text", ""), model=model, encoding_name=encoding_name
        )
    return result_list


def tree_thinning_for_index(node_list, min_node_token=None, model=None, encoding_name=None):
    """树形精简：将 token 数低于阈值的节点与其子节点合并，减少索引层级。"""

    def find_all_children(parent_index, parent_level, node_list):
        """查找父节点的所有子节点索引。"""
        children_indices = []
        for i in range(parent_index + 1, len(node_list)):
            current_level = node_list[i]["level"]
            if current_level <= parent_level:
                break
            children_indices.append(i)
        return children_indices

    result_list = node_list.copy()
    nodes_to_remove = set()

    for i in range(len(result_list) - 1, -1, -1):
        if i in nodes_to_remove:
            continue

        current_node = result_list[i]
        current_level = current_node["level"]
        total_tokens = current_node.get("text_token_count", 0)

        if total_tokens < min_node_token:
            children_indices = find_all_children(i, current_level, result_list)

            children_texts = []
            for child_index in sorted(children_indices):
                if child_index not in nodes_to_remove:
                    child_text = result_list[child_index].get("text", "")
                    if child_text.strip():
                        children_texts.append(child_text)
                    nodes_to_remove.add(child_index)

            if children_texts:
                parent_text = current_node.get("text", "")
                merged_text = parent_text
                for child_text in children_texts:
                    if merged_text and not merged_text.endswith("\n"):
                        merged_text += "\n\n"
                    merged_text += child_text

                result_list[i]["text"] = merged_text
                result_list[i]["text_token_count"] = count_tokens(
                    merged_text, model=model, encoding_name=encoding_name
                )

    for index in sorted(nodes_to_remove, reverse=True):
        result_list.pop(index)

    return result_list


def build_tree_from_nodes(node_list):
    """根据节点层级关系构建树形结构。使用栈维护父子关系。"""
    if not node_list:
        return []

    stack = []
    root_nodes = []
    node_counter = 1

    for node in node_list:
        current_level = node["level"]

        tree_node = {
            "title": node["title"],
            "node_id": str(node_counter).zfill(4),
            "text": node["text"],
            "line_num": node["line_num"],
            "nodes": [],
        }
        node_counter += 1

        while stack and stack[-1][1] >= current_level:
            stack.pop()

        if not stack:
            root_nodes.append(tree_node)
        else:
            parent_node, parent_level = stack[-1]
            parent_node["nodes"].append(tree_node)

        stack.append((tree_node, current_level))

    return root_nodes
