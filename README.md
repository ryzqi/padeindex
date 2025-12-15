# PageIndex

PageIndex 是一个用于 **长文档结构化索引** 的 Python 库：给定 PDF 或 Markdown 文档，PageIndex 会生成一个接近“目录/大纲”的树形结构（`structure`），每个节点包含标题与页面范围（PDF）或行号范围（Markdown），并可选生成节点摘要与整篇文档描述。

它的核心价值是把“如何在长文档里找答案”从传统的向量相似度检索，转换为 **基于文档结构的推理式检索**：先把文档变成树，再让 LLM 在树上做“选节点”，最后只把选中的节点正文喂给模型回答。

## 上游来源

本仓库基于 `https://github.com/VectifyAI/PageIndex` 上游仓库进行开发与适配；如与上游文档存在出入，请以本仓库代码与 README 为准。

## 能做什么

- 将 PDF 解析为树结构：节点包含 `title`、`start_index`、`end_index`、可选 `node_id`/`summary`/`text`
- 将 Markdown 解析为树结构：节点包含 `title`、`line_num`、层级关系、可选 `node_id`/`summary`/`text`
- 提供一套最小化的“树检索 → 汇总上下文 → 回答”辅助函数（`pageindex.search`）

## 核心概念（先理解再上手）

- `structure`：索引结果中的“目录树”，本质是 `list[dict]`；每个节点可能包含子节点字段 `nodes`。
- 节点（node）：一个 `dict`，最常见字段为 `title`（标题）和 `nodes`（子节点列表）。
- `node_id`：可选字段（建议开启），用于唯一标识节点；后续“树检索选节点 → 汇总上下文”依赖它。
- `summary` / `prefix_summary`：可选字段（需要 LLM 生成）。通常叶子节点写入 `summary`，非叶子节点写入 `prefix_summary`。
- `text`：可选字段（可能很长）。建议只在最终回答阶段使用；树检索阶段尽量不要把 `text` 放入提示词。
- PDF vs Markdown：
  - PDF 节点常见 `start_index`/`end_index`（页码范围）
  - Markdown 节点常见 `line_num`/`level`（行号/标题级别）

## 项目结构（源码导航）

- `pageindex/client.py`：`PageIndex`/`AsyncPageIndex` 客户端入口
- `pageindex/config.py`：统一配置（`Config`）与默认值
- `pageindex/processors/pdf/`：PDF 目录检测、页码对齐、树构建与校验
- `pageindex/processors/markdown/`：Markdown 标题抽取、树构建、thinning（可选）
- `pageindex/llm/`：OpenAI SDK 封装（重试、退避、限速、并发）
- `pageindex/search/`：树检索提示词构造与上下文汇总（最小闭环）
- `pageindex/tree/`：树结构操作工具（展平、映射、移除字段、打印等）
- `pageindex/utils/`：JSON/PDF/日志等通用工具
- `pageindex/prompts/`：用于 TOC/校验/摘要等的提示词模板
- `test_client.py`：最小化可运行示例（同步/异步 + PDF/Markdown）

## 安装与环境

- Python：建议 3.10+
- 依赖：见 `requirements.txt`（`openai` / `pymupdf` / `PyPDF2` / `tiktoken` / `python-dotenv` 等）

在仓库根目录执行：

```bash
pip install --upgrade -r requirements.txt
```

建议从仓库根目录运行示例/脚本，确保可直接 `import pageindex`（或将仓库路径加入 `PYTHONPATH`）。

## 配置（API Key 与可选端点）

PageIndex 库本身不强制读取 `.env`/`config.yaml`；你可以：

- 在代码里显式传 `api_key`/`base_url`/`model`
- 或参考 `test_client.py` 用 `python-dotenv` 从 `.env` 读取环境变量

在根目录创建（或编辑）`.env`：

