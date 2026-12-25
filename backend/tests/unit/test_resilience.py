"""Rate limit 管理與重試（斷線自動恢復）的單元測試。"""

import pytest

from app.modules.market_data.resilience import BlockingRateLimiter, RetryPolicy, call_with_retry

pytestmark = pytest.mark.unit


class FakeTime:
    """可控制的時鐘：sleep 只會把時間往前推，不會真的等待。"""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_limiter_does_not_wait_while_under_the_limit() -> None:
    time = FakeTime()
    limiter = BlockingRateLimiter(3, 2.0, clock=time.clock, sleep=time.sleep)

    for _ in range(3):
        limiter.acquire()

    assert time.sleeps == []


def test_limiter_waits_until_the_oldest_call_leaves_the_window() -> None:
    time = FakeTime()
    limiter = BlockingRateLimiter(2, 2.0, clock=time.clock, sleep=time.sleep)
    limiter.acquire()
    time.now = 0.5
    limiter.acquire()

    limiter.acquire()

    # 第一次呼叫在 t=0，視窗 2 秒 → 必須等到 t=2.0
    assert time.now == pytest.approx(2.0)
    assert sum(time.sleeps) == pytest.approx(1.5)


def test_limiter_never_exceeds_the_limit_within_any_window() -> None:
    time = FakeTime()
    limiter = BlockingRateLimiter(5, 1.0, clock=time.clock, sleep=time.sleep)
    stamps: list[float] = []

    for _ in range(23):
        limiter.acquire()
        stamps.append(time.now)

    for index, start in enumerate(stamps):
        in_window = [t for t in stamps[index:] if t < start + 1.0]
        assert len(in_window) <= 5


def test_retry_returns_immediately_on_success() -> None:
    time = FakeTime()

    result = call_with_retry(lambda: "ok", RetryPolicy(), lambda _: True, sleep=time.sleep)

    assert result == "ok"
    assert time.sleeps == []


def test_retry_recovers_from_transient_failures_with_exponential_backoff() -> None:
    time = FakeTime()
    attempts: list[int] = []

    def flaky() -> str:
        attempts.append(1)
        if len(attempts) < 3:
            raise ConnectionError("暫時性錯誤")
        return "recovered"

    policy = RetryPolicy(max_attempts=5, base_delay=1.0, max_delay=30.0, jitter=0.0)
    result = call_with_retry(flaky, policy, lambda _: True, sleep=time.sleep)

    assert result == "recovered"
    assert time.sleeps == [1.0, 2.0]


def test_retry_gives_up_after_max_attempts_and_raises_the_last_error() -> None:
    time = FakeTime()
    policy = RetryPolicy(max_attempts=3, base_delay=1.0, jitter=0.0)

    def always_fails() -> str:
        raise ConnectionError("仍然失敗")

    with pytest.raises(ConnectionError, match="仍然失敗"):
        call_with_retry(always_fails, policy, lambda _: True, sleep=time.sleep)

    assert len(time.sleeps) == 2


def test_non_retryable_errors_are_raised_without_waiting() -> None:
    time = FakeTime()

    def bad_request() -> str:
        raise ValueError("參數錯誤")

    with pytest.raises(ValueError, match="參數錯誤"):
        call_with_retry(bad_request, RetryPolicy(), lambda _: False, sleep=time.sleep)

    assert time.sleeps == []


def test_backoff_delay_is_capped_at_max_delay() -> None:
    time = FakeTime()
    policy = RetryPolicy(max_attempts=6, base_delay=10.0, max_delay=25.0, jitter=0.0)

    def always_fails() -> str:
        raise ConnectionError

    with pytest.raises(ConnectionError):
        call_with_retry(always_fails, policy, lambda _: True, sleep=time.sleep)

    assert time.sleeps == [10.0, 20.0, 25.0, 25.0, 25.0]
