"""歷史回補的分頁邏輯：由新到舊往回翻頁，直到涵蓋要求的區間。"""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.timeframes import Timeframe
from app.modules.market_data.backfill import iter_candle_pages, iter_candle_pages_forward
from app.modules.market_data.errors import ProviderProtocolError
from app.modules.market_data.types import Candle

pytestmark = pytest.mark.unit

T0 = datetime(2026, 1, 1, tzinfo=UTC)
H1 = Timeframe.H1


def make_candle(hour: int) -> Candle:
    return Candle(
        open_time=T0 + timedelta(hours=hour),
        open=1.0,
        high=2.0,
        low=0.5,
        close=1.5,
        volume=1.0,
        is_closed=True,
    )


class FakeProvider:
    """模擬交易所：持有 `total` 根 K 線，每次最多回傳 `page_size` 根（open_time < end）。"""

    def __init__(self, total: int, page_size: int) -> None:
        self.candles = [make_candle(h) for h in range(total)]
        self.max_candles_per_request = page_size
        self.requests: list[datetime | None] = []

    def fetch_candles(
        self, symbol: str, timeframe: Timeframe, *, end: datetime | None, limit: int
    ) -> list[Candle]:
        self.requests.append(end)
        older = [c for c in self.candles if end is None or c.open_time < end]
        return older[-limit:]