```bash
# 二选一即可
CHATGPT_API_KEY=你的_key
# OPENAI_API_KEY=你的_key

# 可选：OpenAI 兼容端点/自建网关
OPENAI_BASE_URL=https://api.openai.com/v1

# 可选：覆盖默认模型（默认值见 `pageindex/config.py`）
OPENAI_MODEL=gpt-4o-mini
```

## 快速开始（直接运行示例）

`test_client.py` 提供了可运行的最小闭环：建立索引 → 树检索选节点 → 汇总节点上下文 → 生成答案，并将索引结果默认保存到 `data/`。

```bash
# 1) 同步 + Markdown（默认使用 tests/rag.md）
python test_client.py --sync --md

# 2) 同步 + PDF（默认使用 tests/rag.pdf）
python test_client.py --sync --pdf

# 3) 指定任意文档与问题
python test_client.py --sync --doc path/to/doc.pdf --question "问题..."

# 4) 异步模式（适合在异步应用/Notebook 中）
python test_client.py --async --doc path/to/doc.pdf --question "问题..."
```

输出为 JSON（打印到 stdout），其中包含：命中的 `node_list`、索引节点数量、最终 `answer`，以及可选的索引文件路径。

### `test_client.py` 参数说明

- `--sync`：使用同步客户端 `PageIndex`（默认）
- `--async`：使用异步客户端 `AsyncPageIndex`
- `--md`：使用内置 Markdown 示例 `tests/rag.md`（默认）
- `--pdf`：使用内置 PDF 示例 `tests/rag.pdf`
- `--doc <path>`：指定任意文档路径（`.md/.pdf`）
- `--question "<问题>"`：指定检索问题（默认：`Max–Min semantic chunking 的步骤是什么？`）
- `--index-dir <dir>`：索引输出目录（默认：`data/`）
- `--no-save-index`：不保存索引 JSON（默认会保存）
- 兼容旧用法：`python test_client.py [doc_path] [question]`

## 典型使用流程（推荐：无向量树检索）

> 目标：把“长文档找答案”拆成两段：先让模型在树上选节点（只看标题/摘要），再只对命中节点的正文做最终回答。

1) 建索引：`client.index(doc, ...)` 得到 `structure`
2) 建映射：`create_node_mapping(structure)` 得到 `node_id -> node`
3) 树检索：`strip_fields(structure)` 去掉 `text`，再用 `build_tree_search_prompt(...)` 让模型产出 `node_list`
4) 汇总上下文：`collect_node_context(node_list, node_map)`
5) 最终回答：`build_answer_prompt(context, question)` 再调用一次模型生成答案

上面 3)~5) 的“树检索提示词/上下文拼装”只是参考实现：你可以替换为自己的提示词、规则引擎或其他模型。

## 作为库使用：生成索引

### 同步客户端

```python
import os
from pageindex import PageIndex

api_key = os.getenv("CHATGPT_API_KEY") or os.getenv("OPENAI_API_KEY")
if not api_key:
    raise RuntimeError("缺少 API Key：请设置 CHATGPT_API_KEY 或 OPENAI_API_KEY")

with PageIndex(
    api_key=api_key,
    base_url=os.getenv("OPENAI_BASE_URL"),
    model=os.getenv("OPENAI_MODEL"),
    # 也可以在这里设置索引默认值（等价于 Config 字段）
    if_add_node_id="yes",
    if_add_doc_description="no",
) as client:
    result = client.index(
        "tests/rag.pdf",
        # index() 里传的 options 会覆盖构造时的默认值
        if_add_node_summary="yes",
        if_add_node_text="no",
        pdf_parser="PyMuPDF",  # 或 PyPDF2
    )

print(result.keys())  # doc_name / (doc_description) / structure
```

注意事项：

- `PageIndex.index(doc, ...)` 目前期望 `doc` 为文件路径字符串；处理器选择依赖扩展名（`.md/.markdown` 走 Markdown，其余默认按 PDF 处理）。
- 如果你的代码运行在已有事件循环中（例如 Jupyter/async web 框架），请使用 `AsyncPageIndex`，避免同步封装在运行中 loop 上报错。

