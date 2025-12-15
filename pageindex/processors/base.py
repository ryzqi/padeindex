"""文档处理器基础协议定义"""
from typing import Protocol, Any

from ..config import Config


class DocumentProcessor(Protocol):
    """文档处理器协议"""

    def process(self, doc: Any, llm_client: Any, config: Config) -> dict:
        """同步处理文档"""
        ...

    async def process_async(self, doc: Any, llm_client: Any, config: Config) -> dict:
        """异步处理文档"""
        ...

    async def aprocess(self, doc: Any, llm_client: Any, config: Config) -> dict:
        """异步处理文档的统一别名（与 Markdown/PDFProcessor 保持一致）。"""
        ...
