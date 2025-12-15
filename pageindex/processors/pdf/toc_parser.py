"""目录解析模块"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from ...errors import TocParseError
from ...utils import extract_json, extract_json_strict, get_json_content
from ...utils.prompt_loader import load_prompt
from ...tree import convert_page_to_int


async def detect_page_index(toc_content, llm) -> str:
    """检测目录是否包含页码。"""
    prompt = load_prompt("02_detect_page_index_in_toc").replace(
        "__TOC_CONTENT__", str(toc_content)
    )
    response = await llm.achat(prompt)
    json_content = extract_json(response)
    return json_content.get("page_index_given_in_toc", "no")


async def toc_extractor(page_list, toc_page_list, llm):
    """提取目录内容。"""

    def transform_dots_to_colon(text: str) -> str:
        text = re.sub(r"\.{5,}", ": ", text)
        text = re.sub(r"(?:\. ){5,}\.?", ": ", text)
        return text

    parts = []
    for page_index in toc_page_list:
        if 0 <= page_index < len(page_list):
            parts.append(page_list[page_index][0])
    toc_content = transform_dots_to_colon("".join(parts))
    has_page_index = await detect_page_index(toc_content, llm)

    return {"toc_content": toc_content, "page_index_given_in_toc": has_page_index}


async def check_if_toc_transformation_is_complete(content, toc, llm) -> str:
    """检查目录转换是否完整。"""
    prompt = load_prompt("04_check_toc_transform_complete")
    prompt = (
        prompt
        + "\n Raw Table of contents:\n"
        + content
        + "\n Cleaned Table of contents:\n"
        + toc
    )
    response = await llm.achat(prompt)
    json_content = extract_json(response)
    return json_content.get("completed", "no")


async def _toc_transformer_impl(toc_content: str, llm, *, max_rounds: int) -> list[dict]:
    init_prompt = load_prompt("03_toc_transform_init")
    prompt = init_prompt + "\n Given table of contents\n:" + toc_content
    last_complete_raw = await llm.achat(prompt)

    if_complete = await check_if_toc_transformation_is_complete(
        toc_content, last_complete_raw, llm
    )
    if if_complete == "yes":
        try:
            last_complete = extract_json_strict(last_complete_raw)
            cleaned = convert_page_to_int(last_complete.get("table_of_contents", []))
            return cleaned if isinstance(cleaned, list) else []
        except Exception as e:
            logging.warning("目录解析 strict 失败，降级为 lenient: %s", e)

    last_complete_text = get_json_content(last_complete_raw)
    rounds = 0
    while if_complete != "yes" and rounds < max_rounds:
        rounds += 1
        position = last_complete_text.rfind("}")
        if position != -1:
            last_complete_text = last_complete_text[: position + 2]

        prompt = (
            load_prompt("05_toc_transform_continue")
            .replace("__TOC_CONTENT__", str(toc_content))
            .replace("__LAST_COMPLETE__", str(last_complete_text))
        )
        new_complete = await llm.achat(prompt)
        if new_complete.startswith("```json"):
            new_complete = get_json_content(new_complete)
        last_complete_text = last_complete_text + new_complete

        if_complete = await check_if_toc_transformation_is_complete(
            toc_content, last_complete_text, llm
        )

    if if_complete != "yes":
        logging.warning("toc_transformer 超过 max_rounds=%s，返回 best-effort 结果", max_rounds)

    try:
        final_obj = json.loads(last_complete_text)
        toc_list = final_obj.get("table_of_contents", final_obj)
        cleaned = convert_page_to_int(toc_list if isinstance(toc_list, list) else [])
        return cleaned if isinstance(cleaned, list) else []
    except Exception as e:
        raise TocParseError("目录解析失败，已降级为空结构", raw=last_complete_text) from e


async def toc_transformer(
    toc_content: str,
    llm,
    *,
    max_rounds: int = 6,
    timeout_seconds: float | None = None,
) -> list[dict]:
    """将目录转换为结构化格式（有界续写 + best-effort 降级）。"""
    max_rounds = max(1, int(max_rounds))
    try:
        if timeout_seconds and timeout_seconds > 0:
            return await asyncio.wait_for(
                _toc_transformer_impl(toc_content, llm, max_rounds=max_rounds),
                timeout=timeout_seconds,
            )
        return await _toc_transformer_impl(toc_content, llm, max_rounds=max_rounds)
    except asyncio.TimeoutError as e:
        raise TocParseError("目录解析超时，已降级为空结构", raw=toc_content) from e
    except TocParseError:
        raise
    except Exception as e:
        raise TocParseError("目录解析失败，已降级为空结构", raw=toc_content) from e


async def toc_index_extractor(toc, content, llm):
    """提取目录物理页码。"""
    tob_extractor_prompt = load_prompt("06_toc_index_extract_physical")
    prompt = (
        tob_extractor_prompt
        + "\nTable of contents:\n"
        + str(toc)
        + "\nDocument pages:\n"
        + content
    )
    response = await llm.achat(prompt)
    json_content = extract_json(response)
    return json_content


def calculate_page_offset(pairs):
    """计算页码偏移量。"""
    differences = []
    for pair in pairs:
        try:
            physical_index = pair["physical_index"]
            page_number = pair["page"]
            differences.append(physical_index - page_number)
        except (KeyError, TypeError):
            continue

    if not differences:
        return None

    difference_counts = {}
    for diff in differences:
        difference_counts[diff] = difference_counts.get(diff, 0) + 1

    most_common = max(difference_counts.items(), key=lambda x: x[1])[0]
    return most_common
