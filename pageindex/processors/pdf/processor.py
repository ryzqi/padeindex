"""PDF 主处理器"""
import os
import asyncio
import logging
from io import BytesIO

from ...encoding import count_tokens
from ...config import Config
from ...errors import ConfigError
from ...utils import JsonLogger, get_page_tokens, get_pdf_name
from ...utils.asyncio_utils import run_coroutine_in_new_loop
from ...utils.prompt_loader import load_prompt
from ...tree import (
    write_node_id,
    add_node_text,
    post_processing,
    remove_structure_text,
    create_clean_structure_for_description,
    add_preface_if_needed,
    convert_physical_index_to_int,
)
from ...tree.summary import (
    generate_summaries_for_structure,
    generate_doc_description,
    generate_doc_description_async,
)

DEFAULT_ENCODING_NAME = "o200k_base"

from .toc_detector import check_toc
from .toc_parser import (
    toc_transformer,
    toc_index_extractor,
    calculate_page_offset,
)
from .toc_generator import process_no_toc, page_list_to_group_text
from .toc_validator import (
    verify_toc,
    fix_incorrect_toc_with_retries,
    check_title_appearance_in_start_concurrent,
)

def _require_config(config: Config | None) -> Config:
    if config is None:
        raise ConfigError("缺少 Config 配置")
    if not isinstance(config, Config):
        raise TypeError("config 必须为 pageindex.config.Config")

    if not config.model:
        raise ConfigError("model 缺失，请在 Config 中提供。")

    if not config.encoding_name:
        config = config.merge(encoding_name=DEFAULT_ENCODING_NAME)

    if config.pdf_parser not in ("PyMuPDF", "PyPDF2"):
        raise ConfigError("pdf_parser 仅支持 PyMuPDF 或 PyPDF2")

    for value, name in (
        (config.toc_max_rounds, "toc_max_rounds"),
        (config.toc_max_depth, "toc_max_depth"),
        (config.llm_max_concurrency, "llm_max_concurrency"),
    ):
        if not isinstance(value, int) or value <= 0:
            raise ConfigError(f"{name} 必须为正整数")

    if config.toc_timeout_seconds is not None and not isinstance(
        config.toc_timeout_seconds, (int, float)
    ):
        raise ConfigError("toc_timeout_seconds 必须为数字或 None")

    return config


def remove_page_number(data):
    """移除页码字段"""
    if isinstance(data, dict):
        data.pop("page_number", None)
        for key in list(data.keys()):
            if "nodes" in key:
                remove_page_number(data[key])
    elif isinstance(data, list):
        for item in data:
            remove_page_number(item)
    return data


def extract_matching_page_pairs(toc_page, toc_physical_index, start_page_index):
    """提取匹配的页码对"""
    pairs = []
    for phy_item in toc_physical_index:
        for page_item in toc_page:
            if phy_item.get("title") == page_item.get("title"):
                physical_index = phy_item.get("physical_index")
                if physical_index is not None and int(physical_index) >= start_page_index:
                    pairs.append(
                        {
                            "title": phy_item.get("title"),
                            "page": page_item.get("page"),
                            "physical_index": physical_index,
                        }
                    )
    return pairs


def add_page_offset_to_toc_json(data, offset):
    """添加页码偏移。offset 为 None 时按 0 处理。"""
    if offset is None:
        offset = 0
    for i in range(len(data)):
        if data[i].get("page") is not None and isinstance(data[i]["page"], int):
            data[i]["physical_index"] = data[i]["page"] + offset
            del data[i]["page"]
    return data


