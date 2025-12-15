"""PageIndex 异常族定义。

统一错误语义，便于调用方按类型处理降级/重试。
"""

from __future__ import annotations


class PageIndexError(Exception):
    """PageIndex 领域内所有异常的基类。"""


class ConfigError(PageIndexError):
    """配置校验失败。"""


class LLMCallError(PageIndexError):
    """LLM 调用失败（已尽最大重试）。"""

    def __init__(self, message: str, *, last_error: Exception | None = None):
        super().__init__(message)
        self.last_error = last_error


class JsonParseError(PageIndexError):
    """JSON 解析失败。"""

    def __init__(self, message: str, *, raw: str | None = None):
        super().__init__(message)
        self.raw = raw


class TocParseError(PageIndexError):
    """目录（TOC）解析/修复流程失败或已降级。"""

    def __init__(self, message: str, *, raw: str | None = None):
        super().__init__(message)
        self.raw = raw
