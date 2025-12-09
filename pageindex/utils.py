import tiktoken
from tiktoken import Encoding
from tiktoken.load import load_tiktoken_bpe
import openai
import logging
import os
from datetime import datetime
import time
import json
import PyPDF2
import copy
import asyncio
import pymupdf
from io import BytesIO
import yaml
from pathlib import Path
from types import SimpleNamespace as config
import re
from collections import deque
import threading


# 本地 o200k_base 编码缓存
_LOCAL_ENCODING_CACHE = {}

# 默认 OpenAI 兼容接口与频控配置
DEFAULT_API_KEY = "sk-7mExq5CueRNIlL9aHUCxhIhX5T5d57GnV20LCtnHrkbxq96d"
DEFAULT_BASE_URL = "https://runanytime.hxi.me/v1"
_RATE_LIMIT_WINDOW = 300  # 秒
_RATE_LIMIT_MAX_CALLS = 30
_request_timestamps = deque()
_rate_lock = threading.Lock()


def _get_local_o200k_encoding():
    """从本地文件加载 o200k_base 编码。"""
    if "o200k_base" in _LOCAL_ENCODING_CACHE:
        return _LOCAL_ENCODING_CACHE["o200k_base"]

    local_path = Path(__file__).parent / "o200k_base.tiktoken"
    mergeable_ranks = load_tiktoken_bpe(str(local_path))

    pat_str = "|".join([
        r"""[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]*[\p{Ll}\p{Lm}\p{Lo}\p{M}]+(?i:'s|'t|'re|'ve|'m|'ll|'d)?""",
        r"""[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]+[\p{Ll}\p{Lm}\p{Lo}\p{M}]*(?i:'s|'t|'re|'ve|'m|'ll|'d)?""",
        r"""\p{N}{1,3}""",
        r""" ?[^\s\p{L}\p{N}]+[\r\n/]*""",
        r"""\s*[\r\n]+""",
        r"""\s+(?!\S)""",
        r"""\s+""",
    ])

    enc = Encoding(
        name="o200k_base",
        pat_str=pat_str,
        mergeable_ranks=mergeable_ranks,
        special_tokens={"<|endoftext|>": 199999, "<|endofprompt|>": 200018},
    )
    _LOCAL_ENCODING_CACHE["o200k_base"] = enc
    return enc


DEFAULT_LLM_PROVIDER = "openai"
CHATGPT_API_KEY = DEFAULT_API_KEY
OPENAI_BASE_URL = DEFAULT_BASE_URL

_llm_settings = {
    "llm_provider": DEFAULT_LLM_PROVIDER,
    "openai_api_key": CHATGPT_API_KEY,
    "openai_base_url": OPENAI_BASE_URL,
}
_client_cache = {"sync": None, "async": None, "key": None}


def _check_rate_limit():
    """简单频控：5分钟内最多30次调用；超限时阻塞等待窗口释放，避免直接抛错导致上层任务失败。"""
    while True:
        now = time.time()
        with _rate_lock:
            while _request_timestamps and now - _request_timestamps[0] >= _RATE_LIMIT_WINDOW:
                _request_timestamps.popleft()
            if len(_request_timestamps) < _RATE_LIMIT_MAX_CALLS:
                _request_timestamps.append(now)
                return
            wait_time = max(0.01, _RATE_LIMIT_WINDOW - (now - _request_timestamps[0]))
        time.sleep(wait_time)


async def _check_rate_limit_async():
    """异步入口，共享同步频控逻辑，避免阻塞事件循环。"""
    while True:
        now = time.time()
        with _rate_lock:
            while _request_timestamps and now - _request_timestamps[0] >= _RATE_LIMIT_WINDOW:
                _request_timestamps.popleft()
            if len(_request_timestamps) < _RATE_LIMIT_MAX_CALLS:
                _request_timestamps.append(now)
                return
            wait_time = max(0.01, _RATE_LIMIT_WINDOW - (now - _request_timestamps[0]))
        await asyncio.sleep(wait_time)


def _normalize_base_url(base_url):
    """标准化 base_url，移除末尾斜杠。"""
    if not base_url:
        return None
    return base_url.rstrip("/")


