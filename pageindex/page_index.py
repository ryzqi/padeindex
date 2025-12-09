import os
import json
import copy
import math
import random
import re
import asyncio
from io import BytesIO

from .utils import (
    ChatGPT_API,
    ChatGPT_API_async,
    ChatGPT_API_with_finish_reason,
    ConfigLoader,
    JsonLogger,
    add_node_text,
    add_preface_if_needed,
    convert_page_to_int,
    convert_physical_index_to_int,
    count_tokens,
    create_clean_structure_for_description,
    extract_json,
    generate_doc_description,
    generate_summaries_for_structure,
    get_json_content,
    get_page_tokens,
    get_pdf_name,
    post_processing,
    remove_structure_text,
    write_node_id,
)


################### 标题校验 #########################################################
async def check_title_appearance(item, page_list, start_index=1, model=None):
    title = item["title"]
    if "physical_index" not in item or item["physical_index"] is None:
        return {
            "list_index": item.get("list_index"),
            "answer": "no",
            "title": title,
            "page_number": None,
        }

    page_number = item["physical_index"]
    page_text = page_list[page_number - start_index][0]

    prompt = f"""
    Your job is to check if the given section appears or starts in the given page_text.

    Note: do fuzzy matching, ignore any space inconsistency in the page_text.

    The given section title is {title}.
    The given page_text is {page_text}.
    
    Reply format:
    {{
        
        "thinking": <why do you think the section appears or starts in the page_text>
        "answer": "yes or no" (yes if the section appears or starts in the page_text, no otherwise)
    }}
    Directly return the final JSON structure. Do not output anything else."""

    response = await ChatGPT_API_async(model=model, prompt=prompt)
    response = extract_json(response)
    if "answer" in response:
        answer = response["answer"]
    else:
        answer = "no"
    return {
        "list_index": item["list_index"],
        "answer": answer,
        "title": title,
        "page_number": page_number,
    }


async def check_title_appearance_in_start(title, page_text, model=None, logger=None):
    prompt = f"""
    You will be given the current section title and the current page_text.
    Your job is to check if the current section starts in the beginning of the given page_text.
    If there are other contents before the current section title, then the current section does not start in the beginning of the given page_text.
    If the current section title is the first content in the given page_text, then the current section starts in the beginning of the given page_text.

    Note: do fuzzy matching, ignore any space inconsistency in the page_text.

    The given section title is {title}.
    The given page_text is {page_text}.
    
    reply format:
    {{
        "thinking": <why do you think the section appears or starts in the page_text>
        "start_begin": "yes or no" (yes if the section starts in the beginning of the page_text, no otherwise)
    }}
    Directly return the final JSON structure. Do not output anything else."""

    response = await ChatGPT_API_async(model=model, prompt=prompt)
    response = extract_json(response)
    if logger:
        logger.info("标题页首检测结果", response=response)
    return response.get("start_begin", "no")


async def check_title_appearance_in_start_concurrent(
    structure, page_list, model=None, logger=None
):
    if logger:
        logger.info("开始并发校验标题是否位于页首")

    # 跳过缺少 physical_index 的条目
    for item in structure:
        if item.get("physical_index") is None:
            item["appear_start"] = "no"

    # 仅处理具有有效 physical_index 的条目
    tasks = []
    valid_items = []
    for item in structure:
        if item.get("physical_index") is not None:
            page_text = page_list[item["physical_index"] - 1][0]
            tasks.append(
                check_title_appearance_in_start(
                    item["title"], page_text, model=model, logger=logger
                )
            )
            valid_items.append(item)

    results = await asyncio.gather(*tasks, return_exceptions=True)
    for item, result in zip(valid_items, results):
        if isinstance(result, Exception):
            if logger:
                logger.error(
                    "标题页首校验失败",
                    title=item["title"],
                    error=str(result),
                )
            item["appear_start"] = "no"
        else:
            item["appear_start"] = result

    return structure


def toc_detector_single_page(content, model=None):
    prompt = f"""
    Your job is to detect if there is a table of content provided in the given text.

    Given text: {content}

    return the following JSON format:
    {{
        "thinking": <why do you think there is a table of content in the given text>
        "toc_detected": "<yes or no>",
    }}

    Directly return the final JSON structure. Do not output anything else.
    Please note: abstract,summary, notation list, figure list, table list, etc. are not table of contents."""

    response = ChatGPT_API(model=model, prompt=prompt)
    # 调试打印模型返回内容
    json_content = extract_json(response)
    return json_content["toc_detected"]


def check_if_toc_extraction_is_complete(content, toc, model=None):
    prompt = """
    You are given a partial document  and a  table of contents.
    Your job is to check if the  table of contents is complete, which it contains all the main sections in the partial document.

    Reply format:
    {
        "thinking": <why do you think the table of contents is complete or not>
        "completed": "yes" or "no"
    }
    Directly return the final JSON structure. Do not output anything else."""

    prompt = prompt + "\n Document:\n" + content + "\n Table of contents:\n" + toc
    response = ChatGPT_API(model=model, prompt=prompt)
    json_content = extract_json(response)
    return json_content["completed"]