### 异步客户端

```python
import os
import asyncio
from pageindex import AsyncPageIndex

async def main():
    api_key = os.getenv("CHATGPT_API_KEY") or os.getenv("OPENAI_API_KEY")
    async with AsyncPageIndex(api_key=api_key) as client:
        result = await client.index("tests/rag.md", if_add_node_text="yes")
        print(result["doc_name"], len(result["structure"]))

asyncio.run(main())
```

## 基于树的检索/问答（无向量最小流程）

PageIndex 在 `pageindex.search` 提供了树检索与问答的提示词构造与上下文汇总工具；你可以按如下方式把“索引结果”接入自己的 RAG 流程：

```python
from pageindex import (
    PageIndex,
    build_tree_search_prompt,
    build_answer_prompt,
    collect_node_context,
    create_node_mapping,
    strip_fields,
)
from pageindex.utils import extract_json

question = "..."

with PageIndex(api_key="sk-...") as client:
    index_result = client.index("doc.pdf", if_add_node_text="yes", if_add_node_id="yes")

    structure = index_result["structure"]
    node_map = create_node_mapping(structure)

    # 默认 drop_keys=("text",)：树检索阶段不要把正文塞进提示
    tree_without_text = strip_fields(structure)
    search_prompt = build_tree_search_prompt(question, tree_without_text)

    search_raw = client.llm_client.chat(search_prompt)
    node_ids = (extract_json(search_raw) or {}).get("node_list") or list(node_map.keys())

    # 汇总命中节点的正文/摘要，作为最终回答上下文
    context = collect_node_context(node_ids, node_map)
    answer_prompt = build_answer_prompt(context, question)
    answer = client.llm_client.chat(answer_prompt)

print(answer)
```

要点：树检索阶段尽量不要把正文（`text`）放进提示里；只有在最终回答阶段才汇总命中节点的正文/摘要。

## API 参考（函数说明）

本节按“你实际会调用哪些函数”来组织：优先覆盖 `pageindex/__init__.py` 暴露的 API，其次补充常用的 `pageindex.tree` / `pageindex.utils`。

### 1) 客户端：`PageIndex` / `AsyncPageIndex`

#### `PageIndex`

- `PageIndex(api_key, base_url=None, model=None, timeout=60.0, retry=3, encoding_name=None, rate_limit=None, **options)`
  - 作用：创建同步客户端；内部会构造 `Config` 并创建 `LLMClient`。
  - `**options`：其余索引配置项（见后文 `Config` 全量参数表），例如 `llm_max_concurrency/if_add_node_text/...`。
- `index(doc: str, **options) -> dict`
  - 作用：根据 `doc` 路径构建索引并返回结果字典。
  - 处理器选择：`.md/.markdown` 走 Markdown，其余默认按 PDF 处理。
  - 传参方式：把“索引策略/输出开关”作为关键字参数传入，例如：`if_add_node_text="yes"`、`pdf_parser="PyMuPDF"`。
- `llm_client -> LLMClient`
  - 作用：暴露底层 LLM 客户端，用于自定义提示词/高级调用。
- `close() -> None`
  - 作用：释放资源；建议用 `with PageIndex(...) as client:` 自动关闭。

#### `AsyncPageIndex`

- `AsyncPageIndex(...)`：构造参数与 `PageIndex` 一致。
- `await index(doc: str, **options) -> dict`
- `await close() -> None`
- 建议用法：`async with AsyncPageIndex(...) as client:`

### 2) 树检索最小工具：`pageindex.search`

- `strip_fields(data, drop_keys=("text",))`
  - 作用：递归删除字段（默认去掉 `text`），用于“树检索阶段不喂正文”。
  - 参数：`drop_keys` 支持自定义，例如 `("text", "summary")`。
- `build_tree_search_prompt(question: str, tree_without_text) -> str`
  - 作用：构造“在树上选节点”的提示词，要求模型输出形如 `{"thinking": "...", "node_list": [...]}` 的 JSON。
  - 参数：
    - `question`：用户问题
    - `tree_without_text`：通常传 `strip_fields(structure)` 的结果