def _merge_llm_settings(overrides=None):
    """合并用户配置与全局 LLM 配置。"""
    merged = {**_llm_settings}
    if overrides:
        for key in ("llm_provider", "openai_api_key", "openai_base_url"):
            value = overrides.get(key)
            if value not in (None, ""):
                merged[key] = value
    merged["llm_provider"] = (merged.get("llm_provider") or DEFAULT_LLM_PROVIDER).lower()
    merged["openai_base_url"] = _normalize_base_url(merged.get("openai_base_url"))
    return merged


def set_llm_settings(settings):
    """更新全局 LLM 配置，并清空客户端缓存。"""
    global _llm_settings, _client_cache
    _llm_settings = _merge_llm_settings(settings)
    _client_cache = {"sync": None, "async": None, "key": None}


def get_llm_settings():
    """获取当前全局 LLM 配置的副本。"""
    return dict(_llm_settings)


def get_openai_client(sync=True, settings=None):
    """获取 OpenAI 客户端实例，支持同步/异步模式，带缓存。"""
    resolved = _merge_llm_settings(settings)
    provider = resolved["llm_provider"]
    if provider != DEFAULT_LLM_PROVIDER:
        raise ValueError(f"暂不支持 LLM 供应商 {provider}，仅支持 OpenAI 兼容协议。")

    api_key = resolved.get("openai_api_key")
    if not api_key:
        raise ValueError(
            "OpenAI API Key 缺失，请设置环境变量 CHATGPT_API_KEY/OPENAI_API_KEY 或在配置中指定 openai_api_key。"
        )

    base_url = resolved.get("openai_base_url")
    cache_key = (provider, api_key, base_url)
    if _client_cache["key"] != cache_key:
        _client_cache["sync"] = openai.OpenAI(
            api_key=api_key, base_url=base_url, timeout=60
        )
        _client_cache["async"] = openai.AsyncOpenAI(
            api_key=api_key, base_url=base_url, timeout=60
        )
        _client_cache["key"] = cache_key
    return _client_cache["sync"] if sync else _client_cache["async"]


def _build_messages(prompt, chat_history=None):
    """构建 OpenAI API 消息列表。"""
    if chat_history:
        return [*chat_history, {"role": "user", "content": prompt}]
    return [{"role": "user", "content": prompt}]


def count_tokens(text, model=None):
    """计算文本的 token 数量。"""
    if not text:
        return 0
    try:
        enc = tiktoken.encoding_for_model(model)
    except KeyError:
        enc = _get_local_o200k_encoding()
    return len(enc.encode(text))


def ChatGPT_API_with_finish_reason(
    model, prompt, api_key=None, chat_history=None, llm_settings=None
):
    """调用 ChatGPT API 并返回完成原因（max_output_reached 或 finished）。"""
    max_retries = 10
    rate_checked = False
    resolved_settings = _merge_llm_settings(
        {**(llm_settings or {}), "openai_api_key": api_key}
    )
    client = get_openai_client(sync=True, settings=resolved_settings)
    for i in range(max_retries):
        try:
            messages = _build_messages(prompt, chat_history)
            if not rate_checked:
                _check_rate_limit()
                rate_checked = True
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0,
            )
            if response.choices[0].finish_reason == "length":
                return response.choices[0].message.content, "max_output_reached"
            else:
                return response.choices[0].message.content, "finished"

        except Exception as e:
            if isinstance(e, RuntimeError):
                raise
            print("************* 正在重试 *************")
            logging.error(f"调用 ChatGPT 接口失败: {e}")
            if i < max_retries - 1:
                time.sleep(1)  # 等待 1 秒后重试
            else:
                logging.error("达到最大重试次数，仍未获得完整响应")
                return "Error"


def ChatGPT_API(model, prompt, api_key=None, chat_history=None, llm_settings=None):
    """同步调用 ChatGPT API。"""
    max_retries = 10
    rate_checked = False
    resolved_settings = _merge_llm_settings(
        {**(llm_settings or {}), "openai_api_key": api_key}
    )
    client = get_openai_client(sync=True, settings=resolved_settings)
    for i in range(max_retries):
        try:
            messages = _build_messages(prompt, chat_history)
            if not rate_checked:
                _check_rate_limit()
                rate_checked = True
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0,
            )

            return response.choices[0].message.content
        except Exception as e:
            if isinstance(e, RuntimeError):
                raise
            print("************* 正在重试 *************")
            logging.error(f"调用 ChatGPT 接口失败: {e}")
            if i < max_retries - 1:
                time.sleep(1)  # 等待 1 秒后重试
            else:
                logging.error("达到最大重试次数，仍未获得完整响应")
                return "Error"