def check_if_toc_transformation_is_complete(content, toc, model=None):
    prompt = """
    You are given a raw table of contents and a  table of contents.
    Your job is to check if the  table of contents is complete.

    Reply format:
    {
        "thinking": <why do you think the cleaned table of contents is complete or not>
        "completed": "yes" or "no"
    }
    Directly return the final JSON structure. Do not output anything else."""

    prompt = (
        prompt
        + "\n Raw Table of contents:\n"
        + content
        + "\n Cleaned Table of contents:\n"
        + toc
    )
    response = ChatGPT_API(model=model, prompt=prompt)
    json_content = extract_json(response)
    return json_content["completed"]


def extract_toc_content(content, model=None):
    prompt = f"""
    Your job is to extract the full table of contents from the given text, replace ... with :

    Given text: {content}

    Directly return the full table of contents content. Do not output anything else."""

    response, finish_reason = ChatGPT_API_with_finish_reason(model=model, prompt=prompt)

    if_complete = check_if_toc_transformation_is_complete(content, response, model)
    if if_complete == "yes" and finish_reason == "finished":
        return response

    chat_history = [
        {"role": "user", "content": prompt},
        {"role": "assistant", "content": response},
    ]
    prompt = """please continue the generation of table of contents , directly output the remaining part of the structure"""
    new_response, finish_reason = ChatGPT_API_with_finish_reason(
        model=model, prompt=prompt, chat_history=chat_history
    )
    response = response + new_response
    if_complete = check_if_toc_transformation_is_complete(content, response, model)

    while not (if_complete == "yes" and finish_reason == "finished"):
        chat_history = [
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": response},
        ]
        prompt = """please continue the generation of table of contents , directly output the remaining part of the structure"""
        new_response, finish_reason = ChatGPT_API_with_finish_reason(
            model=model, prompt=prompt, chat_history=chat_history
        )
        response = response + new_response
        if_complete = check_if_toc_transformation_is_complete(content, response, model)

        # 可选：添加最大重试限制以避免无限循环
        if len(chat_history) > 5:  # 任意设置的 10 次尝试上限
            raise Exception(
                "Failed to complete table of contents after maximum retries"
            )

    return response


def detect_page_index(toc_content, model=None):
    print("开始检测目录页码是否存在")
    prompt = f"""
    You will be given a table of contents.

    Your job is to detect if there are page numbers/indices given within the table of contents.

    Given text: {toc_content}

    Reply format:
    {{
        "thinking": <why do you think there are page numbers/indices given within the table of contents>
        "page_index_given_in_toc": "<yes or no>"
    }}
    Directly return the final JSON structure. Do not output anything else."""

    response = ChatGPT_API(model=model, prompt=prompt)
    json_content = extract_json(response)
    return json_content["page_index_given_in_toc"]


def toc_extractor(page_list, toc_page_list, model):
    def transform_dots_to_colon(text):
        text = re.sub(r"\.{5,}", ": ", text)
        # 处理被空格分隔的点线
        text = re.sub(r"(?:\. ){5,}\.?", ": ", text)
        return text

    toc_content = ""
    for page_index in toc_page_list:
        toc_content += page_list[page_index][0]
    toc_content = transform_dots_to_colon(toc_content)
    has_page_index = detect_page_index(toc_content, model=model)

    return {"toc_content": toc_content, "page_index_given_in_toc": has_page_index}


def toc_index_extractor(toc, content, model=None):
    print("开始提取目录物理页码")
    tob_extractor_prompt = """
    You are given a table of contents in a json format and several pages of a document, your job is to add the physical_index to the table of contents in the json format.

    The provided pages contains tags like <physical_index_X> and <physical_index_X> to indicate the physical location of the page X.

    The structure variable is the numeric system which represents the index of the hierarchy section in the table of contents. For example, the first section has structure index 1, the first subsection has structure index 1.1, the second subsection has structure index 1.2, etc.

    The response should be in the following JSON format: 
    [
        {
            "structure": <structure index, "x.x.x" or None> (string),
            "title": <title of the section>,
            "physical_index": "<physical_index_X>" (keep the format)
        },
        ...
    ]

    Only add the physical_index to the sections that are in the provided pages.
    If the section is not in the provided pages, do not add the physical_index to it.
    Directly return the final JSON structure. Do not output anything else."""

    prompt = (
        tob_extractor_prompt
        + "\nTable of contents:\n"
        + str(toc)
        + "\nDocument pages:\n"
        + content
    )
    response = ChatGPT_API(model=model, prompt=prompt)
    json_content = extract_json(response)
    return json_content


