"""树形结构摘要生成函数"""

import asyncio
from .operations import structure_to_list
from ..utils.prompt_loader import load_prompt


async def generate_node_summary(node, llm, model=None):
    """异步生成节点内容的摘要描述

    Args:
        node: 包含 text 字段的节点字典
        llm: LLMClient 实例
        model: 可选的模型名称
    """
    prompt = load_prompt("13_generate_node_summary").replace("__NODE_TEXT__", str(node["text"]))
    return await llm.achat(prompt, model=model)


async def generate_summaries_for_structure(structure, llm, model=None, *, nodes=None):
    """异步为结构中所有节点生成摘要。

    Args:
        structure: 树形结构
        llm: LLMClient 实例
        model: 可选的模型名称
        nodes: 可选的预展平节点列表，用于复用 DFS 结果
    """
    nodes = nodes or structure_to_list(structure)
    tasks = [generate_node_summary(node, llm, model=model) for node in nodes]
    summaries = await asyncio.gather(*tasks)

    for node, summary in zip(nodes, summaries):
        node["summary"] = summary
    return structure


def generate_doc_description(structure, llm, model=None):
    """根据文档结构生成一句话描述

    Args:
        structure: 树形结构
        llm: LLMClient 实例
        model: 可选的模型名称
    """
    prompt = load_prompt("14_generate_doc_description").replace("__STRUCTURE__", str(structure))
    return llm.chat(prompt, model=model)


async def generate_doc_description_async(structure, llm, model=None):
    """异步根据文档结构生成一句话描述。

    用于异步流程，避免阻塞事件循环。
    """
    prompt = load_prompt("14_generate_doc_description").replace(
        "__STRUCTURE__", str(structure)
    )
    return await llm.achat(prompt, model=model)
