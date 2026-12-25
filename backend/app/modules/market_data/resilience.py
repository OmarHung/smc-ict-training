"""對外部 API 的保護機制：client 端節流與重試（指數退避）。

時鐘與 sleep 都可以注入，測試時不需要真的等待。
"""

import random
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

T = TypeVar("T")


class BlockingRateLimiter:
    """滑動視窗節流：任意 `period_seconds` 內最多 `max_calls` 次，超過就等待。

    每個行程各自計數。若同時執行多個 worker 行程，請把上限設得比交易所公告值保守。
    """

    def __init__(
        self,
        max_calls: int,
        period_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_calls <= 0 or period_seconds <= 0:
            raise ValueError("max_calls 與 period_seconds 必須大於 0")
        self._max_calls = max_calls
        self._period = period_seconds
        self._clock = clock
        self._sleep = sleep
        self._calls: deque[float] = deque()

    def acquire(self) -> None:
        """取得一次呼叫額度；必要時阻塞到額度釋出。"""
        while True:
            now = self._clock()
            while self._calls and now - self._calls[0] >= self._period:
                self._calls.popleft()
            if len(self._calls) < self._max_calls:
                self._calls.append(now)
                return
            self._sleep(self._calls[0] + self._period - now)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 5
    base_delay: float = 0.5
    max_delay: float = 30.0
    jitter: float = 0.1
    """延遲的隨機抖動比例（0.1 代表 ±10%），避免多個 client 同時重試。"""

    def delay_for(self, attempt: int, rand: Callable[[], float] = random.random) -> float:
        """第 `attempt` 次失敗後（從 1 起算）要等待的秒數。"""
        delay = min(self.base_delay * (2 ** (attempt - 1)), self.max_delay)
        if self.jitter:
            delay *= 1 + self.jitter * (2 * rand() - 1)
        return delay


def call_with_retry(
    func: Callable[[], T],
    policy: RetryPolicy,
    is_retryable: Callable[[Exception], bool],
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """執行 `func`；遇到可重試的例外就退避後再試，超過次數則拋出最後一次的例外。"""
    attempt = 1
    while True:
        try:
            return func()
        except Exception as exc:
            if attempt >= policy.max_attempts or not is_retryable(exc):
                raise
            sleep(policy.delay_for(attempt))
            attempt += 1