def toc_transformer(toc_content, model=None):
    print("开始将目录解析为结构化格式")
    init_prompt = """
    You are given a table of contents, You job is to transform the whole table of content into a JSON format included table_of_contents.

    structure is the numeric system which represents the index of the hierarchy section in the table of contents. For example, the first section has structure index 1, the first subsection has structure index 1.1, the second subsection has structure index 1.2, etc.

    The response should be in the following JSON format: 
    {
    table_of_contents: [
        {
            "structure": <structure index, "x.x.x" or None> (string),
            "title": <title of the section>,
            "page": <page number or None>,
        },
        ...
        ],
    }
    You should transform the full table of contents in one go.
    Directly return the final JSON structure, do not output anything else. """

    prompt = init_prompt + "\n Given table of contents\n:" + toc_content
    last_complete, finish_reason = ChatGPT_API_with_finish_reason(
        model=model, prompt=prompt
    )
    if_complete = check_if_toc_transformation_is_complete(
        toc_content, last_complete, model
    )
    if if_complete == "yes" and finish_reason == "finished":
        last_complete = extract_json(last_complete)
        cleaned_response = convert_page_to_int(last_complete["table_of_contents"])
        return cleaned_response

    last_complete = get_json_content(last_complete)
    while not (if_complete == "yes" and finish_reason == "finished"):
        position = last_complete.rfind("}")
        if position != -1:
            last_complete = last_complete[: position + 2]
        prompt = f"""
        Your task is to continue the table of contents json structure, directly output the remaining part of the json structure.
        The response should be in the following JSON format: 

        The raw table of contents json structure is:
        {toc_content}

        The incomplete transformed table of contents json structure is:
        {last_complete}

        Please continue the json structure, directly output the remaining part of the json structure."""

        new_complete, finish_reason = ChatGPT_API_with_finish_reason(
            model=model, prompt=prompt
        )

        if new_complete.startswith("```json"):
            new_complete = get_json_content(new_complete)
            last_complete = last_complete + new_complete

        if_complete = check_if_toc_transformation_is_complete(
            toc_content, last_complete, model
        )

    last_complete = json.loads(last_complete)

    cleaned_response = convert_page_to_int(last_complete["table_of_contents"])
    return cleaned_response


def find_toc_pages(
    start_page_index,
    page_list,
    opt,
    logger=None,
    max_scan_pages=None,
    max_gap_pages=2,
    allow_multi_segment=True,
):
    """
    扫描目录页，支持：
    - 最多扫描 max_scan_pages（默认 opt.toc_check_page_num）；
    - 目录页之间允许最多 max_gap_pages 的空档（前言/插图造成的间隔）；
    - 可继续向后发现第二段目录（allow_multi_segment）。
    返回的页码索引为 0-based，供后续拼装 <physical_index_{page+1}>。
    """
    print("开始扫描目录页")

    if max_scan_pages is None or max_scan_pages <= 0:
        max_scan_pages = opt.toc_check_page_num
    max_scan_pages = min(max_scan_pages, len(page_list) - start_page_index)

    toc_page_list = []
    consecutive_gap = 0
    have_hit = False

    for offset in range(max_scan_pages):
        i = start_page_index + offset
        detected_result = toc_detector_single_page(page_list[i][0], model=opt.model)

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
                        # 允许继续向后寻找下一段目录，重置状态但保留已命中的页列表
                        have_hit = False
                        consecutive_gap = 0
                        if logger:
                            logger.info("目录段落结束，继续向后尝试发现新段", last_page=i - 1)
                    else:
                        if logger:
                            logger.info("目录页序列结束", last_page=i - 1)
                        break
            else:
                # 尚未命中目录，继续扫描直到达到上限
                if offset + 1 >= max_scan_pages:
                    break

    if not toc_page_list and logger:
        logger.info("未检测到目录页")
    elif logger:
        logger.info("目录页扫描完成", toc_pages=toc_page_list)

    return toc_page_list


def remove_page_number(data):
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
    pairs = []
    for phy_item in toc_physical_index:
        for page_item in toc_page:
            if phy_item.get("title") == page_item.get("title"):
                physical_index = phy_item.get("physical_index")
                if (
                    physical_index is not None
                    and int(physical_index) >= start_page_index
                ):
                    pairs.append(
                        {
                            "title": phy_item.get("title"),
                            "page": page_item.get("page"),
                            "physical_index": physical_index,
                        }
                    )
    return pairs


def calculate_page_offset(pairs):
    differences = []
    for pair in pairs:
        try:
            physical_index = pair["physical_index"]
            page_number = pair["page"]
            difference = physical_index - page_number
            differences.append(difference)
        except (KeyError, TypeError):
            continue

    if not differences:
        return None

    difference_counts = {}
    for diff in differences:
        difference_counts[diff] = difference_counts.get(diff, 0) + 1

    most_common = max(difference_counts.items(), key=lambda x: x[1])[0]

    return most_common


def add_page_offset_to_toc_json(data, offset):
    for i in range(len(data)):
        if data[i].get("page") is not None and isinstance(data[i]["page"], int):
            data[i]["physical_index"] = data[i]["page"] + offset
            del data[i]["page"]

    return data


def page_list_to_group_text(
    page_contents, token_lengths, max_tokens=20000, overlap_page=1
):
    num_tokens = sum(token_lengths)

    if num_tokens <= max_tokens:
        # 若总 token 数量低于阈值则合并为单段文本
        page_text = "".join(page_contents)
        return [page_text]

    subsets = []
    current_subset = []
    current_token_count = 0

    expected_parts_num = math.ceil(num_tokens / max_tokens)
    average_tokens_per_part = math.ceil(
        ((num_tokens / expected_parts_num) + max_tokens) / 2
    )

    for i, (page_content, page_tokens) in enumerate(zip(page_contents, token_lengths)):
        if current_token_count + page_tokens > average_tokens_per_part:
            subsets.append("".join(current_subset))
            # 按配置将上一段末尾的页面用于重叠衔接
            overlap_start = max(i - overlap_page, 0)
            current_subset = page_contents[overlap_start:i]
            current_token_count = sum(token_lengths[overlap_start:i])

        # 将当前页加入当前分片
        current_subset.append(page_content)
        current_token_count += page_tokens

    # 若还有剩余页面则追加为最后一个分片
    if current_subset:
        subsets.append("".join(current_subset))

    print("按分片划分页列表", len(subsets))
    return subsets


