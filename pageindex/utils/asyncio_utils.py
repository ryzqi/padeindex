"""Asyncio helpers.

该模块用于同步入口安全地运行协程，并在关闭事件循环前做必要的资源回收：
- 尝试调用传入对象的 ``aclose()``（若存在）
"""

from __future__ import annotations

import asyncio
import inspect
from typing import Any, Awaitable, Iterable, TypeVar


T = TypeVar("T")


async def _aclose_targets(aclose_targets: Iterable[Any]) -> None:
    for target in aclose_targets:
        aclose = getattr(target, "aclose", None)
        if aclose is None or not callable(aclose):
            continue
        try:
            result = aclose()
            if inspect.isawaitable(result):
                await result
        except Exception:
            pass


def run_coroutine_in_new_loop(
    coro: Awaitable[T],
    *,
    running_loop_error: str,
    aclose_targets: Iterable[Any] = (),
) -> T:
    """在新的事件循环中运行协程，并保证关闭前完成清理。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        raise RuntimeError(running_loop_error)

    async def _runner() -> T:
        try:
            return await coro
        finally:
            await _aclose_targets(aclose_targets)

    return asyncio.run(_runner())