async def ChatGPT_API_async(model, prompt, api_key=None, llm_settings=None):
    """异步调用 ChatGPT API。"""
    max_retries = 10
    rate_checked = False
    resolved_settings = _merge_llm_settings(
        {**(llm_settings or {}), "openai_api_key": api_key}
    )
    client = get_openai_client(sync=False, settings=resolved_settings)
    messages = [{"role": "user", "content": prompt}]
    for i in range(max_retries):
        try:
            if not rate_checked:
                await _check_rate_limit_async()
                rate_checked = True
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0,
            )
            return response.choices[0].message.content
        except Exception as e:
            if isinstance(e, RuntimeError):
                raise
            print("************* 正在重试 *************")
            logging.error(f"调用 ChatGPT 接口失败: {e}")
            if i < max_retries - 1:
                await asyncio.sleep(1)  # Wait for 1s before retrying
            else:
                logging.error("达到最大重试次数，仍未获得完整响应")
                return "Error"


def get_json_content(response):
    """从响应中提取 JSON 代码块内容。"""
    start_idx = response.find("```json")
    if start_idx != -1:
        start_idx += 7
        response = response[start_idx:]

    end_idx = response.rfind("```")
    if end_idx != -1:
        response = response[:end_idx]

    json_content = response.strip()
    return json_content


def extract_json(content):
    """从文本中提取并解析 JSON，支持 markdown 代码块格式。"""
    try:
        # 尝试提取 ```json 和 ``` 之间的 JSON 内容
        start_idx = content.find("```json")
        if start_idx != -1:
            start_idx += 7  # 调整索引到分隔符之后
            end_idx = content.rfind("```")
            json_content = content[start_idx:end_idx].strip()
        else:
            # 无分隔符时，假设整个内容为 JSON
            json_content = content.strip()

        # 清理常见问题
        json_content = json_content.replace("None", "null")  # Python None → JSON null
        json_content = json_content.replace("\n", " ").replace("\r", " ")  # 移除换行
        json_content = " ".join(json_content.split())  # 标准化空白

        # 解析并返回 JSON 对象
        return json.loads(json_content)
    except json.JSONDecodeError as e:
        logging.error(f"JSON 提取失败: {e}")
        # 进一步清理后重试
        try:
            # 移除尾随逗号
            json_content = json_content.replace(",]", "]").replace(",}", "}")
            return json.loads(json_content)
        except json.JSONDecodeError:
            logging.error("清理后仍无法解析 JSON")
            return {}
    except Exception as e:
        logging.error(f"提取 JSON 时发生意外错误: {e}")
        return {}


def write_node_id(data, node_id=0):
    """递归为结构中的每个节点分配唯一 node_id。"""
    if isinstance(data, dict):
        data["node_id"] = str(node_id).zfill(4)
        node_id += 1
        for key in list(data.keys()):
            if "nodes" in key:
                node_id = write_node_id(data[key], node_id)
    elif isinstance(data, list):
        for index in range(len(data)):
            node_id = write_node_id(data[index], node_id)
    return node_id


def get_nodes(structure):
    """获取结构中所有节点（不含 nodes 子字段）。"""
    if isinstance(structure, dict):
        structure_node = copy.deepcopy(structure)
        structure_node.pop("nodes", None)
        nodes = [structure_node]
        for key in list(structure.keys()):
            if "nodes" in key:
                nodes.extend(get_nodes(structure[key]))
        return nodes
    elif isinstance(structure, list):
        nodes = []
        for item in structure:
            nodes.extend(get_nodes(item))
        return nodes


def structure_to_list(structure):
    """将树形结构展平为列表。"""
    if isinstance(structure, dict):
        nodes = []
        nodes.append(structure)
        if "nodes" in structure:
            nodes.extend(structure_to_list(structure["nodes"]))
        return nodes
    elif isinstance(structure, list):
        nodes = []
        for item in structure:
            nodes.extend(structure_to_list(item))
        return nodes


