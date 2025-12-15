"""目录验证模块"""

from __future__ import annotations

import asyncio
import copy
import logging
import random

from ...utils import extract_json
from ...utils.prompt_loader import load_prompt
from ...tree import convert_physical_index_to_int


async def check_title_appearance(item, page_list, start_index, llm):
    """检查标题是否出现在对应页面。"""
    title = item.get("title")
    physical_index = item.get("physical_index")
    if physical_index is None:
        return {
            "list_index": item.get("list_index"),
            "answer": "no",
            "title": title,
            "page_number": None,
        }

    page_number = physical_index
    list_idx = page_number - start_index
    if list_idx < 0 or list_idx >= len(page_list):
        return {
            "list_index": item.get("list_index"),
            "answer": "no",
            "title": title,
            "page_number": page_number,
        }

    page_text = page_list[list_idx][0]
    prompt = (
        load_prompt("10_check_title_appearance")
        .replace("__TITLE__", str(title))
        .replace("__PAGE_TEXT__", str(page_text))
    )

    response = await llm.achat(prompt)
    response = extract_json(response)
    answer = response.get("answer", "no")
    return {
        "list_index": item.get("list_index"),
        "answer": answer,
        "title": title,
        "page_number": page_number,
    }


async def check_title_appearance_in_start(title, page_text, llm, logger=None):
    """检查标题是否位于页首。"""
    prompt = (
        load_prompt("11_check_title_appearance_in_start")
        .replace("__TITLE__", str(title))
        .replace("__PAGE_TEXT__", str(page_text))
    )

    response = await llm.achat(prompt)
    response = extract_json(response)
    if logger:
        logger.info("标题页首检测结果", response=response)
    return response.get("start_begin", "no")


async def check_title_appearance_in_start_concurrent(structure, page_list, llm, logger=None):
    """并发校验标题是否位于页首。"""
    if logger:
        logger.info("开始并发校验标题是否位于页首")

    for item in structure:
        if item.get("physical_index") is None:
            item["appear_start"] = "no"

    tasks = []
    valid_items = []
    for item in structure:
        if item.get("physical_index") is not None:
            idx = item["physical_index"] - 1
            if 0 <= idx < len(page_list):
                page_text = page_list[idx][0]
                tasks.append(
                    check_title_appearance_in_start(item["title"], page_text, llm, logger)
                )
                valid_items.append(item)

    results = await asyncio.gather(*tasks, return_exceptions=True)
    for item, result in zip(valid_items, results):
        if isinstance(result, Exception):
            if logger:
                logger.error("标题页首校验失败", title=item.get("title"), error=str(result))
            item["appear_start"] = "no"
        else:
            item["appear_start"] = result

    return structure


async def verify_toc(page_list, list_result, start_index, llm, N=None):
    """校验目录准确性。"""
    last_physical_index = None
    for item in reversed(list_result):
        if item.get("physical_index") is not None:
            last_physical_index = item["physical_index"]
            break

    if last_physical_index is None or last_physical_index < len(page_list) / 2:
        return 0, []

    if N is None:
        sample_indices = range(0, len(list_result))
    else:
        N = min(N, len(list_result))
        sample_indices = random.sample(range(0, len(list_result)), N)

    indexed_sample_list = []
    for idx in sample_indices:
        item = list_result[idx]
        if item.get("physical_index") is not None:
            item_with_index = item.copy()
            item_with_index["list_index"] = idx
            indexed_sample_list.append(item_with_index)

    tasks = [
        check_title_appearance(item, page_list, start_index, llm)
        for item in indexed_sample_list
    ]
    results = await asyncio.gather(*tasks)

    correct_count = 0
    incorrect_results = []
    for result in results:
        if result.get("answer") == "yes":
            correct_count += 1
        else:
            incorrect_results.append(result)

    checked_count = len(results)
    accuracy = correct_count / checked_count if checked_count > 0 else 0
    logging.info("目录校验准确率: %.2f%%", accuracy * 100)
    return accuracy, incorrect_results