async def process_toc_with_page_numbers(
    toc_content,
    toc_page_list,
    page_list,
    toc_check_page_num,
    llm,
    *,
    retry=None,
    max_rounds: int = 6,
    timeout_seconds: float | None = None,
    logger=None,
):
    """处理带页码的目录（异步）。"""
    import copy

    toc_with_page_number = await toc_transformer(
        toc_content, llm, max_rounds=max_rounds, timeout_seconds=timeout_seconds
    )
    logger.info("目录文本解析完成", toc_items=toc_with_page_number)

    toc_no_page_number = remove_page_number(copy.deepcopy(toc_with_page_number))

    start_page_index = (toc_page_list[-1] + 1) if toc_page_list else 0
    main_parts = []
    for page_index in range(
        start_page_index, min(start_page_index + toc_check_page_num, len(page_list))
    ):
        main_parts.append(
            f"<physical_index_{page_index + 1}>\n{page_list[page_index][0]}\n<physical_index_{page_index + 1}>\n\n"
        )
    main_content = "".join(main_parts)

    toc_with_physical_index = await toc_index_extractor(toc_no_page_number, main_content, llm)
    logger.info("提取物理页码后的目录", toc_with_physical_index=toc_with_physical_index)

    toc_with_physical_index = convert_physical_index_to_int(toc_with_physical_index)
    logger.info("转换物理页码为整数", toc_with_physical_index=toc_with_physical_index)

    matching_pairs = extract_matching_page_pairs(
        toc_with_page_number, toc_with_physical_index, start_page_index
    )
    logger.info("目录页与正文标题匹配对", matching_pairs=matching_pairs)

    offset = calculate_page_offset(matching_pairs)
    if offset is None:
        logger.info("页码偏移为空，按 0 处理")
        offset = 0
    logger.info("计算页码偏移", offset=offset)

    toc_with_page_number = add_page_offset_to_toc_json(toc_with_page_number, offset)
    logger.info("补齐偏移后的目录", toc_items=toc_with_page_number)

    toc_with_page_number = await process_none_page_numbers(
        toc_with_page_number, page_list, llm=llm, retry=retry
    )
    logger.info("补全缺失页码后的目录", toc_items=toc_with_page_number)

    return toc_with_page_number


async def process_none_page_numbers(
    toc_items, page_list, start_index=1, llm=None, retry=None
):
    """处理缺失页码的目录项（异步）。"""
    import copy
    from ...utils import extract_json

    async def add_page_number_to_toc(part, structure, llm, retry=None):
        fill_prompt_seq = load_prompt("07_fill_missing_physical_index")

        import json
        prompt = (
            fill_prompt_seq
            + f"\n\nCurrent Partial Document:\n{part}\n\nGiven Structure\n{json.dumps(structure, indent=2, ensure_ascii=False)}\n"
        )

        if llm is None:
            return []

        try:
            if retry is None:
                current_json_raw = await llm.achat(prompt)
            else:
                current_json_raw = await llm.achat(prompt, retry=retry)
        except Exception:
            # LLM 最终失败时跳过补全
            return []

        json_result = extract_json(current_json_raw or "")
        if not isinstance(json_result, list):
            return []

        for item in json_result:
            if isinstance(item, dict) and "start" in item:
                del item["start"]
        return json_result

    for i, item in enumerate(toc_items):
        if item.get("physical_index") is None:
            prev_physical_index = start_index
            for j in range(i - 1, -1, -1):
                if toc_items[j].get("physical_index") is not None:
                    prev_physical_index = toc_items[j]["physical_index"]
                    break

            next_physical_index = start_index + len(page_list) - 1
            for j in range(i + 1, len(toc_items)):
                if toc_items[j].get("physical_index") is not None:
                    next_physical_index = toc_items[j]["physical_index"]
                    break

            if next_physical_index < prev_physical_index:
                next_physical_index = prev_physical_index

            page_contents = []
            for page_index in range(prev_physical_index, next_physical_index + 1):
                list_index = page_index - start_index
                if list_index >= 0 and list_index < len(page_list):
                    page_text = f"<physical_index_{page_index}>\n{page_list[list_index][0]}\n<physical_index_{page_index}>\n\n"
                    page_contents.append(page_text)
                else:
                    continue

            item_copy = copy.deepcopy(item)
            item_copy.pop("page", None)
            result = await add_page_number_to_toc("".join(page_contents), item_copy, llm, retry=retry)
            if (
                isinstance(result, list)
                and result
                and isinstance(result[0], dict)
                and isinstance(result[0].get("physical_index"), str)
                and result[0]["physical_index"].startswith("<physical_index")
            ):
                item["physical_index"] = int(
                    result[0]["physical_index"].split("_")[-1].rstrip(">").strip()
                )
                item.pop("page", None)
            else:
                item["physical_index"] = None

    return toc_items