def get_leaf_nodes(structure):
    """获取结构中所有叶子节点。"""
    if isinstance(structure, dict):
        if not structure["nodes"]:
            structure_node = copy.deepcopy(structure)
            structure_node.pop("nodes", None)
            return [structure_node]
        else:
            leaf_nodes = []
            for key in list(structure.keys()):
                if "nodes" in key:
                    leaf_nodes.extend(get_leaf_nodes(structure[key]))
            return leaf_nodes
    elif isinstance(structure, list):
        leaf_nodes = []
        for item in structure:
            leaf_nodes.extend(get_leaf_nodes(item))
        return leaf_nodes


def is_leaf_node(data, node_id):
    """判断指定 node_id 的节点是否为叶子节点。"""
    def find_node(data, node_id):
        if isinstance(data, dict):
            if data.get("node_id") == node_id:
                return data
            for key in data.keys():
                if "nodes" in key:
                    result = find_node(data[key], node_id)
                    if result:
                        return result
        elif isinstance(data, list):
            for item in data:
                result = find_node(item, node_id)
                if result:
                    return result
        return None

    # Find the node with the given node_id
    node = find_node(data, node_id)

    # Check if the node is a leaf node
    if node and not node.get("nodes"):
        return True
    return False


def get_last_node(structure):
    """获取结构列表中的最后一个节点。"""
    return structure[-1]


def extract_text_from_pdf(pdf_path):
    """从 PDF 文件中提取全部文本。"""
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    text = ""
    for page_num in range(len(pdf_reader.pages)):
        page = pdf_reader.pages[page_num]
        text += page.extract_text()
    return text


def get_pdf_title(pdf_path):
    """获取 PDF 文件的标题元数据。"""
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    meta = pdf_reader.metadata
    title = meta.title if meta and meta.title else "Untitled"
    return title


def get_text_of_pages(pdf_path, start_page, end_page, tag=True):
    """获取指定页码范围的文本，可选添加页码标签。"""
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    text = ""
    for page_num in range(start_page - 1, end_page):
        page = pdf_reader.pages[page_num]
        page_text = page.extract_text()
        if tag:
            text += f"<start_index_{page_num + 1}>\n{page_text}\n<end_index_{page_num + 1}>\n"
        else:
            text += page_text
    return text


def get_first_start_page_from_text(text):
    """从文本中提取第一个页码标签的页码。"""
    start_page = -1
    start_page_match = re.search(r"<start_index_(\d+)>", text)
    if start_page_match:
        start_page = int(start_page_match.group(1))
    return start_page


def get_last_start_page_from_text(text):
    """从文本中提取最后一个页码标签的页码。"""
    start_page = -1
    start_page_matches = re.finditer(r"<start_index_(\d+)>", text)
    # 转换为列表并获取最后一个匹配
    matches_list = list(start_page_matches)
    if matches_list:
        start_page = int(matches_list[-1].group(1))
    return start_page


def sanitize_filename(filename, replacement="-"):
    """清理文件名中的非法字符。"""
    return filename.replace("/", replacement)


def get_pdf_name(pdf_path):
    """获取 PDF 文件名，支持文件路径和 BytesIO 对象。"""
    if isinstance(pdf_path, str):
        pdf_name = os.path.basename(pdf_path)
    elif isinstance(pdf_path, BytesIO):
        pdf_reader = PyPDF2.PdfReader(pdf_path)
        meta = pdf_reader.metadata
        pdf_name = meta.title if meta and meta.title else "Untitled"
        pdf_name = sanitize_filename(pdf_name)
    return pdf_name


class JsonLogger:
    """JSON 格式日志记录器。"""
    def __init__(self, file_path):
        pdf_name = get_pdf_name(file_path)

        current_time = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.filename = f"{pdf_name}_{current_time}.json"
        os.makedirs("./logs", exist_ok=True)
        # 初始化空列表存储日志消息
        self.log_data = []

    def log(self, level, message, **kwargs):
        entry = {
            "timestamp": datetime.now().isoformat(),
            "level": level,
        }
        if isinstance(message, dict):
            entry.update(message)
            entry.setdefault("message", message.get("message") if isinstance(message, dict) else None)
        else:
            entry["message"] = str(message)
        if kwargs:
            entry["extra"] = kwargs
        self.log_data.append(entry)
        # 写入日志文件
        with open(self._filepath(), "w", encoding="utf-8") as f:
            json.dump(self.log_data, f, ensure_ascii=False, indent=2)

    def info(self, message, **kwargs):
        self.log("INFO", message, **kwargs)

    def error(self, message, **kwargs):
        self.log("ERROR", message, **kwargs)

    def debug(self, message, **kwargs):
        self.log("DEBUG", message, **kwargs)

    def exception(self, message, **kwargs):
        kwargs["exception"] = True
        self.log("ERROR", message, **kwargs)

    def _filepath(self):
        return os.path.join("logs", self.filename)