async def single_toc_item_index_fixer(section_title, content, llm):
    """修复单个目录项的页码（异步）。"""
    tob_extractor_prompt = load_prompt("12_single_toc_item_index_fixer")
    prompt = (
        tob_extractor_prompt
        + "\nSection Title:\n"
        + str(section_title)
        + "\nDocument pages:\n"
        + content
    )
    response = await llm.achat(prompt)
    json_content = extract_json(response)
    return convert_physical_index_to_int(json_content.get("physical_index"))


async def fix_incorrect_toc(
    toc_with_page_number,
    page_list,
    incorrect_results,
    start_index,
    llm,
    logger=None,
):
    """修复错误的目录项。"""
    incorrect_indices = {result["list_index"] for result in incorrect_results}
    end_index = len(page_list) + start_index - 1

    incorrect_results_and_range_logs = []

    async def process_and_check_item(incorrect_item):
        list_index = incorrect_item["list_index"]

        if list_index < 0 or list_index >= len(toc_with_page_number):
            return {
                "list_index": list_index,
                "title": incorrect_item.get("title"),
                "physical_index": incorrect_item.get("physical_index"),
                "is_valid": False,
            }

        prev_correct = None
        for i in range(list_index - 1, -1, -1):
            if i not in incorrect_indices and 0 <= i < len(toc_with_page_number):
                physical_index = toc_with_page_number[i].get("physical_index")
                if physical_index is not None:
                    prev_correct = physical_index
                    break
        if prev_correct is None:
            prev_correct = start_index - 1

        next_correct = None
        for i in range(list_index + 1, len(toc_with_page_number)):
            if i not in incorrect_indices and 0 <= i < len(toc_with_page_number):
                physical_index = toc_with_page_number[i].get("physical_index")
                if physical_index is not None:
                    next_correct = physical_index
                    break
        if next_correct is None:
            next_correct = end_index

        incorrect_results_and_range_logs.append(
            {
                "list_index": list_index,
                "title": incorrect_item.get("title"),
                "prev_correct": prev_correct,
                "next_correct": next_correct,
            }
        )

        page_contents = []
        for page_index in range(prev_correct, next_correct + 1):
            list_idx = page_index - start_index
            if 0 <= list_idx < len(page_list):
                page_contents.append(
                    f"<physical_index_{page_index}>\n{page_list[list_idx][0]}\n<physical_index_{page_index}>\n\n"
                )
        content_range = "".join(page_contents)

        physical_index_int = await single_toc_item_index_fixer(
            incorrect_item.get("title"), content_range, llm
        )

        check_item = incorrect_item.copy()
        check_item["physical_index"] = physical_index_int
        check_result = await check_title_appearance(check_item, page_list, start_index, llm)

        return {
            "list_index": list_index,
            "title": incorrect_item.get("title"),
            "physical_index": physical_index_int,
            "is_valid": check_result.get("answer") == "yes",
        }

    tasks = [process_and_check_item(item) for item in incorrect_results]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    results = [r for r in results if not isinstance(r, Exception)]

    invalid_results = []
    for result in results:
        if result.get("is_valid"):
            list_idx = result["list_index"]
            if 0 <= list_idx < len(toc_with_page_number):
                toc_with_page_number[list_idx]["physical_index"] = result["physical_index"]
            else:
                invalid_results.append(result)
        else:
            invalid_results.append(result)

    if logger:
        logger.info("需要修正的条目及范围日志", items=incorrect_results_and_range_logs)
        logger.info("无效修正结果", items=invalid_results)

    return toc_with_page_number, invalid_results


async def fix_incorrect_toc_with_retries(
    toc_with_page_number,
    page_list,
    incorrect_results,
    start_index,
    max_attempts,
    llm,
    logger=None,
):
    """带重试的目录修复。"""
    fix_attempt = 0
    current_toc = toc_with_page_number
    current_incorrect = incorrect_results

    while current_incorrect:
        current_toc, current_incorrect = await fix_incorrect_toc(
            current_toc, page_list, current_incorrect, start_index, llm, logger
        )

        fix_attempt += 1
        if fix_attempt >= max_attempts:
            if logger:
                logger.info("达到最大修复尝试次数", max_attempts=max_attempts)
            break

    return current_toc, current_incorrect