async def process_toc_no_page_numbers(
    toc_content,
    toc_page_list,
    page_list,
    start_index=1,
    llm=None,
    retry=None,
    encoding_name=None,
    max_rounds: int = 6,
    timeout_seconds: float | None = None,
    logger=None,
):
    """处理无页码的目录（异步）。"""
    import copy
    from ...utils import extract_json

    page_contents = []
    token_lengths = []
    toc_content = await toc_transformer(
        toc_content, llm, max_rounds=max_rounds, timeout_seconds=timeout_seconds
    )
    logger.info("目录文本标准化完成", toc_content=toc_content)
    for page_index in range(start_index, start_index + len(page_list)):
        page_text = f"<physical_index_{page_index}>\n{page_list[page_index - start_index][0]}\n<physical_index_{page_index}>\n\n"
        page_contents.append(page_text)
        token_lengths.append(count_tokens(page_text, encoding_name=encoding_name))

    group_texts = page_list_to_group_text(page_contents, token_lengths)
    logger.info("文本分组完成", group_count=len(group_texts))

    async def add_page_number_to_toc(part, structure, llm, retry=None):
        import json
        fill_prompt_seq = load_prompt("07_fill_missing_physical_index")

        prompt = (
            fill_prompt_seq
            + f"\n\nCurrent Partial Document:\n{part}\n\nGiven Structure\n{json.dumps(structure, indent=2, ensure_ascii=False)}\n"
        )

        if llm is None:
            return structure

        try:
            if retry is None:
                current_json_raw = await llm.achat(prompt)
            else:
                current_json_raw = await llm.achat(prompt, retry=retry)
        except Exception:
            # LLM 最终失败时跳过补全
            return structure

        json_result = extract_json(current_json_raw or "")
        if not isinstance(json_result, list):
            return structure

        for item in json_result:
            if isinstance(item, dict) and "start" in item:
                del item["start"]
        return json_result

    toc_with_page_number = copy.deepcopy(toc_content)
    for group_text in group_texts:
        toc_with_page_number = await add_page_number_to_toc(
            group_text, toc_with_page_number, llm, retry=retry
        )
    logger.info("补全页码后的目录", toc_items=toc_with_page_number)

    toc_with_page_number = convert_physical_index_to_int(toc_with_page_number)
    logger.info("页码字段转换完成", toc_items=toc_with_page_number)

    return toc_with_page_number


def validate_and_truncate_physical_indices(
    toc_with_page_number, page_list_length, start_index=1, logger=None
):
    """校验并截断超出文档长度的 physical_index"""
    if not toc_with_page_number:
        return toc_with_page_number

    max_allowed_page = page_list_length + start_index - 1
    truncated_items = []

    for i, item in enumerate(toc_with_page_number):
        if item.get("physical_index") is not None:
            original_index = item["physical_index"]
            if original_index > max_allowed_page:
                item["physical_index"] = None
                truncated_items.append(
                    {
                        "title": item.get("title", "Unknown"),
                        "original_index": original_index,
                    }
                )
                if logger:
                    logger.info(
                        "移除了超出文档页数的目录项",
                        title=item.get("title", "Unknown"),
                        original_index=original_index,
                        max_allowed_page=max_allowed_page,
                    )

    if truncated_items and logger:
        logger.info("移除目录条目统计", removed_count=len(truncated_items))

    if logger:
        logger.info(
            "文档校验完成",
            total_pages=page_list_length,
            max_allowed_page=max_allowed_page,
            truncated_count=len(truncated_items),
        )
    else:
        logging.info(
            "文档校验完成：total_pages=%s max_allowed_page=%s truncated=%s",
            page_list_length,
            max_allowed_page,
            len(truncated_items),
        )

    return toc_with_page_number


