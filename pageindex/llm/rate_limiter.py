"""时间窗口限速器。"""

import asyncio
import time
from collections import deque
import threading


class RateLimiter:
    """简单时间窗口限速器，线程安全，支持同步/异步调用。"""

    def __init__(self, max_requests: int, period_seconds: float):
        if max_requests <= 0 or period_seconds <= 0:
            raise ValueError("rate_limit 参数必须大于 0")
        self.max_requests = int(max_requests)
        self.period_seconds = float(period_seconds)
        self._timestamps = deque()
        self._lock = threading.Lock()

    def _reserve(self) -> float:
        now = time.monotonic()
        window_start = now - self.period_seconds
        while self._timestamps and self._timestamps[0] <= window_start:
            self._timestamps.popleft()
        if len(self._timestamps) < self.max_requests:
            self._timestamps.append(now)
            return 0.0
        return self._timestamps[0] + self.period_seconds - now

    def acquire(self) -> None:
        while True:
            with self._lock:
                wait_for = self._reserve()
            if wait_for <= 0:
                return
            time.sleep(wait_for)

    async def acquire_async(self) -> None:
        while True:
            with self._lock:
                wait_for = self._reserve()
            if wait_for <= 0:
                return
            await asyncio.sleep(wait_for)


def build_rate_limiter(rate_limit: tuple[int, float] | dict | None) -> RateLimiter | None:
    """标准化用户传入的限速配置。"""
    if rate_limit is None:
        return None
    max_requests = None
    period_seconds = None
    if isinstance(rate_limit, dict):
        max_requests = rate_limit.get("max_requests")
        period_seconds = rate_limit.get("period_seconds") or rate_limit.get("per_seconds")
    elif isinstance(rate_limit, (tuple, list)) and len(rate_limit) == 2:
        max_requests, period_seconds = rate_limit
    else:
        raise ValueError("rate_limit 需为 (max_requests, period_seconds) 或包含对应键的 dict")
    if max_requests is None or period_seconds is None:
        raise ValueError("rate_limit 缺少 max_requests 或 period_seconds")
    return RateLimiter(int(max_requests), float(period_seconds))