def hours(pages: list[list[Candle]]) -> list[int]:
    return sorted(int((c.open_time - T0).total_seconds() // 3600) for page in pages for c in page)


def test_every_candle_in_the_range_is_returned_exactly_once() -> None:
    provider = FakeProvider(total=100, page_size=7)

    pages = list(
        iter_candle_pages(provider, "X", H1, T0 + timedelta(hours=10), T0 + timedelta(hours=60))
    )

    assert hours(pages) == list(range(10, 60))


def test_pages_are_fetched_from_newest_to_oldest() -> None:
    provider = FakeProvider(total=30, page_size=10)

    pages = list(iter_candle_pages(provider, "X", H1, T0, T0 + timedelta(hours=30)))

    assert [page[0].open_time.hour + (page[0].open_time.day - 1) * 24 for page in pages] == [
        20,
        10,
        0,
    ]


def test_each_page_is_sorted_ascending() -> None:
    provider = FakeProvider(total=20, page_size=6)

    for page in iter_candle_pages(provider, "X", H1, T0, T0 + timedelta(hours=20)):
        assert page == sorted(page, key=lambda c: c.open_time)


def test_paging_stops_once_the_start_of_the_range_is_covered() -> None:
    provider = FakeProvider(total=1000, page_size=10)

    list(
        iter_candle_pages(provider, "X", H1, T0 + timedelta(hours=980), T0 + timedelta(hours=1000))
    )

    assert len(provider.requests) == 2


def test_paging_stops_when_the_exchange_has_no_older_data() -> None:
    provider = FakeProvider(total=5, page_size=10)
    far_past = T0 - timedelta(days=365)

    pages = list(iter_candle_pages(provider, "X", H1, far_past, T0 + timedelta(hours=5)))

    assert hours(pages) == [0, 1, 2, 3, 4]
    assert len(provider.requests) == 2  # 第二次回傳空頁 → 停止


def test_resume_cursor_skips_pages_that_were_already_fetched() -> None:
    provider = FakeProvider(total=50, page_size=10)

    pages = list(
        iter_candle_pages(
            provider, "X", H1, T0, T0 + timedelta(hours=50), resume_before=T0 + timedelta(hours=20)
        )
    )

    assert hours(pages) == list(range(0, 20))
    assert provider.requests[0] == T0 + timedelta(hours=20)


def test_empty_range_makes_no_requests() -> None:
    provider = FakeProvider(total=10, page_size=5)

    assert list(iter_candle_pages(provider, "X", H1, T0, T0)) == []
    assert provider.requests == []


def test_provider_that_never_moves_backwards_is_detected() -> None:
    class StuckProvider(FakeProvider):
        def fetch_candles(
            self, symbol: str, timeframe: Timeframe, *, end: datetime | None, limit: int
        ) -> list[Candle]:
            return [make_candle(99)]  # 不管游標在哪都回傳同一根

    provider = StuckProvider(total=0, page_size=10)

    with pytest.raises(ProviderProtocolError):
        list(iter_candle_pages(provider, "X", H1, T0, T0 + timedelta(hours=50)))


# ---- 由舊到新（增量同步）----
def forward_hours(
    provider: FakeProvider, start_hour: int, end_hour: int, resume_from: datetime | None = None
) -> list[int]:
    segments = iter_candle_pages_forward(
        provider,
        "X",
        H1,
        T0 + timedelta(hours=start_hour),
        T0 + timedelta(hours=end_hour),
        resume_from=resume_from,
    )
    return [
        int((c.open_time - T0).total_seconds() // 3600) for candles, _ in segments for c in candles
    ]


def test_forward_paging_returns_every_candle_in_order_exactly_once() -> None:
    provider = FakeProvider(total=100, page_size=7)

    assert forward_hours(provider, 10, 60) == list(range(10, 60))


def test_forward_paging_reports_contiguous_progress() -> None:
    provider = FakeProvider(total=100, page_size=10)

    progress = [
        done
        for _, done in iter_candle_pages_forward(provider, "X", H1, T0, T0 + timedelta(hours=25))
    ]

    assert progress == [T0 + timedelta(hours=h) for h in (10, 20, 25)]


def test_forward_paging_resumes_from_the_saved_position() -> None:
    provider = FakeProvider(total=100, page_size=10)

    hours_after_resume = forward_hours(provider, 0, 40, resume_from=T0 + timedelta(hours=20))

    assert hours_after_resume == list(range(20, 40))
    assert len(provider.requests) == 2


def test_forward_paging_keeps_advancing_through_periods_without_data() -> None:
    provider = FakeProvider(total=100, page_size=10)
    provider.candles = [make_candle(h) for h in range(100) if not 20 <= h < 45]

    assert forward_hours(provider, 0, 60) == [*range(0, 20), *range(45, 60)]


def test_forward_paging_includes_the_candle_that_is_still_forming() -> None:
    provider = FakeProvider(total=50, page_size=100)
    now = T0 + timedelta(hours=48, minutes=30)

    segments = list(iter_candle_pages_forward(provider, "X", H1, T0 + timedelta(hours=46), now))

    assert [c.open_time for candles, _ in segments for c in candles] == [
        T0 + timedelta(hours=h) for h in (46, 47, 48)
    ]


class StingyProvider(FakeProvider):
    """宣告每次可給 `page_size` 根，實際上最多只給 `actual` 根的資料來源。"""

    def __init__(self, total: int, page_size: int, actual: int) -> None:
        super().__init__(total, page_size)
        self.actual = actual

    def fetch_candles(
        self, symbol: str, timeframe: Timeframe, *, end: datetime | None, limit: int
    ) -> list[Candle]:
        return super().fetch_candles(symbol, timeframe, end=end, limit=min(limit, self.actual))


def test_forward_paging_leaves_no_hole_when_the_source_returns_short_pages() -> None:
    provider = StingyProvider(total=100, page_size=30, actual=10)

    assert forward_hours(provider, 0, 60) == list(range(60))


def test_forward_paging_makes_one_request_per_window_when_pages_are_full() -> None:
    provider = FakeProvider(total=100, page_size=10)

    forward_hours(provider, 0, 40)

    assert len(provider.requests) == 4


def test_forward_paging_rejects_a_source_that_ignores_the_end_parameter() -> None:
    provider = FakeProvider(total=100, page_size=10)
    provider.fetch_candles = lambda *args, **kwargs: [make_candle(99)]  # type: ignore[method-assign]

    with pytest.raises(ProviderProtocolError):
        forward_hours(provider, 0, 20)
