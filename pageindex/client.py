"""PageIndex 客户端类。"""

from __future__ import annotations

from .config import Config
from .llm import LLMClient
from .encoding import ensure_encoding


class _BasePageIndex:
    """PageIndex 基类，封装公共初始化逻辑。"""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 60.0,
        retry: int = 3,
        encoding_name: str | None = None,
        rate_limit: tuple[int, float] | None = None,
        **options,
    ):
        """初始化客户端。

        Args:
            api_key: OpenAI API Key（必填）
            base_url: API 基础 URL
            model: 模型名称
            timeout: 请求超时（秒）
            retry: 重试次数
            encoding_name: 编码名称
            rate_limit: 限速配置 (max_requests, period_seconds)
            **options: 其他索引选项
        """
        # 构建配置
        config_kwargs = {"api_key": api_key}
        if base_url is not None:
            config_kwargs["base_url"] = base_url
        if model is not None:
            config_kwargs["model"] = model
        config_kwargs["timeout"] = timeout
        config_kwargs["retry"] = retry
        if encoding_name is not None:
            config_kwargs["encoding_name"] = encoding_name
        if rate_limit is not None:
            config_kwargs["rate_limit"] = rate_limit
        config_kwargs.update(options)

        self._config = Config(**config_kwargs)
        ensure_encoding(self._config.encoding_name)
        self._llm = LLMClient(
            api_key=self._config.api_key,
            base_url=self._config.base_url,
            model=self._config.model,
            timeout=self._config.timeout,
            retry=self._config.retry,
            rate_limit=self._config.rate_limit,
            max_concurrency=self._config.llm_max_concurrency,
        )

    @property
    def llm_client(self) -> LLMClient:
        """公开 LLMClient，便于示例和高级调用。"""
        return self._llm


class PageIndex(_BasePageIndex):
    """PageIndex 同步客户端。"""

    def index(self, doc: str, **options) -> dict:
        """处理文档并生成索引结构。

        Args:
            doc: 文档路径（PDF 或 Markdown）
            **options: 覆盖默认选项

        Returns:
            索引结构字典
        """
        from .processors import get_processor

        merged_config = self._config.merge(**options) if options else self._config
        processor = get_processor(doc)
        return processor.process(doc, self._llm, merged_config)

    def close(self) -> None:
        """释放资源。"""
        self._llm.close()

    def __enter__(self) -> PageIndex:
        return self

    def __exit__(self, *args) -> None:
        self.close()


class AsyncPageIndex(_BasePageIndex):
    """PageIndex 异步客户端。"""

    async def index(self, doc: str, **options) -> dict:
        """异步处理文档并生成索引结构。

        Args:
            doc: 文档路径（PDF 或 Markdown）
            **options: 覆盖默认选项

        Returns:
            索引结构字典
        """
        from .processors import get_processor

        merged_config = self._config.merge(**options) if options else self._config
        processor = get_processor(doc)
        return await processor.aprocess(doc, self._llm, merged_config)

    async def close(self) -> None:
        """释放资源。"""
        await self._llm.aclose()

    async def __aenter__(self) -> AsyncPageIndex:
        return self

    async def __aexit__(self, *args) -> None:
        await self.close()
