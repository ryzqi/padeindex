"""Prompt 加载器。

集中从 pageindex/prompts 读取 Prompt 文本，并做进程内缓存。
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict

# 进程内缓存，避免重复读盘
_PROMPT_CACHE: Dict[str, str] = {}

# prompts 目录位于 pageindex/prompts
_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


def load_prompt(key: str) -> str:
    """加载指定 key 的 Prompt 文本。

    Args:
        key: 不含扩展名的文件基名（如 "01_toc_detect_single_page"）。

    Returns:
        Prompt 原始文本（未做变量替换）。

    Raises:
        ValueError: key 非法。
        FileNotFoundError: Prompt 文件缺失。
        RuntimeError: Prompt 文件不可读或其他 I/O 错误。
    """
    if not isinstance(key, str) or not key.strip():
        raise ValueError(f"Prompt key 必须是非空字符串: key={key!r}")

    if key in _PROMPT_CACHE:
        return _PROMPT_CACHE[key]

    file_path = (_PROMPTS_DIR / f"{key}.txt").resolve()
    try:
        text = file_path.read_text(encoding="utf-8")
    except FileNotFoundError as e:
        raise FileNotFoundError(
            f"Prompt 文件不存在: key={key}, path={file_path}"
        ) from e
    except Exception as e:
        raise RuntimeError(
            f"Prompt 文件读取失败: key={key}, path={file_path}, error={e}"
        ) from e

    _PROMPT_CACHE[key] = text
    return text
