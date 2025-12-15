"""PageIndex 库：文档索引生成工具。

新 API（推荐）：
    from pageindex import PageIndex, AsyncPageIndex

    client = PageIndex(api_key="sk-...", base_url="https://...")
    result = client.index("doc.pdf")
"""

from .client import AsyncPageIndex, PageIndex
from .search import (
    build_answer_prompt,
    build_tree_search_prompt,
    collect_node_context,
    strip_fields,
)
from .tree import create_node_mapping

__version__ = "0.2.0"

__all__ = [
    "PageIndex",
    "AsyncPageIndex",
    "build_tree_search_prompt",
    "collect_node_context",
    "build_answer_prompt",
    "strip_fields",
    "create_node_mapping",
]