async def meta_processor(
    page_list,
    mode=None,
    toc_content=None,
    toc_page_list=None,
    start_index=1,
    opt=None,
    llm=None,
    logger=None,
):
    """元处理器：根据模式处理目录"""
    if opt is None:
        raise ConfigError("缺少 Config 配置")
    if logger:
        logger.info("开始处理目录", mode=mode, start_index=start_index)
    else:
        logging.info("开始处理目录: mode=%s start_index=%s", mode, start_index)

    if mode == "process_toc_with_page_numbers":
        toc_with_page_number = await process_toc_with_page_numbers(
            toc_content,
            toc_page_list,
            page_list,
            toc_check_page_num=opt.toc_check_page_num,
            llm=llm,
            retry=opt.retry,
            max_rounds=opt.toc_max_rounds,
            timeout_seconds=opt.toc_timeout_seconds,
            logger=logger,
        )
    elif mode == "process_toc_no_page_numbers":
        toc_with_page_number = await process_toc_no_page_numbers(
            toc_content,
            toc_page_list,
            page_list,
            llm=llm,
            retry=opt.retry,
            encoding_name=opt.encoding_name,
            max_rounds=opt.toc_max_rounds,
            timeout_seconds=opt.toc_timeout_seconds,
            logger=logger,
        )
    else:
        toc_with_page_number = await process_no_toc(
            page_list,
            start_index=start_index,
            llm=llm,
            encoding_name=opt.encoding_name,
            logger=logger,
        )

    toc_with_page_number = [
        item for item in toc_with_page_number if item.get("physical_index") is not None
    ]

    toc_with_page_number = validate_and_truncate_physical_indices(
        toc_with_page_number, len(page_list), start_index=start_index, logger=logger
    )

    accuracy, incorrect_results = await verify_toc(
        page_list, toc_with_page_number, start_index=start_index, llm=llm
    )

    logger.info(
        "目录校验结果",
        mode=mode,
        accuracy=accuracy,
        incorrect_results=incorrect_results,
    )

    if accuracy == 1.0 and len(incorrect_results) == 0:
        return toc_with_page_number
    if accuracy > 0.6 and len(incorrect_results) > 0:
        toc_with_page_number, incorrect_results = await fix_incorrect_toc_with_retries(
            toc_with_page_number,
            page_list,
            incorrect_results,
            start_index=start_index,
            max_attempts=3,
            llm=llm,
            logger=logger,
        )
        return toc_with_page_number
    else:
        if mode == "process_toc_with_page_numbers":
            return await meta_processor(
                page_list,
                mode="process_toc_no_page_numbers",
                toc_content=toc_content,
                toc_page_list=toc_page_list,
                start_index=start_index,
                opt=opt,
                llm=llm,
                logger=logger,
            )
        elif mode == "process_toc_no_page_numbers":
            return await meta_processor(
                page_list,
                mode="process_no_toc",
                start_index=start_index,
                opt=opt,
                llm=llm,
                logger=logger,
            )
        else:
            raise Exception("Processing failed")