def add_page_number_to_toc(part, structure, model=None):
    fill_prompt_seq = """
    You are given an JSON structure of a document and a partial part of the document. Your task is to check if the title that is described in the structure is started in the partial given document.

    The provided text contains tags like <physical_index_X> and <physical_index_X> to indicate the physical location of the page X. 

    If the full target section starts in the partial given document, insert the given JSON structure with the "start": "yes", and "start_index": "<physical_index_X>".

    If the full target section does not start in the partial given document, insert "start": "no",  "start_index": None.

    The response should be in the following format. 
        [
            {
                "structure": <structure index, "x.x.x" or None> (string),
                "title": <title of the section>,
                "start": "<yes or no>",
                "physical_index": "<physical_index_X> (keep the format)" or None
            },
            ...
        ]    
    The given structure contains the result of the previous part, you need to fill the result of the current part, do not change the previous result.
    Directly return the final JSON structure. Do not output anything else."""

    prompt = (
        fill_prompt_seq
        + f"\n\nCurrent Partial Document:\n{part}\n\nGiven Structure\n{json.dumps(structure, indent=2)}\n"
    )
    current_json_raw = ChatGPT_API(model=model, prompt=prompt)
    json_result = extract_json(current_json_raw)

    for item in json_result:
        if "start" in item:
            del item["start"]
    return json_result


def remove_first_physical_index_section(text):
    """
    移除首个位于 <physical_index_X> 与 <physical_index_X> 标签之间的片段，并返回剩余文本。
    """
    pattern = r"<physical_index_\d+>.*?<physical_index_\d+>"
    match = re.search(pattern, text, re.DOTALL)
    if match:
        # 删除首个匹配片段
        return text.replace(match.group(0), "", 1)
    return text


### 增加完整性校验
def generate_toc_continue(toc_content, part, model="gpt-4o-2024-11-20"):
    print("开始续写目录结构")
    prompt = """
    You are an expert in extracting hierarchical tree structure.
    You are given a tree structure of the previous part and the text of the current part.
    Your task is to continue the tree structure from the previous part to include the current part.

    The structure variable is the numeric system which represents the index of the hierarchy section in the table of contents. For example, the first section has structure index 1, the first subsection has structure index 1.1, the second subsection has structure index 1.2, etc.

    For the title, you need to extract the original title from the text, only fix the space inconsistency.

    The provided text contains tags like <physical_index_X> and <physical_index_X> to indicate the start and end of page X. \
    
    For the physical_index, you need to extract the physical index of the start of the section from the text. Keep the <physical_index_X> format.

    The response should be in the following format. 
        [
            {
                "structure": <structure index, "x.x.x"> (string),
                "title": <title of the section, keep the original title>,
                "physical_index": "<physical_index_X> (keep the format)"
            },
            ...
        ]    

    Directly return the additional part of the final JSON structure. Do not output anything else."""

    prompt = (
        prompt
        + "\nGiven text\n:"
        + part
        + "\nPrevious tree structure\n:"
        + json.dumps(toc_content, indent=2)
    )
    response, finish_reason = ChatGPT_API_with_finish_reason(model=model, prompt=prompt)
    if finish_reason == "finished":
        return extract_json(response)
    else:
        raise Exception(f"finish reason: {finish_reason}")


### 增加完整性校验
def generate_toc_init(part, model=None):
    print("开始生成初始目录结构")
    prompt = """
    You are an expert in extracting hierarchical tree structure, your task is to generate the tree structure of the document.

    The structure variable is the numeric system which represents the index of the hierarchy section in the table of contents. For example, the first section has structure index 1, the first subsection has structure index 1.1, the second subsection has structure index 1.2, etc.

    For the title, you need to extract the original title from the text, only fix the space inconsistency.

    The provided text contains tags like <physical_index_X> and <physical_index_X> to indicate the start and end of page X. 

    For the physical_index, you need to extract the physical index of the start of the section from the text. Keep the <physical_index_X> format.

    The response should be in the following format. 
        [
            {{
                "structure": <structure index, "x.x.x"> (string),
                "title": <title of the section, keep the original title>,
                "physical_index": "<physical_index_X> (keep the format)"
            }},
            
        ],


    Directly return the final JSON structure. Do not output anything else."""

    prompt = prompt + "\nGiven text\n:" + part
    response, finish_reason = ChatGPT_API_with_finish_reason(model=model, prompt=prompt)

    if finish_reason == "finished":
        return extract_json(response)
    else:
        raise Exception(f"finish reason: {finish_reason}")


def process_no_toc(page_list, start_index=1, model=None, logger=None):
    page_contents = []
    token_lengths = []
    for page_index in range(start_index, start_index + len(page_list)):
        page_text = f"<physical_index_{page_index}>\n{page_list[page_index - start_index][0]}\n<physical_index_{page_index}>\n\n"
        page_contents.append(page_text)
        token_lengths.append(count_tokens(page_text, model))
    group_texts = page_list_to_group_text(page_contents, token_lengths)
    logger.info("文本分组完成", group_count=len(group_texts))

    toc_with_page_number = generate_toc_init(group_texts[0], model)
    for group_text in group_texts[1:]:
        toc_with_page_number_additional = generate_toc_continue(
            toc_with_page_number, group_text, model
        )
        toc_with_page_number.extend(toc_with_page_number_additional)
    logger.info("初始目录生成完成", toc_items=toc_with_page_number)

    toc_with_page_number = convert_physical_index_to_int(toc_with_page_number)
    logger.info("页码字段转换完成", toc_items=toc_with_page_number)

    return toc_with_page_number


