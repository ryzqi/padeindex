"""目录检测模块"""

from __future__ import annotations

import logging

from ...utils import extract_json
from ...utils.prompt_loader import load_prompt


async def toc_detector_single_page(content, llm) -> str:
    """检测单页是否包含目录。"""
    prompt = load_prompt("01_toc_detect_single_page").replace("__CONTENT__", str(content))
    response = await llm.achat(prompt)
    json_content = extract_json(response)
    return json_content.get("toc_detected", "no")


async def find_toc_pages(
    start_page_index,
    page_list,
    llm,
    toc_check_page_num,
    logger=None,
    max_scan_pages=None,
    max_gap_pages=2,
    allow_multi_segment=True,
):
    """扫描目录页。"""
    if max_scan_pages is None or max_scan_pages <= 0:
        max_scan_pages = toc_check_page_num
    max_scan_pages = min(max_scan_pages, max(0, len(page_list) - start_page_index))

    toc_page_list = []
    consecutive_gap = 0
    have_hit = False

    for offset in range(max_scan_pages):
        i = start_page_index + offset
        if i < 0 or i >= len(page_list):
            break

        detected_result = await toc_detector_single_page(page_list[i][0], llm)

        if detected_result == "yes":
            toc_page_list.append(i)
            have_hit = True
            consecutive_gap = 0
            if logger:
                logger.info("检测到目录页", page_index=i)
        else:
            if have_hit:
                consecutive_gap += 1
                if consecutive_gap > max_gap_pages:
                    if allow_multi_segment:
                        have_hit = False
                        consecutive_gap = 0
                        if logger:
                            logger.info("目录段落结束，继续向后尝试发现新段", last_page=i - 1)
                    else:
                        if logger:
                            logger.info("目录页序列结束", last_page=i - 1)
                        break

    if not toc_page_list:
        if logger:
            logger.info("未检测到目录页")
        else:
            logging.info("未检测到目录页")
    else:
        if logger:
            logger.info("目录页扫描完成", toc_pages=toc_page_list)
        else:
            logging.info("目录页扫描完成，页数=%s", len(toc_page_list))

    return toc_page_list


async def check_toc(page_list, llm, toc_check_page_num, logger=None):
    """检查文档是否包含目录。"""
    from .toc_parser import toc_extractor

    toc_page_list = await find_toc_pages(
        start_page_index=0,
        page_list=page_list,
        llm=llm,
        toc_check_page_num=toc_check_page_num,
        logger=logger,
    )

    if len(toc_page_list) == 0:
        extended_limit = min(len(page_list), max(toc_check_page_num * 2, 30))
        toc_page_list = await find_toc_pages(
            start_page_index=0,
            page_list=page_list,
            llm=llm,
            toc_check_page_num=toc_check_page_num,
            logger=logger,
            max_scan_pages=extended_limit,
            allow_multi_segment=True,
        )

    if len(toc_page_list) == 0:
        return {
            "toc_content": None,
            "toc_page_list": [],
            "page_index_given_in_toc": "no",
        }

    toc_json = await toc_extractor(page_list, toc_page_list, llm)

    if toc_json.get("page_index_given_in_toc") == "yes":
        return {
            "toc_content": toc_json.get("toc_content"),
            "toc_page_list": toc_page_list,
            "page_index_given_in_toc": "yes",
        }

    # 目录段无页码：尝试向后继续扫描，直到超过 toc_check_page_num 限制。
    current_start_index = toc_page_list[-1] + 1
    while (
        toc_json.get("page_index_given_in_toc") == "no"
        and current_start_index < len(page_list)
        and current_start_index < toc_check_page_num
    ):
        additional_toc_pages = await find_toc_pages(
            start_page_index=current_start_index,
            page_list=page_list,
            llm=llm,
            toc_check_page_num=toc_check_page_num,
            logger=logger,
        )

        if len(additional_toc_pages) == 0:
            break

        additional_toc_json = await toc_extractor(page_list, additional_toc_pages, llm)
        if additional_toc_json.get("page_index_given_in_toc") == "yes":
            return {
                "toc_content": additional_toc_json.get("toc_content"),
                "toc_page_list": additional_toc_pages,
                "page_index_given_in_toc": "yes",
            }

        current_start_index = additional_toc_pages[-1] + 1

    return {
        "toc_content": toc_json.get("toc_content"),
        "toc_page_list": toc_page_list,
        "page_index_given_in_toc": "no",
    }