def list_to_tree(data):
    """将扁平列表转换为树形结构。"""
    def get_parent_structure(structure):
        """获取父级结构编码。"""
        if not structure:
            return None
        parts = str(structure).split(".")
        return ".".join(parts[:-1]) if len(parts) > 1 else None

    # 创建节点并跟踪父子关系
    nodes = {}
    root_nodes = []

    for item in data:
        structure = item.get("structure")
        node = {
            "title": item.get("title"),
            "start_index": item.get("start_index"),
            "end_index": item.get("end_index"),
            "nodes": [],
        }

        nodes[structure] = node

        # 查找父节点
        parent_structure = get_parent_structure(structure)

        if parent_structure:
            # 如果父节点存在，添加为子节点
            if parent_structure in nodes:
                nodes[parent_structure]["nodes"].append(node)
            else:
                root_nodes.append(node)
        else:
            # 无父节点，作为根节点
            root_nodes.append(node)

    # 清理空的子节点数组
    def clean_node(node):
        if not node["nodes"]:
            del node["nodes"]
        else:
            for child in node["nodes"]:
                clean_node(child)
        return node

    # 清理并返回树
    return [clean_node(node) for node in root_nodes]


def add_preface_if_needed(data):
    """如果文档首页不是第1页，添加前言节点。"""
    if not isinstance(data, list) or not data:
        return data

    if data[0]["physical_index"] is not None and data[0]["physical_index"] > 1:
        preface_node = {
            "structure": "0",
            "title": "Preface",
            "physical_index": 1,
        }
        data.insert(0, preface_node)
    return data


def get_page_tokens(pdf_path, model="gpt-4o-2024-11-20", pdf_parser="PyPDF2"):
    """获取 PDF 每页的文本和 token 数量。"""
    try:
        enc = tiktoken.encoding_for_model(model)
    except KeyError:
        enc = _get_local_o200k_encoding()
    if pdf_parser == "PyPDF2":
        pdf_reader = PyPDF2.PdfReader(pdf_path)
        page_list = []
        for page_num in range(len(pdf_reader.pages)):
            page = pdf_reader.pages[page_num]
            page_text = page.extract_text()
            token_length = len(enc.encode(page_text))
            page_list.append((page_text, token_length))
        return page_list
    elif pdf_parser == "PyMuPDF":
        if isinstance(pdf_path, BytesIO):
            pdf_stream = pdf_path
            doc = pymupdf.open(stream=pdf_stream, filetype="pdf")
        elif (
            isinstance(pdf_path, str)
            and os.path.isfile(pdf_path)
            and pdf_path.lower().endswith(".pdf")
        ):
            doc = pymupdf.open(pdf_path)
        page_list = []
        for page in doc:
            page_text = page.get_text()
            token_length = len(enc.encode(page_text))
            page_list.append((page_text, token_length))
        return page_list
    else:
        raise ValueError(f"Unsupported PDF parser: {pdf_parser}")


def get_text_of_pdf_pages(pdf_pages, start_page, end_page):
    """从预解析的页面列表中获取指定范围的文本。"""
    text = ""
    for page_num in range(start_page - 1, end_page):
        text += pdf_pages[page_num][0]
    return text


def get_text_of_pdf_pages_with_labels(pdf_pages, start_page, end_page):
    """从预解析的页面列表中获取带页码标签的文本。"""
    text = ""
    for page_num in range(start_page - 1, end_page):
        text += f"<physical_index_{page_num + 1}>\n{pdf_pages[page_num][0]}\n<physical_index_{page_num + 1}>\n"
    return text


def get_number_of_pages(pdf_path):
    """获取 PDF 文件的总页数。"""
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    num = len(pdf_reader.pages)
    return num


