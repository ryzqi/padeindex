"""目录生成模块"""

from __future__ import annotations

import json
import math
import logging

from ...utils import extract_json
from ...utils.prompt_loader import load_prompt
from ...encoding import count_tokens
from ...tree import convert_physical_index_to_int


def page_list_to_group_text(page_contents, token_lengths, max_tokens=20000, overlap_page=1):
    """将页面列表分组为文本块。"""
    num_tokens = sum(token_lengths)

    if num_tokens <= max_tokens:
        return ["".join(page_contents)]

    subsets = []
    current_subset = []
    current_token_count = 0

    expected_parts_num = math.ceil(num_tokens / max_tokens)
    average_tokens_per_part = math.ceil(((num_tokens / expected_parts_num) + max_tokens) / 2)

    for i, (page_content, page_tokens) in enumerate(zip(page_contents, token_lengths)):
        if current_token_count + page_tokens > average_tokens_per_part:
            subsets.append("".join(current_subset))
            overlap_start = max(i - overlap_page, 0)
            current_subset = page_contents[overlap_start:i]
            current_token_count = sum(token_lengths[overlap_start:i])

        current_subset.append(page_content)
        current_token_count += page_tokens

    if current_subset:
        subsets.append("".join(current_subset))

    logging.debug("page_list_to_group_text 分组数=%s", len(subsets))
    return subsets


async def generate_toc_init(part, llm):
    """生成初始目录结构。"""
    prompt = load_prompt("08_generate_toc_init_no_toc")
    prompt = prompt + "\nGiven text\n:" + part
    response = await llm.achat(prompt)
    return extract_json(response)


async def generate_toc_continue(toc_content, part, llm):
    """续写目录结构。"""
    prompt = load_prompt("09_generate_toc_continue_no_toc")
    prompt = (
        prompt
        + "\nGiven text\n:"
        + part
        + "\nPrevious tree structure\n:"
        + json.dumps(toc_content, indent=2, ensure_ascii=False)
    )
    response = await llm.achat(prompt)
    return extract_json(response)


async def process_no_toc(page_list, start_index, llm, encoding_name, logger):
    """处理无目录文档。"""
    page_contents = []
    token_lengths = []
    for page_index in range(start_index, start_index + len(page_list)):
        page_text = (
            f"<physical_index_{page_index}>\n"
            f"{page_list[page_index - start_index][0]}\n"
            f"<physical_index_{page_index}>\n\n"
        )
        page_contents.append(page_text)
        token_lengths.append(count_tokens(page_text, encoding_name=encoding_name))

    group_texts = page_list_to_group_text(page_contents, token_lengths)
    logger.info("文本分组完成", group_count=len(group_texts))

    toc_with_page_number = await generate_toc_init(group_texts[0], llm)
    for group_text in group_texts[1:]:
        additional = await generate_toc_continue(toc_with_page_number, group_text, llm)
        if isinstance(additional, list):
            toc_with_page_number.extend(additional)

    logger.info("初始目录生成完成", toc_items=toc_with_page_number)

    toc_with_page_number = convert_physical_index_to_int(toc_with_page_number)
    logger.info("页码字段转换完成", toc_items=toc_with_page_number)

    return toc_with_page_number