async def process_large_node_recursively(
    node, page_list, opt=None, llm=None, logger=None, depth: int = 0
):
    """递归处理大节点（有界深度 + 分批并发）。"""
    if opt is None:
        raise ConfigError("缺少 Config 配置")
    max_depth = opt.toc_max_depth
    if depth >= max_depth:
        if logger:
            logger.info(
                "递归深度达到上限，停止继续拆分",
                title=node.get("title"),
                depth=depth,
                max_depth=max_depth,
            )
        return node

    node_page_list = page_list[node["start_index"] - 1 : node["end_index"]]
    token_num = sum([page[1] for page in node_page_list])

    if (
        node["end_index"] - node["start_index"] > opt.max_page_num_each_node
        and token_num >= opt.max_token_num_each_node
    ):
        if logger:
            logger.info(
                "检测到大节点，触发递归拆分",
                title=node.get("title"),
                start_index=node.get("start_index"),
                end_index=node.get("end_index"),
                token_num=token_num,
            )
        else:
            logging.info(
                "检测到大节点: title=%s start=%s end=%s tokens=%s",
                node.get("title"),
                node.get("start_index"),
                node.get("end_index"),
                token_num,
            )

        node_toc_tree = await meta_processor(
            node_page_list,
            mode="process_no_toc",
            start_index=node["start_index"],
            opt=opt,
            llm=llm,
            logger=logger,
        )
        node_toc_tree = await check_title_appearance_in_start_concurrent(
            node_toc_tree, page_list, llm=llm, logger=logger
        )

        valid_node_toc_items = [
            item for item in node_toc_tree if item.get("physical_index") is not None
        ]

        if (
            valid_node_toc_items
            and node["title"].strip() == valid_node_toc_items[0]["title"].strip()
        ):
            node["nodes"] = post_processing(valid_node_toc_items[1:], node["end_index"])
            node["end_index"] = (
                valid_node_toc_items[1]["start_index"]
                if len(valid_node_toc_items) > 1
                else node["end_index"]
            )
        else:
            node["nodes"] = post_processing(valid_node_toc_items, node["end_index"])
            node["end_index"] = (
                valid_node_toc_items[0]["start_index"]
                if valid_node_toc_items
                else node["end_index"]
            )

    if "nodes" in node and node["nodes"]:
        children = node["nodes"]
        batch_size = opt.llm_max_concurrency
        batch_size = max(1, int(batch_size))
        for i in range(0, len(children), batch_size):
            batch = children[i : i + batch_size]
            tasks = [
                process_large_node_recursively(
                    child_node,
                    page_list,
                    opt,
                    llm=llm,
                    logger=logger,
                    depth=depth + 1,
                )
                for child_node in batch
            ]
            await asyncio.gather(*tasks)

    return node


async def tree_parser(page_list, opt, llm=None, doc=None, logger=None):
    """解析文档树结构"""
    check_toc_result = await check_toc(
        page_list, llm, opt.toc_check_page_num, logger=logger
    )
    logger.info("目录检测结果", result=check_toc_result)

    if (
        check_toc_result.get("toc_content")
        and check_toc_result["toc_content"].strip()
        and check_toc_result["page_index_given_in_toc"] == "yes"
    ):
        toc_with_page_number = await meta_processor(
            page_list,
            mode="process_toc_with_page_numbers",
            start_index=1,
            toc_content=check_toc_result["toc_content"],
            toc_page_list=check_toc_result["toc_page_list"],
            opt=opt,
            llm=llm,
            logger=logger,
        )
    else:
        toc_with_page_number = await meta_processor(
            page_list, mode="process_no_toc", start_index=1, opt=opt, llm=llm, logger=logger
        )

    toc_with_page_number = add_preface_if_needed(toc_with_page_number)
    toc_with_page_number = await check_title_appearance_in_start_concurrent(
        toc_with_page_number, page_list, llm=llm, logger=logger
    )

    valid_toc_items = [
        item for item in toc_with_page_number if item.get("physical_index") is not None
    ]

    toc_tree = post_processing(valid_toc_items, len(page_list))

    batch_size = opt.llm_max_concurrency
    for i in range(0, len(toc_tree), batch_size):
        batch = toc_tree[i : i + batch_size]
        tasks = [
            process_large_node_recursively(
                node, page_list, opt, llm=llm, logger=logger, depth=0
            )
            for node in batch
        ]
        await asyncio.gather(*tasks)

    return toc_tree