def post_processing(structure, end_physical_index):
    """后处理：计算页码范围并转换为树形结构。"""
    for i, item in enumerate(structure):
        item["start_index"] = item.get("physical_index")
        if i < len(structure) - 1:
            if structure[i + 1].get("appear_start") == "yes":
                item["end_index"] = structure[i + 1]["physical_index"] - 1
            else:
                item["end_index"] = structure[i + 1]["physical_index"]
        else:
            item["end_index"] = end_physical_index
    tree = list_to_tree(structure)
    if len(tree) != 0:
        return tree
    else:
        ### remove appear_start
        for node in structure:
            node.pop("appear_start", None)
            node.pop("physical_index", None)
        return structure


def clean_structure_post(data):
    """清理结构中的页码相关字段。"""
    if isinstance(data, dict):
        data.pop("page_number", None)
        data.pop("start_index", None)
        data.pop("end_index", None)
        if "nodes" in data:
            clean_structure_post(data["nodes"])
    elif isinstance(data, list):
        for section in data:
            clean_structure_post(section)
    return data


def remove_fields(data, fields=["text"]):
    """递归移除数据中的指定字段。"""
    if isinstance(data, dict):
        return {k: remove_fields(v, fields) for k, v in data.items() if k not in fields}
    elif isinstance(data, list):
        return [remove_fields(item, fields) for item in data]
    return data


def print_toc(tree, indent=0):
    """打印目录树结构。"""
    for node in tree:
        print("  " * indent + node["title"])
        if node.get("nodes"):
            print_toc(node["nodes"], indent + 1)