- `collect_node_context(node_ids, node_mapping, *, max_total_chars=6000) -> str`
  - 作用：把 `node_list` 对应节点的 `text`（缺失则回退 `summary`）汇总成上下文，超过长度会裁剪。
  - 参数：`max_total_chars` 控制拼接后最大字符数（不是 token）。
- `build_answer_prompt(context: str, question: str, *, max_context_chars=6000) -> str`
  - 作用：构造最终问答提示词，超长会裁剪。

### 3) 树结构辅助：`pageindex.tree`（常用）

> 这些函数适合做“结构清洗/统计/调试”。如果你只做最小闭环，优先用 `create_node_mapping` + `strip_fields` 就够了。

- `create_node_mapping(structure) -> dict[str, dict]`
  - 作用：把树拍平成 `node_id -> node` 映射；会跳过缺失 `node_id` 的节点、对重复 `node_id` 记录 warning 并保留第一个。
- `structure_to_list(structure) -> list[dict]`：把树展平为列表（DFS 顺序）。
- `get_leaf_nodes(structure) -> list[dict]`：获取所有叶子节点。
- `get_nodes(structure) -> list[dict]`：获取所有节点（不含子字段）。
- `remove_fields(data, fields) -> Any`：递归移除任意字段集合（比 `strip_fields` 更通用）。
- `remove_structure_text(data) -> Any`：递归移除 `text` 字段（对结构清洗更直接）。
- `print_toc(tree, indent=0)`：打印目录树（调试用）。
- `print_json(data, max_len=200, indent=2)`：打印 JSON（长字符串会截断，调试用）。

### 4) JSON / PDF 工具：`pageindex.utils`（常用）

- `extract_json(content) -> dict | list`
  - 作用：宽松解析 JSON（适合解析 LLM 输出）；失败会尝试简单修复，仍失败返回空 dict/list。
- `extract_json_strict(content) -> dict | list`
  - 作用：严格解析 JSON；失败抛 `JsonParseError`。
- `get_json_content(response) -> str | None`
  - 作用：从响应里抽取 ``json ...`` 代码块内容（不解析）。
- `get_page_tokens(pdf_path, model, pdf_parser, encoding_name) -> list[dict]`
  - 作用：解析 PDF 每页文本并统计 token。
  - 说明：默认优先 PyMuPDF，必要时自动回退 PyPDF2；token 统计使用批量编码以降低 CPU 开销。
- `JsonLogger(file_path)`：JSONL 格式日志记录器（见 `logs/` 目录输出）。

### 5) 附：更多工具函数索引（按模块）

以下为“可直接 import 调用”的辅助函数速查（不展开示例）。更适合做结构清洗、调试打印、二次开发：

#### `pageindex.tree`

- `write_node_id(data, node_id)`：递归写入/分配节点 `node_id`
- `structure_to_list(structure)`：树展平为列表（DFS）
- `list_to_tree(data)`：列表转回树结构
- `add_node_text(node, pdf_pages)`：按页码范围为节点填充 `text`
- `add_node_text_with_labels(node, pdf_pages)`：同上，但附带页码标签
- `create_node_mapping(structure)`：构建 `node_id -> node` 映射
- `post_processing(structure, end_physical_index)`：PDF 树后处理（页码范围等）
- `get_nodes(structure)`：获取所有节点（不含子字段）
- `get_leaf_nodes(structure)`：获取所有叶子节点
- `is_leaf_node(data, node_id)`：判断节点是否叶子
- `get_last_node(structure)`：获取展平列表的最后一个节点
- `clean_structure_post(data)`：清理结构中的页码相关字段
- `remove_fields(data, fields)`：递归移除指定字段
- `remove_structure_text(data)`：递归移除 `text`
- `check_token_limit(structure, limit)`：检查是否有节点超 token 限制
- `convert_physical_index_to_int(data)`：把 `physical_index` 转为 `int`
- `convert_page_to_int(data)`：把 `page` 转为 `int`
- `add_preface_if_needed(data)`：需要时补“前言”节点
- `create_clean_structure_for_description(structure)`：为生成文档描述创建精简结构
- `reorder_dict(data, key_order)`：按 key 顺序重排字典
- `format_structure(structure, order)`：递归格式化结构字段顺序
- `print_toc(tree, indent=0)`：打印目录树
- `print_json(data, max_len=200, indent=2)`：打印 JSON（长字符串截断）
- `generate_node_summary(node, llm, model)`：生成单节点摘要（异步）
- `generate_summaries_for_structure(structure, llm, model)`：批量生成节点摘要（异步）
- `generate_doc_description(structure, llm, model)`：生成文档一句话描述（同步）

