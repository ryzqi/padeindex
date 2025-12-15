"""处理器工厂模块"""
from .base import DocumentProcessor


def get_processor(doc_path: str) -> DocumentProcessor:
    """根据文档路径返回对应的处理器"""
    if doc_path.lower().endswith((".md", ".markdown")):
        from .markdown.processor import MarkdownProcessor
        return MarkdownProcessor()
    from .pdf.processor import PDFProcessor
    return PDFProcessor()


__all__ = ["DocumentProcessor", "get_processor"]
