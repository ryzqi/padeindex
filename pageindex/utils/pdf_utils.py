"""PDF 处理工具"""

import logging
import os
import re
from io import BytesIO

import PyPDF2
import pymupdf

from ..encoding.tokenizer import _resolve_encoding


def extract_text_from_pdf(pdf_path):
    """从 PDF 文件中提取全部文本（线性拼接）。"""
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    texts = []
    for page in pdf_reader.pages:
        texts.append(page.extract_text() or "")
    return "".join(texts)


def get_pdf_title(pdf_path):
    """获取 PDF 文件的标题元数据"""
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    meta = pdf_reader.metadata
    title = meta.title if meta and meta.title else "Untitled"
    return title


def get_text_of_pages(pdf_path, start_page, end_page, tag=True):
    """获取指定页码范围的文本，可选添加页码标签（线性拼接）。"""
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    parts = []
    for page_num in range(start_page - 1, end_page):
        page = pdf_reader.pages[page_num]
        page_text = page.extract_text() or ""
        if tag:
            parts.append(
                f"<start_index_{page_num + 1}>\n{page_text}\n<end_index_{page_num + 1}>\n"
            )
        else:
            parts.append(page_text)
    return "".join(parts)


def get_first_start_page_from_text(text):
    """从文本中提取第一个页码标签的页码"""
    start_page = -1
    start_page_match = re.search(r"<start_index_(\d+)>", text)
    if start_page_match:
        start_page = int(start_page_match.group(1))
    return start_page


def get_last_start_page_from_text(text):
    """从文本中提取最后一个页码标签的页码"""
    start_page = -1
    start_page_matches = re.finditer(r"<start_index_(\d+)>", text)
    matches_list = list(start_page_matches)
    if matches_list:
        start_page = int(matches_list[-1].group(1))
    return start_page


def sanitize_filename(filename, replacement="-"):
    """清理文件名中的非法字符"""
    return filename.replace("/", replacement)


def get_pdf_name(pdf_path):
    """获取 PDF 文件名，支持文件路径和 BytesIO 对象"""
    if isinstance(pdf_path, str):
        pdf_name = os.path.basename(pdf_path)
    elif isinstance(pdf_path, BytesIO):
        pdf_reader = PyPDF2.PdfReader(pdf_path)
        meta = pdf_reader.metadata
        pdf_name = meta.title if meta and meta.title else "Untitled"
        pdf_name = sanitize_filename(pdf_name)
    return pdf_name


def get_page_tokens(
    pdf_path,
    model="gpt-4o-2024-11-20",
    pdf_parser="PyMuPDF",
    encoding_name: str | None = None,
):
    """获取 PDF 每页的文本和 token 数量。

    默认优先使用 PyMuPDF 解析；若解析失败且 pdf_parser 为 PyMuPDF，则自动回退 PyPDF2。
    token 统计使用批量编码以降低 CPU 开销。
    """
    enc = _resolve_encoding(model=model, encoding_name=encoding_name)

    def _encode_texts(texts: list[str]) -> list[int]:
        try:
            batches = enc.encode_batch(texts)  # type: ignore[attr-defined]
            return [len(b) for b in batches]
        except Exception:
            return [len(enc.encode(t)) for t in texts]

    if pdf_parser == "PyMuPDF":
        try:
            if isinstance(pdf_path, BytesIO):
                doc = pymupdf.open(stream=pdf_path, filetype="pdf")
            elif (
                isinstance(pdf_path, str)
                and os.path.isfile(pdf_path)
                and pdf_path.lower().endswith(".pdf")
            ):
                doc = pymupdf.open(pdf_path)
            else:
                raise ValueError(
                    "Unsupported input type. Expected a PDF file path or BytesIO object."
                )

            page_texts = [(page.get_text() or "") for page in doc]
            token_lengths = _encode_texts(page_texts)
            return list(zip(page_texts, token_lengths))
        except Exception as e:
            logging.warning("PyMuPDF 解析失败，回退 PyPDF2: %s", e)
            pdf_parser = "PyPDF2"

    if pdf_parser == "PyPDF2":
        pdf_reader = PyPDF2.PdfReader(pdf_path)
        page_texts = [(page.extract_text() or "") for page in pdf_reader.pages]
        token_lengths = _encode_texts(page_texts)
        return list(zip(page_texts, token_lengths))

    raise ValueError(f"Unsupported PDF parser: {pdf_parser}")


def get_text_of_pdf_pages(pdf_pages, start_page, end_page):
    """从预解析的页面列表中获取指定范围的文本（线性拼接）。"""
    parts = []
    for page_num in range(start_page - 1, end_page):
        parts.append(pdf_pages[page_num][0])
    return "".join(parts)


def get_text_of_pdf_pages_with_labels(pdf_pages, start_page, end_page):
    """从预解析的页面列表中获取带页码标签的文本（线性拼接）。"""
    parts = []
    for page_num in range(start_page - 1, end_page):
        parts.append(
            f"<physical_index_{page_num + 1}>\n{pdf_pages[page_num][0]}\n<physical_index_{page_num + 1}>\n"
        )
    return "".join(parts)


def get_number_of_pages(pdf_path):
    """获取 PDF 文件的总页数"""
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    num = len(pdf_reader.pages)
    return num