def process_toc_no_page_numbers(
    toc_content, toc_page_list, page_list, start_index=1, model=None, logger=None
):
    page_contents = []
    token_lengths = []
    toc_content = toc_transformer(toc_content, model)
    logger.info("目录文本标准化完成", toc_content=toc_content)
    for page_index in range(start_index, start_index + len(page_list)):
        page_text = f"<physical_index_{page_index}>\n{page_list[page_index - start_index][0]}\n<physical_index_{page_index}>\n\n"
        page_contents.append(page_text)
        token_lengths.append(count_tokens(page_text, model))

    group_texts = page_list_to_group_text(page_contents, token_lengths)
    logger.info("文本分组完成", group_count=len(group_texts))

    toc_with_page_number = copy.deepcopy(toc_content)
    for group_text in group_texts:
        toc_with_page_number = add_page_number_to_toc(
            group_text, toc_with_page_number, model
        )
    logger.info("补全页码后的目录", toc_items=toc_with_page_number)

    toc_with_page_number = convert_physical_index_to_int(toc_with_page_number)
    logger.info("页码字段转换完成", toc_items=toc_with_page_number)

    return toc_with_page_number


def process_toc_with_page_numbers(
    toc_content,
    toc_page_list,
    page_list,
    toc_check_page_num=None,
    model=None,
    logger=None,
):
    toc_with_page_number = toc_transformer(toc_content, model)
    logger.info("目录文本解析完成", toc_items=toc_with_page_number)

    toc_no_page_number = remove_page_number(copy.deepcopy(toc_with_page_number))

    start_page_index = toc_page_list[-1] + 1
    main_content = ""
    for page_index in range(
        start_page_index, min(start_page_index + toc_check_page_num, len(page_list))
    ):
        main_content += f"<physical_index_{page_index + 1}>\n{page_list[page_index][0]}\n<physical_index_{page_index + 1}>\n\n"

    toc_with_physical_index = toc_index_extractor(
        toc_no_page_number, main_content, model
    )
    logger.info("提取物理页码后的目录", toc_with_physical_index=toc_with_physical_index)

    toc_with_physical_index = convert_physical_index_to_int(toc_with_physical_index)
    logger.info("转换物理页码为整数", toc_with_physical_index=toc_with_physical_index)

    matching_pairs = extract_matching_page_pairs(
        toc_with_page_number, toc_with_physical_index, start_page_index
    )
    logger.info("目录页与正文标题匹配对", matching_pairs=matching_pairs)

    offset = calculate_page_offset(matching_pairs)
    logger.info("计算页码偏移", offset=offset)

    toc_with_page_number = add_page_offset_to_toc_json(toc_with_page_number, offset)
    logger.info("补齐偏移后的目录", toc_items=toc_with_page_number)

    toc_with_page_number = process_none_page_numbers(
        toc_with_page_number, page_list, model=model
    )
    logger.info("补全缺失页码后的目录", toc_items=toc_with_page_number)

    return toc_with_page_number


##check if needed to process none page numbers
def process_none_page_numbers(toc_items, page_list, start_index=1, model=None):
    for i, item in enumerate(toc_items):
        if "physical_index" not in item:
            # logger.info(f"修复条目: {item}")
            # 查找前一个已知 physical_index
            prev_physical_index = 0  # 若不存在前项则设为默认值
            for j in range(i - 1, -1, -1):
                if toc_items[j].get("physical_index") is not None:
                    prev_physical_index = toc_items[j]["physical_index"]
                    break

            # 查找后一个已知 physical_index
            next_physical_index = -1  # 若不存在后项则设为默认值
            for j in range(i + 1, len(toc_items)):
                if toc_items[j].get("physical_index") is not None:
                    next_physical_index = toc_items[j]["physical_index"]
                    break

            page_contents = []
            for page_index in range(prev_physical_index, next_physical_index + 1):
                # 边界保护，避免越界 IndexError
                list_index = page_index - start_index
                if list_index >= 0 and list_index < len(page_list):
                    page_text = f"<physical_index_{page_index}>\n{page_list[list_index][0]}\n<physical_index_{page_index}>\n\n"
                    page_contents.append(page_text)
                else:
                    continue

            item_copy = copy.deepcopy(item)
            del item_copy["page"]
            result = add_page_number_to_toc(page_contents, item_copy, model)
            if isinstance(result[0]["physical_index"], str) and result[0][
                "physical_index"
            ].startswith("<physical_index"):
                item["physical_index"] = int(
                    result[0]["physical_index"].split("_")[-1].rstrip(">").strip()
                )
                del item["page"]

    return toc_items