#### `pageindex.utils`

- `get_json_content(response)`：抽取 JSON 代码块内容（不解析）
- `extract_json(content)`：宽松解析 JSON（失败返回空对象）
- `extract_json_strict(content)`：严格解析 JSON（失败抛异常）
- `extract_text_from_pdf(pdf_path)`：提取 PDF 全文（线性拼接）
- `get_pdf_title(pdf_path)`：读取 PDF 元数据标题
- `get_text_of_pages(pdf_path, start_page, end_page, tag)`：按页码范围抽取文本
- `get_first_start_page_from_text(text)`：从文本中提取第一个页码标签
- `get_last_start_page_from_text(text)`：从文本中提取最后一个页码标签
- `sanitize_filename(filename, replacement="_")`：清理文件名非法字符
- `get_pdf_name(pdf_path)`：获取 PDF 文件名（路径或 BytesIO）
- `get_number_of_pages(pdf_path)`：获取 PDF 总页数
- `get_page_tokens(pdf_path, model, pdf_parser, encoding_name)`：解析每页文本并统计 token
- `get_text_of_pdf_pages(pdf_pages, start_page, end_page)`：从预解析页面列表取文本
- `get_text_of_pdf_pages_with_labels(pdf_pages, start_page, end_page)`：同上但附页码标签
- `JsonLogger(file_path)`：JSONL 日志记录器

## 配置与参数

PageIndex 的参数分两层：

1) **构造客户端**：主要影响 LLM 调用行为（模型、超时、重试、限速、并发等）。
2) **调用 `index(doc, **options)`**：主要影响“索引构建策略”和“输出字段”。

### 1) 构造客户端（影响 LLM 调用行为）

对应 `pageindex/client.py`：

- `api_key`：必填
- `base_url`：默认 `https://api.openai.com/v1`
- `model`：默认 `gpt-4o-mini`
- `timeout` / `retry`：请求超时（秒）与重试次数
- `rate_limit=(max_requests, period_seconds)`：简单限速（可选）
- `llm_max_concurrency`：异步 `achat` 并发上限（可选；走 `**options` 传入）
- `encoding_name`：tiktoken 编码名（默认 `o200k_base`）

重要说明：`index()` 的 `options` 会合并到本次索引配置，但 **不会重建** 已创建的 `LLMClient`；因此 `timeout/retry/rate_limit/llm_max_concurrency/model` 等更建议在构造客户端时设置。

### 2) 调用 `index(doc, **options)`（影响索引构建策略与输出）

输出开关（值为字符串：`"yes"`/`"no"`）：

- `if_add_node_id`：是否写入 `node_id`（默认 `"yes"`）
- `if_add_node_summary`：是否生成节点摘要（默认 `"no"`；开启会增加 LLM 调用）
- `if_add_node_text`：是否把正文写入节点 `text`（默认 `"no"`；可能非常大）
- `if_add_doc_description`：是否生成整篇文档一句话描述（默认 `"yes"`；开启会增加 LLM 调用）

PDF 专属：

