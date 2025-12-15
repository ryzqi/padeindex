"""JSON 处理工具

提供 strict/lenient 两种解析策略：
- strict：解析失败直接抛 JsonParseError，用于关键链路。
- lenient：尽力修复并返回空对象兜底，用于非关键链路。
"""

from __future__ import annotations

import json
import logging

from ..errors import JsonParseError


def get_json_content(response: str) -> str:
    """从响应中提取 JSON 代码块内容（不解析）。"""
    start_idx = response.find("```json")
    if start_idx != -1:
        start_idx += 7
        response = response[start_idx:]

    end_idx = response.rfind("```")
    if end_idx != -1:
        response = response[:end_idx]

    return response.strip()


def _extract_json_text(content: str) -> str:
    """抽取并规范化 JSON 文本。"""
    start_idx = content.find("```json")
    if start_idx != -1:
        start_idx += 7
        end_idx = content.rfind("```")
        json_content = content[start_idx:end_idx].strip()
    else:
        json_content = content.strip()

    json_content = json_content.replace("None", "null")
    json_content = json_content.replace("\n", " ").replace("\r", " ")
    json_content = " ".join(json_content.split())
    return json_content


def extract_json_strict(content: str):
    """严格解析 JSON，失败抛 JsonParseError。"""
    json_text = _extract_json_text(content)
    try:
        return json.loads(json_text)
    except json.JSONDecodeError as e:
        raise JsonParseError("JSON 解析失败", raw=json_text) from e
    except Exception as e:
        raise JsonParseError(f"JSON 解析失败: {e}", raw=json_text) from e


def extract_json(content: str):
    """宽松解析 JSON。

    解析失败时尝试简单修复（去除尾随逗号等），仍失败则返回空 dict/list。
    """
    try:
        return extract_json_strict(content)
    except JsonParseError as e:
        logging.error("JSON 提取失败: %s", e)
        raw = e.raw or ""
        if not raw:
            return {}
        try:
            fixed = raw.replace(",]", "]").replace(",}", "}")
            return json.loads(fixed)
        except Exception:
            logging.error("清理后仍无法解析 JSON")
            return {}
