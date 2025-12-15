"""LLM 客户端封装。

- 同步 chat：直接调用 OpenAI 客户端，带错误分类重试。
- 异步 achat：基于事件循环内的信号量限并发，限制在飞并发。
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
import weakref

import openai

from ..errors import LLMCallError
from .rate_limiter import build_rate_limiter


_MIN_DELAY = 0.5
_BASE_DELAY = 1.0
_MAX_DELAY = 30.0
_JITTER_RATIO = 0.2


_RETRIABLE_ERROR_TYPES = (
    openai.RateLimitError,
    openai.APITimeoutError,
    openai.APIConnectionError,
    openai.InternalServerError,
)
_NON_RETRIABLE_ERROR_TYPES = (
    openai.BadRequestError,
    openai.AuthenticationError,
    openai.PermissionDeniedError,
    openai.NotFoundError,
    openai.UnprocessableEntityError,
)


def _get_retry_after_seconds(exc: Exception) -> float | None:
    """尝试从异常中提取 Retry-After（秒）。"""
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None) if resp is not None else None
    if headers:
        ra = headers.get("Retry-After") or headers.get("retry-after")
        try:
            if ra is not None:
                return float(ra)
        except Exception:
            return None
    return None


def _is_retriable_error(exc: Exception) -> bool:
    """判定异常是否可重试。"""
    if isinstance(exc, _NON_RETRIABLE_ERROR_TYPES):
        return False
    if isinstance(exc, _RETRIABLE_ERROR_TYPES):
        return True

    status = getattr(exc, "status_code", None)
    if status is None:
        resp = getattr(exc, "response", None)
        status = getattr(resp, "status_code", None) if resp is not None else None
    if status in (429, 500, 502, 503, 504):
        return True

    return False


def _compute_backoff(attempt: int, exc: Exception) -> float:
    """指数退避 + 抖动，并优先遵循 Retry-After。"""
    delay = max(_MIN_DELAY, _BASE_DELAY * (2**attempt))
    delay = min(delay, _MAX_DELAY)
    ra = _get_retry_after_seconds(exc)
    if ra is not None:
        delay = max(delay, ra)
    jitter = delay * _JITTER_RATIO
    return max(0.0, delay + random.uniform(-jitter, jitter))


class LLMClient:
    """封装 OpenAI 客户端。"""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout: float = 60.0,
        retry: int = 3,
        rate_limit: tuple[int, float] | dict | None = None,
        max_concurrency: int = 8,
    ):
        self._api_key = api_key
        self._base_url = base_url
        self._model = model
        self._timeout = timeout
        self._retry = retry
        self._max_concurrency = max(1, int(max_concurrency))
        self._rate_limiter = build_rate_limiter(rate_limit)
        self._sync_client: openai.OpenAI | None = None
        self._async_client: openai.AsyncOpenAI | None = None
        self._async_loop: asyncio.AbstractEventLoop | None = None
        self._loop_semaphores: weakref.WeakKeyDictionary[
            asyncio.AbstractEventLoop, asyncio.Semaphore
        ] = weakref.WeakKeyDictionary()

    @property
    def model(self) -> str:
        return self._model

    def _get_sync_client(self) -> openai.OpenAI:
        if self._sync_client is None:
            self._sync_client = openai.OpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
            )
        return self._sync_client

    def _get_async_client(self) -> openai.AsyncOpenAI:
        loop = asyncio.get_running_loop()
        if (
            self._async_client is None
            or self._async_loop is None
            or self._async_loop is not loop
            or self._async_loop.is_closed()
        ):
            self._async_client = openai.AsyncOpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
            )
            self._async_loop = loop
        return self._async_client

    def _get_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        semaphore = self._loop_semaphores.get(loop)
        if semaphore is None:
            semaphore = asyncio.Semaphore(self._max_concurrency)
            self._loop_semaphores[loop] = semaphore
        return semaphore

    def chat(
        self,
        prompt: str,
        *,
        model: str | None = None,
        timeout: float | None = None,
        retry: int | None = None,
    ) -> str:
        """同步调用 LLM（带重试/退避）。"""
        model = model or self._model
        max_retries = retry if retry is not None else self._retry
        client = self._get_sync_client()

        for attempt in range(max_retries):
            try:
                if self._rate_limiter:
                    self._rate_limiter.acquire()
                response = client.chat.completions.create(
                    model=model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0,
                    timeout=timeout or self._timeout,
                )
                return response.choices[0].message.content
            except Exception as e:
                if (attempt >= max_retries - 1) or (not _is_retriable_error(e)):
                    raise LLMCallError("LLM 调用失败", last_error=e) from e
                delay = _compute_backoff(attempt, e)
                logging.warning(
                    "LLM 调用失败，将在 %.2fs 后重试（%d/%d）：%s",
                    delay,
                    attempt + 1,
                    max_retries,
                    e,
                )
                time.sleep(delay)

        raise LLMCallError("LLM 调用失败")

    async def _achat_direct(
        self,
        prompt: str,
        *,
        model: str,
        timeout: float,
        retry: int,
    ) -> str:
        """真正执行一次异步 LLM 调用（带重试/退避）。"""
        client = self._get_async_client()

        for attempt in range(retry):
            try:
                if self._rate_limiter:
                    await self._rate_limiter.acquire_async()
                response = await client.chat.completions.create(
                    model=model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0,
                    timeout=timeout,
                )
                return response.choices[0].message.content
            except Exception as e:
                if (attempt >= retry - 1) or (not _is_retriable_error(e)):
                    raise LLMCallError("LLM 调用失败", last_error=e) from e
                delay = _compute_backoff(attempt, e)
                logging.warning(
                    "LLM 异步调用失败，将在 %.2fs 后重试（%d/%d）：%s",
                    delay,
                    attempt + 1,
                    retry,
                    e,
                )
                await asyncio.sleep(delay)

        raise LLMCallError("LLM 调用失败")

    async def achat(
        self,
        prompt: str,
        *,
        model: str | None = None,
        timeout: float | None = None,
        retry: int | None = None,
    ) -> str:
        """异步调用 LLM（走调度器）。"""
        model = model or self._model
        max_retries = retry if retry is not None else self._retry
        to = timeout or self._timeout
        semaphore = self._get_semaphore()
        async with semaphore:
            return await self._achat_direct(prompt, model=model, timeout=to, retry=max_retries)

    def close(self) -> None:
        """释放同步客户端资源。异步客户端请使用 aclose()。"""
        if self._sync_client is not None:
            self._sync_client.close()
            self._sync_client = None

        self._loop_semaphores.clear()

        if self._async_client is not None:
            async_client = self._async_client
            try:
                loop = self._async_loop
                if loop is not None and loop.is_running() and not loop.is_closed():
                    try:
                        running_loop = asyncio.get_running_loop()
                    except RuntimeError:
                        running_loop = None

                    if running_loop is loop:
                        loop.create_task(async_client.close())
                    else:
                        asyncio.run_coroutine_threadsafe(async_client.close(), loop).result()
                else:
                    logging.debug("异步客户端事件循环已关闭或不存在，跳过 close()。")
            except Exception as e:
                logging.warning("关闭异步客户端失败，已跳过: %s", e)
            finally:
                self._async_client = None
                self._async_loop = None

    async def aclose(self) -> None:
        """异步释放资源。"""
        if self._sync_client is not None:
            self._sync_client.close()
            self._sync_client = None

        loop = asyncio.get_running_loop()
        self._loop_semaphores.pop(loop, None)

        if self._async_client is not None:
            try:
                await self._async_client.close()
            finally:
                self._async_client = None
                self._async_loop = None
