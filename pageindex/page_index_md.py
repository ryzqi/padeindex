"""Markdown 文档解析模块。

将 Markdown 文件解析为层级树形结构，支持节点摘要生成和树形精简。
"""

import asyncio
import json
import os
import re

try:
    from .utils import (
        count_tokens,
        create_clean_structure_for_description,
        format_structure,
        generate_doc_description,
        generate_node_summary,
        print_json,
        print_toc,
        structure_to_list,
        write_node_id,
    )
except ImportError:
    from utils import (
        count_tokens,
        create_clean_structure_for_description,
        format_structure,
        generate_doc_description,
        generate_node_summary,
        print_json,
        print_toc,
        structure_to_list,
        write_node_id,
    )


async def get_node_summary(node, summary_token_threshold=200, model=None):
    """获取节点摘要。若文本 token 数低于阈值则直接返回原文，否则调用 LLM 生成摘要。"""
    node_text = node.get("text")
    num_tokens = count_tokens(node_text, model=model)
    if num_tokens < summary_token_threshold:
        return node_text
    else:
        return await generate_node_summary(node, model=model)


async def generate_summaries_for_structure_md(
    structure, summary_token_threshold, model=None
):
    """为树形结构中的所有节点并发生成摘要。叶子节点存入 summary，非叶子节点存入 prefix_summary。"""
    nodes = structure_to_list(structure)
    tasks = [
        get_node_summary(
            node, summary_token_threshold=summary_token_threshold, model=model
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

        # 检测代码块边界（三个反引号）
        if re.match(code_block_pattern, stripped_line):
            in_code_block = not in_code_block
            continue

        if not stripped_line:
            continue

        # 仅在代码块外识别标题
        if not in_code_block:
            match = re.match(header_pattern, stripped_line)
            if match:
                title = match.group(2).strip()
                node_list.append({"node_title": title, "line_num": line_num})

    return node_list, lines


def extract_node_text_content(node_list, markdown_lines):
    """提取每个节点的文本内容，包括标题行到下一个标题之间的所有内容。"""
    all_nodes = []
    for node in node_list:
        line_content = markdown_lines[node["line_num"] - 1]
        header_match = re.match(r"^(#{1,6})", line_content)

        if header_match is None:
            print(
                f"Warning: Line {node['line_num']} does not contain a valid header: '{line_content}'"
            )
            continue

        processed_node = {
            "title": node["node_title"],
            "line_num": node["line_num"],
            "level": len(header_match.group(1)),
        }
        all_nodes.append(processed_node)

    # 计算每个节点的文本范围
    for i, node in enumerate(all_nodes):
        start_line = node["line_num"] - 1
        if i + 1 < len(all_nodes):
            end_line = all_nodes[i + 1]["line_num"] - 1
        else:
            end_line = len(markdown_lines)

        node["text"] = "\n".join(markdown_lines[start_line:end_line]).strip()
    return all_nodes


def update_node_list_with_text_token_count(node_list, model=None):
    """为每个节点计算包含所有子节点文本的 token 总数。"""

    def find_all_children(parent_index, parent_level, node_list):
        """查找父节点的所有直接和间接子节点。"""
        children_indices = []
        for i in range(parent_index + 1, len(node_list)):
            current_level = node_list[i]["level"]
            # 遇到同级或更高级节点时停止
            if current_level <= parent_level:
                break
            children_indices.append(i)
        return children_indices

    result_list = node_list.copy()

    # 从后向前处理，确保子节点先于父节点处理
    for i in range(len(result_list) - 1, -1, -1):
        current_node = result_list[i]
        current_level = current_node["level"]
        children_indices = find_all_children(i, current_level, result_list)

        # 合并当前节点及所有子节点的文本
        node_text = current_node.get("text", "")
        total_text = node_text
        for child_index in children_indices:
            child_text = result_list[child_index].get("text", "")
            if child_text:
                total_text += "\n" + child_text

        result_list[i]["text_token_count"] = count_tokens(total_text, model=model)

    return result_list


def tree_thinning_for_index(node_list, min_node_token=None, model=None):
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

        # 若节点 token 数低于阈值，将子节点文本合并到父节点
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
                    merged_text, model=model
                )

    # 移除已合并的子节点
    for index in sorted(nodes_to_remove, reverse=True):
        result_list.pop(index)

    return result_list


def build_tree_from_nodes(node_list):
    """根据节点层级关系构建树形结构。使用栈维护父子关系。"""
    if not node_list:
        return []

    stack = []  # 栈元素: (节点, 层级)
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

        # 弹出所有层级 >= 当前节点的栈元素
        while stack and stack[-1][1] >= current_level:
            stack.pop()

        if not stack:
            root_nodes.append(tree_node)
        else:
            parent_node, parent_level = stack[-1]
            parent_node["nodes"].append(tree_node)

        stack.append((tree_node, current_level))

    return root_nodes


def clean_tree_for_output(tree_nodes):
    """清理树形结构，移除空的 nodes 列表，保留必要字段。"""
    cleaned_nodes = []

    for node in tree_nodes:
        cleaned_node = {
            "title": node["title"],
            "node_id": node["node_id"],
            "text": node["text"],
            "line_num": node["line_num"],
        }

        if node["nodes"]:
            cleaned_node["nodes"] = clean_tree_for_output(node["nodes"])

        cleaned_nodes.append(cleaned_node)

    return cleaned_nodes


async def md_to_tree(
    md_path,
    if_thinning=False,
    min_token_threshold=None,
    if_add_node_summary="no",
    summary_token_threshold=None,
    model=None,
    if_add_doc_description="no",
    if_add_node_text="no",
    if_add_node_id="yes",
):
    """
    将 Markdown 文件转换为层级树形结构。

    Args:
        md_path: Markdown 文件路径
        if_thinning: 是否启用树形精简
        min_token_threshold: 精简时的最小 token 阈值
        if_add_node_summary: 是否为节点生成摘要
        summary_token_threshold: 摘要生成的 token 阈值
        model: 使用的 LLM 模型
        if_add_doc_description: 是否生成文档描述
        if_add_node_text: 是否在输出中保留节点文本
        if_add_node_id: 是否添加节点 ID

    Returns:
        包含文档名称和树形结构的字典
    """
    with open(md_path, "r", encoding="utf-8") as f:
        markdown_content = f.read()

    print("Extracting nodes from markdown...")
    node_list, markdown_lines = extract_nodes_from_markdown(markdown_content)

    print("Extracting text content from nodes...")
    nodes_with_content = extract_node_text_content(node_list, markdown_lines)

    if if_thinning:
        nodes_with_content = update_node_list_with_text_token_count(
            nodes_with_content, model=model
        )
        print("Thinning nodes...")
        nodes_with_content = tree_thinning_for_index(
            nodes_with_content, min_token_threshold, model=model
        )

    print("Building tree from nodes...")
    tree_structure = build_tree_from_nodes(nodes_with_content)

    if if_add_node_id == "yes":
        write_node_id(tree_structure)

    print("Formatting tree structure...")

    if if_add_node_summary == "yes":
        # 生成摘要时需要保留文本字段
        tree_structure = format_structure(
            tree_structure,
            order=[
                "title",
                "node_id",
                "summary",
                "prefix_summary",
                "text",
                "line_num",
                "nodes",
            ],
        )

        print("Generating summaries for each node...")
        tree_structure = await generate_summaries_for_structure_md(
            tree_structure, summary_token_threshold=summary_token_threshold, model=model
        )

        if if_add_node_text == "no":
            # 若不需要保留文本，在摘要生成后移除 text 字段
            tree_structure = format_structure(
                tree_structure,
                order=[
                    "title",
                    "node_id",
                    "summary",
                    "prefix_summary",
                    "line_num",
                    "nodes",
                ],
            )

        if if_add_doc_description == "yes":
            print("Generating document description...")
            # 创建精简结构用于生成文档描述
            clean_structure = create_clean_structure_for_description(tree_structure)
            doc_description = generate_doc_description(clean_structure, model=model)
            return {
                "doc_name": os.path.splitext(os.path.basename(md_path))[0],
                "doc_description": doc_description,
                "structure": tree_structure,
            }
    else:
        # 无需生成摘要，根据文本偏好设置格式化输出
        if if_add_node_text == "yes":
            tree_structure = format_structure(
                tree_structure,
                order=[
                    "title",
                    "node_id",
                    "summary",
                    "prefix_summary",
                    "text",
                    "line_num",
                    "nodes",
                ],
            )
        else:
            tree_structure = format_structure(
                tree_structure,
                order=[
                    "title",
                    "node_id",
                    "summary",
                    "prefix_summary",
                    "line_num",
                    "nodes",
                ],
            )

    return {
        "doc_name": os.path.splitext(os.path.basename(md_path))[0],
        "structure": tree_structure,
    }


if __name__ == "__main__":
    import os
    import json

    # MD_NAME = 'Detect-Order-Construct'
    MD_NAME = "cognitive-load"
    MD_PATH = os.path.join(
        os.path.dirname(__file__), "..", "tests/markdowns/", f"{MD_NAME}.md"
    )

    MODEL = "gpt-4.1"
    IF_THINNING = False
    THINNING_THRESHOLD = 5000
    SUMMARY_TOKEN_THRESHOLD = 200
    IF_SUMMARY = True

    tree_structure = asyncio.run(
        md_to_tree(
            md_path=MD_PATH,
            if_thinning=IF_THINNING,
            min_token_threshold=THINNING_THRESHOLD,
            if_add_node_summary="yes" if IF_SUMMARY else "no",
            summary_token_threshold=SUMMARY_TOKEN_THRESHOLD,
            model=MODEL,
        )
    )

    print("\n" + "=" * 60)
    print("TREE STRUCTURE")
    print("=" * 60)
    print_json(tree_structure)

    print("\n" + "=" * 60)
    print("TABLE OF CONTENTS")
    print("=" * 60)
    print_toc(tree_structure["structure"])

    output_path = os.path.join(
        os.path.dirname(__file__), "..", "results", f"{MD_NAME}_structure.json"
    )
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(tree_structure, f, indent=2, ensure_ascii=False)

    print(f"\nTree structure saved to: {output_path}")