def check_toc(page_list, opt=None):
    toc_page_list = find_toc_pages(start_page_index=0, page_list=page_list, opt=opt)

    # 兜底：若初次未命中目录页，放宽扫描窗口再试一次
    if len(toc_page_list) == 0:
        extended_limit = min(
            len(page_list),
            max(getattr(opt, "toc_check_page_num", 20) * 2, 30),
        )
        toc_page_list = find_toc_pages(
            start_page_index=0,
            page_list=page_list,
            opt=opt,
            max_scan_pages=extended_limit,
            allow_multi_segment=True,
        )

    if len(toc_page_list) == 0:
        print("未找到目录")
        return {
            "toc_content": None,
            "toc_page_list": [],
            "page_index_given_in_toc": "no",
        }
    else:
        print("检测到目录")
        toc_json = toc_extractor(page_list, toc_page_list, opt.model)

        if toc_json["page_index_given_in_toc"] == "yes":
            print("检测到页码")
            return {
                "toc_content": toc_json["toc_content"],
                "toc_page_list": toc_page_list,
                "page_index_given_in_toc": "yes",
            }
        else:
            current_start_index = toc_page_list[-1] + 1

            while (
                toc_json["page_index_given_in_toc"] == "no"
                and current_start_index < len(page_list)
                and current_start_index < opt.toc_check_page_num
            ):
                additional_toc_pages = find_toc_pages(
                    start_page_index=current_start_index, page_list=page_list, opt=opt
                )

                if len(additional_toc_pages) == 0:
                    break

                additional_toc_json = toc_extractor(
                    page_list, additional_toc_pages, opt.model
                )
                if additional_toc_json["page_index_given_in_toc"] == "yes":
                    print("检测到页码")
                    return {
                        "toc_content": additional_toc_json["toc_content"],
                        "toc_page_list": additional_toc_pages,
                        "page_index_given_in_toc": "yes",
                    }

                else:
                    current_start_index = additional_toc_pages[-1] + 1
            print("未检测到页码")
            return {
                "toc_content": toc_json["toc_content"],
                "toc_page_list": toc_page_list,
                "page_index_given_in_toc": "no",
            }


################### 修复错误目录 #########################################################
def single_toc_item_index_fixer(section_title, content, model="gpt-4o-2024-11-20"):
    tob_extractor_prompt = """
    You are given a section title and several pages of a document, your job is to find the physical index of the start page of the section in the partial document.

    The provided pages contains tags like <physical_index_X> and <physical_index_X> to indicate the physical location of the page X.

    Reply in a JSON format:
    {
        "thinking": <explain which page, started and closed by <physical_index_X>, contains the start of this section>,
        "physical_index": "<physical_index_X>" (keep the format)
    }
    Directly return the final JSON structure. Do not output anything else."""

    prompt = (
        tob_extractor_prompt
        + "\nSection Title:\n"
        + str(section_title)
        + "\nDocument pages:\n"
        + content
    )
    response = ChatGPT_API(model=model, prompt=prompt)
    json_content = extract_json(response)
    return convert_physical_index_to_int(json_content["physical_index"])


async def fix_incorrect_toc(
    toc_with_page_number,
    page_list,
    incorrect_results,
    start_index=1,
    model=None,
    logger=None,
):
    print(f"开始修复目录，待修复条目数 {len(incorrect_results)}")
    incorrect_indices = {result["list_index"] for result in incorrect_results}

    end_index = len(page_list) + start_index - 1

    incorrect_results_and_range_logs = []

    # 处理并校验单个错误条目的辅助函数
    async def process_and_check_item(incorrect_item):
        list_index = incorrect_item["list_index"]

        # 校验 list_index 是否有效
        if list_index < 0 or list_index >= len(toc_with_page_number):
            # 越界则直接返回无效结果
            return {
                "list_index": list_index,
                "title": incorrect_item["title"],
                "physical_index": incorrect_item.get("physical_index"),
                "is_valid": False,
            }

        # 寻找前一个已验证的条目
        prev_correct = None
        for i in range(list_index - 1, -1, -1):
            if i not in incorrect_indices and i >= 0 and i < len(toc_with_page_number):
                physical_index = toc_with_page_number[i].get("physical_index")
                if physical_index is not None:
                    prev_correct = physical_index
                    break
        # 若未找到前置正确值，则使用 start_index 之前的占位
        if prev_correct is None:
            prev_correct = start_index - 1

        # 寻找后一个已验证的条目
        next_correct = None
        for i in range(list_index + 1, len(toc_with_page_number)):
            if i not in incorrect_indices and i >= 0 and i < len(toc_with_page_number):
                physical_index = toc_with_page_number[i].get("physical_index")
                if physical_index is not None:
                    next_correct = physical_index
                    break
        # 若未找到后续正确值，则使用尾部索引占位
        if next_correct is None:
            next_correct = end_index

        incorrect_results_and_range_logs.append(
            {
                "list_index": list_index,
                "title": incorrect_item["title"],
                "prev_correct": prev_correct,
                "next_correct": next_correct,
            }
        )

        page_contents = []
        for page_index in range(prev_correct, next_correct + 1):
            # 边界保护，避免越界 IndexError
            list_index = page_index - start_index
            if list_index >= 0 and list_index < len(page_list):
                page_text = f"<physical_index_{page_index}>\n{page_list[list_index][0]}\n<physical_index_{page_index}>\n\n"
                page_contents.append(page_text)
            else:
                continue
        content_range = "".join(page_contents)

        physical_index_int = single_toc_item_index_fixer(
            incorrect_item["title"], content_range, model
        )

        # 校验模型推断的 physical_index 是否正确
        check_item = incorrect_item.copy()
        check_item["physical_index"] = physical_index_int
        check_result = await check_title_appearance(
            check_item, page_list, start_index, model
        )

        return {
            "list_index": list_index,
            "title": incorrect_item["title"],
            "physical_index": physical_index_int,
            "is_valid": check_result["answer"] == "yes",
        }

    # 并发处理所有错误条目
    tasks = [process_and_check_item(item) for item in incorrect_results]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    for item, result in zip(incorrect_results, results):
        if isinstance(result, Exception):
            print(f"处理条目 {item} 时出现异常: {result}")
            continue
    results = [result for result in results if not isinstance(result, Exception)]

    # 将修正结果写回 toc_with_page_number，并收集无效条目
    invalid_results = []
    for result in results:
        if result["is_valid"]:
            # 边界保护，避免越界 IndexError
            list_idx = result["list_index"]
            if 0 <= list_idx < len(toc_with_page_number):
                toc_with_page_number[list_idx]["physical_index"] = result[
                    "physical_index"
                ]
            else:
                # 索引越界则视为无效结果
                invalid_results.append(
                    {
                        "list_index": result["list_index"],
                        "title": result["title"],
                        "physical_index": result["physical_index"],
                    }
                )
        else:
            invalid_results.append(
                {
                    "list_index": result["list_index"],
                    "title": result["title"],
                    "physical_index": result["physical_index"],
                }
            )

    logger.info("需要修正的条目及范围日志", items=incorrect_results_and_range_logs)
    logger.info("无效修正结果", items=invalid_results)

    return toc_with_page_number, invalid_results