- `pdf_parser`：`"PyMuPDF"`（默认）或 `"PyPDF2"`
- `toc_check_page_num`：检查正文前 N 页用于目录对齐（默认 20）
- `max_page_num_each_node`：每个节点最大页数（默认 10）
- `max_token_num_each_node`：每个节点最大 token 数（默认 20000）
- `toc_max_rounds`：目录解析续写最大轮次（默认 6）
- `toc_max_depth`：大节点递归拆分最大深度（默认 6）
- `toc_timeout_seconds`：目录解析整体超时（秒，`None` 表示不启用）

Markdown 专属：

- `if_thinning`：是否对树进行精简（thinning，默认 `False`）
- `min_token_threshold`：thinning 的最小 token 阈值（默认 5000）
- `summary_token_threshold`：节点摘要阈值（默认 200；低于阈值直接用原文）

### 3) `Config` 全量参数表（含默认值）

`Config` 定义在 `pageindex/config.py`。`PageIndex.__init__(..., **options)` 与 `index(..., **options)` 的可用参数基本一致（除 `doc` 外）。

通用 / LLM：

- `api_key: str`（必填）
- `base_url: str = "https://api.openai.com/v1"`
- `model: str = "gpt-4o-mini"`
- `timeout: float = 60.0`
- `retry: int = 3`
- `rate_limit: tuple[int, float] | None = None`
- `llm_max_concurrency: int = 8`（仅影响异步 `achat` 的并发 worker）
- `encoding_name: str = "o200k_base"`

输出相关（字符串 `"yes"`/`"no"`）：

- `if_add_node_summary: str = "no"`
- `if_add_doc_description: str = "yes"`
- `if_add_node_text: str = "no"`
- `if_add_node_id: str = "yes"`

PDF 相关：

- `toc_check_page_num: int = 20`
- `max_page_num_each_node: int = 10`
- `max_token_num_each_node: int = 20000`
- `toc_max_rounds: int = 6`
- `toc_max_depth: int = 6`
- `toc_timeout_seconds: float | None = None`
- `pdf_parser: str = "PyMuPDF"`

Markdown 相关：

- `if_thinning: bool = False`
- `min_token_threshold: int = 5000`
- `summary_token_threshold: int = 200`

## 输出格式

`index()` 返回一个字典：

- `doc_name`：文档名（不含扩展名）
- `structure`：树结构（`list`）
- `doc_description`：仅当 `if_add_doc_description="yes"` 时返回

PDF 节点常见字段：

```jsonc
{
  "title": "INTRODUCTION",
  "start_index": 1,
  "end_index": 2,
  "node_id": "0002",
  "summary": "...", // 可选：开启 if_add_node_summary
  "text": "...",    // 可选：开启 if_add_node_text
  "nodes": [...]
}
```

Markdown 节点常见字段（示意）：

```jsonc
{
  "title": "1. 概述",
  "level": 1,
  "line_num": 12,
  "node_id": "0003",
  "summary": "...",
  "text": "...",
  "nodes": [...]
}
```

提示：`structure` 里的字段并非完全固定（例如 PDF 目录解析/校验阶段可能引入临时字段），如果你需要做稳定的后处理，建议先用 `strip_fields/remove_fields` 做一次清洗。

## 日志与调试

- 处理 PDF 时会在 `logs/` 下生成 JSONL 日志文件（每行一个 JSON），便于回放与排障：`pageindex/utils/logger.py`
- 如需验证结构示例，可查看 `tests/results/*.json`

常见排障建议：

- **同步/异步冲突**：如果在 Jupyter/异步框架里用同步 `PageIndex` 报“事件循环已运行”，改用 `AsyncPageIndex`。
- **成本控制**：默认 `if_add_doc_description="yes"` 会额外调用一次 LLM 生成描述；如不需要可显式设为 `"no"`。
- **提示词过长**：树检索阶段务必先 `strip_fields(structure)` 去掉 `text`；并在 `collect_node_context`/`build_answer_prompt` 里用 `max_*_chars` 限制长度。