def print_json(data, max_len=40, indent=2):
    """打印 JSON 数据，长字符串自动截断。"""
    def simplify_data(obj):
        if isinstance(obj, dict):
            return {k: simplify_data(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [simplify_data(item) for item in obj]
        elif isinstance(obj, str) and len(obj) > max_len:
            return obj[:max_len] + "..."
        else:
            return obj

    simplified = simplify_data(data)
    print(json.dumps(simplified, indent=indent, ensure_ascii=False))


def remove_structure_text(data):
    """递归移除结构中的 text 字段。"""
    if isinstance(data, dict):
        data.pop("text", None)
        if "nodes" in data:
            remove_structure_text(data["nodes"])
    elif isinstance(data, list):
        for item in data:
            remove_structure_text(item)
    return data


def check_token_limit(structure, limit=110000):
    """检查结构中是否有节点超过 token 限制。"""
    list = structure_to_list(structure)
    for node in list:
        num_tokens = count_tokens(node["text"], model="gpt-4o")
        if num_tokens > limit:
            print(f"Node ID: {node['node_id']} has {num_tokens} tokens")
            print("Start Index:", node["start_index"])
            print("End Index:", node["end_index"])
            print("Title:", node["title"])
            print("\n")


def convert_physical_index_to_int(data):
    """将 physical_index 字段从字符串转换为整数。"""
    if isinstance(data, list):
        for i in range(len(data)):
            # 检查是否为字典且包含 physical_index 键
            if isinstance(data[i], dict) and "physical_index" in data[i]:
                if isinstance(data[i]["physical_index"], str):
                    if data[i]["physical_index"].startswith("<physical_index_"):
                        data[i]["physical_index"] = int(
                            data[i]["physical_index"].split("_")[-1].rstrip(">").strip()
                        )
                    elif data[i]["physical_index"].startswith("physical_index_"):
                        data[i]["physical_index"] = int(
                            data[i]["physical_index"].split("_")[-1].strip()
                        )
    elif isinstance(data, str):
        if data.startswith("<physical_index_"):
            data = int(data.split("_")[-1].rstrip(">").strip())
        elif data.startswith("physical_index_"):
            data = int(data.split("_")[-1].strip())
        # 检查是否为整数
        if isinstance(data, int):
            return data
        else:
            return None
    return data


def convert_page_to_int(data):
    """将 page 字段从字符串转换为整数。"""
    for item in data:
        if "page" in item and isinstance(item["page"], str):
            try:
                item["page"] = int(item["page"])
            except ValueError:
                # 转换失败时保留原值
                pass
    return data


def add_node_text(node, pdf_pages):
    """为节点添加对应页码范围的文本内容。"""
    if isinstance(node, dict):
        start_page = node.get("start_index")
        end_page = node.get("end_index")
        node["text"] = get_text_of_pdf_pages(pdf_pages, start_page, end_page)
        if "nodes" in node:
            add_node_text(node["nodes"], pdf_pages)
    elif isinstance(node, list):
        for index in range(len(node)):
            add_node_text(node[index], pdf_pages)
    return


def add_node_text_with_labels(node, pdf_pages):
    """为节点添加带页码标签的文本内容。"""
    if isinstance(node, dict):
        start_page = node.get("start_index")
        end_page = node.get("end_index")
        node["text"] = get_text_of_pdf_pages_with_labels(
            pdf_pages, start_page, end_page
        )
        if "nodes" in node:
            add_node_text_with_labels(node["nodes"], pdf_pages)
    elif isinstance(node, list):
        for index in range(len(node)):
            add_node_text_with_labels(node[index], pdf_pages)
    return


async def generate_node_summary(node, model=None):
    """异步生成节点内容的摘要描述。"""
    prompt = f"""You are given a part of a document, your task is to generate a description of the partial document about what are main points covered in the partial document.

    Partial Document Text: {node["text"]}
    
    Directly return the description, do not include any other text.
    """
    response = await ChatGPT_API_async(model, prompt)
    return response


async def generate_summaries_for_structure(structure, model=None):
    """异步为结构中所有节点生成摘要。"""
    nodes = structure_to_list(structure)
    tasks = [generate_node_summary(node, model=model) for node in nodes]
    summaries = await asyncio.gather(*tasks)

    for node, summary in zip(nodes, summaries):
        node["summary"] = summary
    return structure


def create_clean_structure_for_description(structure):
    """创建用于生成文档描述的精简结构，排除 text 等冗余字段。"""
    if isinstance(structure, dict):
        clean_node = {}
        # 仅包含描述所需的关键字段
        for key in ["title", "node_id", "summary", "prefix_summary"]:
            if key in structure:
                clean_node[key] = structure[key]

        # 递归处理子节点
        if "nodes" in structure and structure["nodes"]:
            clean_node["nodes"] = create_clean_structure_for_description(
                structure["nodes"]
            )

        return clean_node
    elif isinstance(structure, list):
        return [create_clean_structure_for_description(item) for item in structure]
    else:
        return structure


def generate_doc_description(structure, model=None):
    """根据文档结构生成一句话描述。"""
    prompt = f"""Your are an expert in generating descriptions for a document.
    You are given a structure of a document. Your task is to generate a one-sentence description for the document, which makes it easy to distinguish the document from other documents.
        
    Document Structure: {structure}
    
    Directly return the description, do not include any other text.
    """
    response = ChatGPT_API(model, prompt)
    return response


def reorder_dict(data, key_order):
    """按指定顺序重排字典的键。"""
    if not key_order:
        return data
    return {key: data[key] for key in key_order if key in data}


def format_structure(structure, order=None):
    """递归格式化结构，按指定顺序排列字段。"""
    if not order:
        return structure
    if isinstance(structure, dict):
        if "nodes" in structure:
            structure["nodes"] = format_structure(structure["nodes"], order)
        if not structure.get("nodes"):
            structure.pop("nodes", None)
        structure = reorder_dict(structure, order)
    elif isinstance(structure, list):
        structure = [format_structure(item, order) for item in structure]
    return structure


class ConfigLoader:
    """配置加载器，支持默认配置与用户配置合并。"""
    def __init__(self, default_path: str = None):
        if default_path is None:
            default_path = Path(__file__).parent.parent / "config.yaml"
        self._default_dict = self._load_yaml(default_path)

    @staticmethod
    def _load_yaml(path):
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    def _validate_keys(self, user_dict):
        unknown_keys = set(user_dict) - set(self._default_dict)
        if unknown_keys:
            raise ValueError(f"Unknown config keys: {unknown_keys}")

    def load(self, user_opt=None) -> config:
        """加载配置，将用户选项与默认值合并。"""
        if user_opt is None:
            user_dict = {}
        elif isinstance(user_opt, config):
            user_dict = vars(user_opt)
        elif isinstance(user_opt, dict):
            user_dict = user_opt
        else:
            raise TypeError("user_opt must be dict, config(SimpleNamespace) or None")

        self._validate_keys(user_dict)
        merged = {**self._default_dict, **user_dict}
        set_llm_settings(merged)
        return config(**merged)