async def fix_incorrect_toc_with_retries(
    toc_with_page_number,
    page_list,
    incorrect_results,
    start_index=1,
    max_attempts=3,
    model=None,
    logger=None,
):
    print("开始执行目录修复")
    fix_attempt = 0
    current_toc = toc_with_page_number
    current_incorrect = incorrect_results

    while current_incorrect:
        print(f"正在修复 {len(current_incorrect)} 个错误条目")

        current_toc, current_incorrect = await fix_incorrect_toc(
            current_toc, page_list, current_incorrect, start_index, model, logger
        )

        fix_attempt += 1
        if fix_attempt >= max_attempts:
            logger.info("达到最大修复尝试次数")
            break

    return current_toc, current_incorrect


################### 目录校验 #########################################################
async def verify_toc(page_list, list_result, start_index=1, N=None, model=None):
    print("开始校验目录")
    # 找到最后一个非空的 physical_index
    last_physical_index = None
    for item in reversed(list_result):
        if item.get("physical_index") is not None:
            last_physical_index = item["physical_index"]
            break

    # 若不存在有效索引则提前返回
    if last_physical_index is None or last_physical_index < len(page_list) / 2:
        return 0, []

    # 决定抽检或全量校验
    if N is None:
        print("校验全部条目")
        sample_indices = range(0, len(list_result))
    else:
        N = min(N, len(list_result))
        print(f"抽检 {N} 条目")
        sample_indices = random.sample(range(0, len(list_result)), N)

    # 预先记录原始下标，方便回写
    indexed_sample_list = []
    for idx in sample_indices:
        item = list_result[idx]
        # 跳过 physical_index 为空的条目（validate_and_truncate_physical_indices 已剔除）
        if item.get("physical_index") is not None:
            item_with_index = item.copy()
            item_with_index["list_index"] = idx  # 保留原始位置
            indexed_sample_list.append(item_with_index)

    # 并发校验标题是否出现在对应页
    tasks = [
        check_title_appearance(item, page_list, start_index, model)
        for item in indexed_sample_list
    ]
    results = await asyncio.gather(*tasks)

    # 统计校验结果
    correct_count = 0
    incorrect_results = []
    for result in results:
        if result["answer"] == "yes":
            correct_count += 1
        else:
            incorrect_results.append(result)

    # 计算准确率
    checked_count = len(results)
    accuracy = correct_count / checked_count if checked_count > 0 else 0
    print(f"目录校验准确率: {accuracy * 100:.2f}%")
    return accuracy, incorrect_results


################### 主流程 #########################################################
async def meta_processor(
    page_list,
    mode=None,
    toc_content=None,
    toc_page_list=None,
    start_index=1,
    opt=None,
    logger=None,
):
    print(f"当前处理模式: {mode}")
    print(f"起始页码: {start_index}")

    if mode == "process_toc_with_page_numbers":
        toc_with_page_number = process_toc_with_page_numbers(
            toc_content,
            toc_page_list,
            page_list,
            toc_check_page_num=opt.toc_check_page_num,
            model=opt.model,
            logger=logger,
        )
    elif mode == "process_toc_no_page_numbers":
        toc_with_page_number = process_toc_no_page_numbers(
            toc_content, toc_page_list, page_list, model=opt.model, logger=logger
        )
    else:
        toc_with_page_number = process_no_toc(
            page_list, start_index=start_index, model=opt.model, logger=logger
        )

    toc_with_page_number = [
        item for item in toc_with_page_number if item.get("physical_index") is not None
    ]

    toc_with_page_number = validate_and_truncate_physical_indices(
        toc_with_page_number, len(page_list), start_index=start_index, logger=logger
    )

    accuracy, incorrect_results = await verify_toc(
        page_list, toc_with_page_number, start_index=start_index, model=opt.model
    )

    logger.info(
        "目录校验结果",
        mode="process_toc_with_page_numbers",
        accuracy=accuracy,
        incorrect_results=incorrect_results,
    )
    # 准确率不足时按策略重试或降级到更宽松的处理模式
    if accuracy == 1.0 and len(incorrect_results) == 0:
        return toc_with_page_number
    if accuracy > 0.6 and len(incorrect_results) > 0:
        toc_with_page_number, incorrect_results = await fix_incorrect_toc_with_retries(
            toc_with_page_number,
            page_list,
            incorrect_results,
            start_index=start_index,
            max_attempts=3,
            model=opt.model,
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
                logger=logger,
            )
        elif mode == "process_toc_no_page_numbers":
            return await meta_processor(
                page_list,
                mode="process_no_toc",
                start_index=start_index,
                opt=opt,
                logger=logger,
            )
        else:
            raise Exception("Processing failed")


