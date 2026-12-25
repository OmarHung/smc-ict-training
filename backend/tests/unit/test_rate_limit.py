import pytest

from app.core.rate_limit import SlidingWindowRateLimiter

pytestmark = pytest.mark.unit


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_allows_requests_up_to_the_limit_then_blocks() -> None:
    limiter = SlidingWindowRateLimiter(limit=3, window_seconds=60, clock=FakeClock())

    results = [limiter.allow("client") for _ in range(4)]

    assert results == [True, True, True, False]


def test_requests_are_allowed_again_after_the_window_passes() -> None:
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60, clock=clock)
    assert limiter.allow("client") is True
    assert limiter.allow("client") is False

    clock.now = 60.0

    assert limiter.allow("client") is True


def test_each_client_has_an_independent_budget() -> None:
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60, clock=FakeClock())

    assert limiter.allow("a") is True
    assert limiter.allow("b") is True
    assert limiter.allow("a") is False


def test_non_positive_limit_disables_rate_limiting() -> None:
    limiter = SlidingWindowRateLimiter(limit=0, clock=FakeClock())

    assert all(limiter.allow("client") for _ in range(1000))