class PDFProcessor:
    """PDF 文档处理器"""

    def process(self, doc, llm_client, config: Config | None = None):
        """同步处理 PDF 文档。

        注意：若当前线程已有运行中的事件循环，请改用 aprocess()/AsyncPageIndex。
        """
        if llm_client is None:
            raise ValueError("llm_client 必填")
        return run_coroutine_in_new_loop(
            self.process_async(doc, llm_client, config),
            running_loop_error="检测到正在运行的事件循环，请使用 AsyncPageIndex 或 aprocess()",
            aclose_targets=(llm_client,),
        )

    async def process_async(self, doc, llm_client, config: Config | None = None):
        """异步处理 PDF 文档"""
        if llm_client is None:
            raise ValueError("llm_client 必填")
        opt = _require_config(config)

        logger = JsonLogger(doc)

        is_valid_pdf = (
            isinstance(doc, str) and os.path.isfile(doc) and doc.lower().endswith(".pdf")
        ) or isinstance(doc, BytesIO)
        if not is_valid_pdf:
            raise ValueError("Unsupported input type. Expected a PDF file path or BytesIO object.")

        logging.info("开始解析 PDF")
        page_list = get_page_tokens(
            doc,
            model=opt.model,
            encoding_name=opt.encoding_name,
            pdf_parser=opt.pdf_parser,
        )

        logger.info("总页数统计", total_page_number=len(page_list))
        logger.info("总 token 数统计", total_token=sum([page[1] for page in page_list]))

        structure = await tree_parser(page_list, opt, llm=llm_client, doc=doc, logger=logger)
        if opt.if_add_node_id == "yes":
            write_node_id(structure)
        if opt.if_add_node_text == "yes":
            add_node_text(structure, page_list)
        if opt.if_add_node_summary == "yes":
            if opt.if_add_node_text == "no":
                add_node_text(structure, page_list)
            from ...tree import structure_to_list

            nodes = structure_to_list(structure)
            await generate_summaries_for_structure(
                structure, llm=llm_client, model=opt.model, nodes=nodes
            )
            if opt.if_add_node_text == "no":
                remove_structure_text(structure)
            if opt.if_add_doc_description == "yes":
                clean_structure = create_clean_structure_for_description(structure)
                doc_description = await generate_doc_description_async(
                    clean_structure, llm=llm_client, model=opt.model
                )
                return {
                    "doc_name": get_pdf_name(doc),
                    "doc_description": doc_description,
                    "structure": structure,
                }
        return {
            "doc_name": get_pdf_name(doc),
            "structure": structure,
        }

    async def aprocess(self, doc, llm_client, config: Config | None = None):
        """异步处理 PDF 文档（process_async 的别名，便于统一调用）。"""
        return await self.process_async(doc, llm_client, config)

    def _process_impl(self, doc, llm_client, opt):
        """内部实现函数"""
        if opt is None:
            raise ValueError("缺少处理配置")
        logger = JsonLogger(doc)

        is_valid_pdf = (
            isinstance(doc, str) and os.path.isfile(doc) and doc.lower().endswith(".pdf")
        ) or isinstance(doc, BytesIO)
        if not is_valid_pdf:
            raise ValueError("Unsupported input type. Expected a PDF file path or BytesIO object.")

        logging.info("开始解析 PDF")
        page_list = get_page_tokens(
            doc,
            model=opt.model,
            encoding_name=opt.encoding_name,
            pdf_parser=opt.pdf_parser,
        )

        logger.info("总页数统计", total_page_number=len(page_list))
        logger.info("总 token 数统计", total_token=sum([page[1] for page in page_list]))

        async def page_index_builder():
            structure = await tree_parser(page_list, opt, llm=llm_client, doc=doc, logger=logger)
            if opt.if_add_node_id == "yes":
                write_node_id(structure)
            if opt.if_add_node_text == "yes":
                add_node_text(structure, page_list)
            if opt.if_add_node_summary == "yes":
                if opt.if_add_node_text == "no":
                    add_node_text(structure, page_list)

                from ...tree import structure_to_list

                nodes = structure_to_list(structure)
                await generate_summaries_for_structure(
                    structure, llm=llm_client, model=opt.model, nodes=nodes
                )

                if opt.if_add_node_text == "no":
                    remove_structure_text(structure)

                if opt.if_add_doc_description == "yes":
                    clean_structure = create_clean_structure_for_description(structure)
                    doc_description = await generate_doc_description_async(
                        clean_structure, llm=llm_client, model=opt.model
                    )
                    return {
                        "doc_name": get_pdf_name(doc),
                        "doc_description": doc_description,
                        "structure": structure,
                    }
            return {
                "doc_name": get_pdf_name(doc),
                "structure": structure,
            }

        return run_coroutine_in_new_loop(
            page_index_builder(),
            running_loop_error="检测到正在运行的事件循环，请使用 AsyncPageIndex 或 aprocess()",
            aclose_targets=(llm_client,),
        )