async def process_large_node_recursively(node, page_list, opt=None, logger=None):
    node_page_list = page_list[node["start_index"] - 1 : node["end_index"]]
    token_num = sum([page[1] for page in node_page_list])

    if (
        node["end_index"] - node["start_index"] > opt.max_page_num_each_node
        and token_num >= opt.max_token_num_each_node
    ):
        print(
            "大节点:",
            node["title"],
            "起始页码:",
            node["start_index"],
            "结束页码:",
            node["end_index"],
            "token 数:",
            token_num,
        )

        node_toc_tree = await meta_processor(
            node_page_list,
            mode="process_no_toc",
            start_index=node["start_index"],
            opt=opt,
            logger=logger,
        )
        node_toc_tree = await check_title_appearance_in_start_concurrent(
            node_toc_tree, page_list, model=opt.model, logger=logger
        )

        # 过滤掉 physical_index 为空的条目后再进行层级构建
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
        tasks = [
            process_large_node_recursively(child_node, page_list, opt, logger=logger)
            for child_node in node["nodes"]
        ]
        await asyncio.gather(*tasks)

    return node


async def tree_parser(page_list, opt, doc=None, logger=None):
    check_toc_result = check_toc(page_list, opt)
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
            logger=logger,
        )
    else:
        toc_with_page_number = await meta_processor(
            page_list, mode="process_no_toc", start_index=1, opt=opt, logger=logger
        )

    toc_with_page_number = add_preface_if_needed(toc_with_page_number)
    toc_with_page_number = await check_title_appearance_in_start_concurrent(
        toc_with_page_number, page_list, model=opt.model, logger=logger
    )

    # 过滤掉 physical_index 为空的条目后再进行后处理
    valid_toc_items = [
        item for item in toc_with_page_number if item.get("physical_index") is not None
    ]

    toc_tree = post_processing(valid_toc_items, len(page_list))
    tasks = [
        process_large_node_recursively(node, page_list, opt, logger=logger)
        for node in toc_tree
    ]
    await asyncio.gather(*tasks)

    return toc_tree


def page_index_main(doc, opt=None):
    logger = JsonLogger(doc)

    is_valid_pdf = (
        isinstance(doc, str) and os.path.isfile(doc) and doc.lower().endswith(".pdf")
    ) or isinstance(doc, BytesIO)
    if not is_valid_pdf:
        raise ValueError(
            "Unsupported input type. Expected a PDF file path or BytesIO object."
        )

    print("开始解析 PDF")
    page_list = get_page_tokens(doc)

    logger.info("总页数统计", total_page_number=len(page_list))
    logger.info("总 token 数统计", total_token=sum([page[1] for page in page_list]))

    async def page_index_builder():
        structure = await tree_parser(page_list, opt, doc=doc, logger=logger)
        if opt.if_add_node_id == "yes":
            write_node_id(structure)
        if opt.if_add_node_text == "yes":
            add_node_text(structure, page_list)
        if opt.if_add_node_summary == "yes":
            if opt.if_add_node_text == "no":
                add_node_text(structure, page_list)
            await generate_summaries_for_structure(structure, model=opt.model)
            if opt.if_add_node_text == "no":
                remove_structure_text(structure)
            if opt.if_add_doc_description == "yes":
                # 生成描述前先剔除无关字段，保留干净的结构
                clean_structure = create_clean_structure_for_description(structure)
                doc_description = generate_doc_description(
                    clean_structure, model=opt.model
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

    return asyncio.run(page_index_builder())


def page_index(
    doc,
    model=None,
    toc_check_page_num=None,
    max_page_num_each_node=None,
    max_token_num_each_node=None,
    if_add_node_id=None,
    if_add_node_summary=None,
    if_add_doc_description=None,
    if_add_node_text=None,
):
    user_opt = {
        arg: value
        for arg, value in locals().items()
        if arg != "doc" and value is not None
    }
    opt = ConfigLoader().load(user_opt)
    return page_index_main(doc, opt)


def validate_and_truncate_physical_indices(
    toc_with_page_number, page_list_length, start_index=1, logger=None
):
    """
    校验并截断超出文档长度的 physical_index，避免目录引用不存在的页面（例如文件损坏或截断）。
    """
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

    print(
        f"文档校验：共 {page_list_length} 页，允许的最大页码索引为 {max_allowed_page}"
    )
    if truncated_items:
        print(
            f"已截断 {len(truncated_items)} 条超出文档长度的目录项"
        )

    return toc_with_page_number
