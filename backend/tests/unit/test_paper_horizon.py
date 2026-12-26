"""模擬交易可以處理到哪一個時刻：那一刻以前的 K 線與資金費率必須都已經在資料庫裡。"""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.timeframes import Timeframe
from app.modules.paper_trading.horizon import SymbolFeed, data_horizon

pytestmark = pytest.mark.unit

M5, M15, H1, H4 = Timeframe.M5, Timeframe.M15, Timeframe.H1, Timeframe.H4
BTC, ETH = "BTC-USDT-SWAP", "ETH-USDT-SWAP"


def at(hour: int, minute: int = 0, *, day: int = 2) -> datetime:
    return datetime(2026, 3, day, hour, minute, tzinfo=UTC)


NOW = at(10, 37)


def feed(
    symbol: str = BTC,
    *,
    m5: datetime | None = at(10, 35),
    m15: datetime | None = at(10, 30),
    h1: datetime | None = at(10),
    funding: tuple[datetime, ...] = (),
) -> SymbolFeed:
    return SymbolFeed(symbol, {M5: m5, M15: m15, H1: h1}, funding)


def horizon(*feeds: SymbolFeed, now: datetime = NOW):
    return data_horizon(feeds, M5, now=now)


def test_everything_up_to_date_reaches_the_last_closed_execution_bar() -> None:
    result = horizon(feed())

    assert result.as_of == at(10, 35)
    assert result.waiting_for is None


def test_larger_timeframe_only_matters_once_its_next_bar_should_have_closed() -> None:
    # 1H 最後一根在 10:00 收盤：11:00 之前不會有新的 1H K 線，所以 10:35 的資料是完整的
    assert horizon(feed(h1=at(10))).as_of == at(10, 35)


def test_missing_bar_of_a_larger_timeframe_holds_the_horizon_before_it() -> None:
    # 15m 在 10:30 收盤的那一根還沒到：只能處理到 10:25
    result = horizon(feed(m15=at(10, 15)))

    assert result.as_of == at(10, 25)
    assert result.waiting_for == f"等待 {BTC} 15m 在 2026-03-02 10:30 UTC 收盤的 K 線"


def test_stale_hourly_bar_holds_everything_after_it() -> None:
    result = horizon(feed(h1=at(9)))

    assert result.as_of == at(9, 55)
    assert result.waiting_for == f"等待 {BTC} 1H 在 2026-03-02 10:00 UTC 收盤的 K 線"


def test_horizon_is_the_earliest_across_symbols() -> None:
    result = horizon(feed(BTC), feed(ETH, m5=at(10, 20), m15=at(10, 15)))

    assert result.as_of == at(10, 20)
    assert result.waiting_for == f"等待 {ETH} 5m 在 2026-03-02 10:25 UTC 收盤的 K 線"


def test_execution_bar_that_cannot_have_closed_yet_is_not_waited_for() -> None:
    # 現在是 10:37，下一根 5m 要到 10:40 才收盤：沒有在等任何東西
    assert horizon(feed(), now=at(10, 39)).waiting_for is None
    assert horizon(feed(), now=at(10, 40)).waiting_for == (
        f"等待 {BTC} 5m 在 2026-03-02 10:40 UTC 收盤的 K 線"
    )


def test_timeframe_without_any_closed_bar_gives_no_horizon() -> None:
    result = horizon(feed(h1=None))

    assert result.as_of is None
    assert result.waiting_for == f"{BTC} 1H 沒有任何已收盤的 K 線"


def test_no_symbols_is_refused() -> None:
    with pytest.raises(ValueError, match="至少要有一個商品"):
        data_horizon([], M5, now=NOW)


def test_feed_without_the_execution_timeframe_is_refused() -> None:
    with pytest.raises(ValueError, match="撮合用的時間框架"):
        data_horizon([SymbolFeed(BTC, {H1: at(10)})], M5, now=NOW)


# ---- 資金費率 ----
def test_funding_settlement_that_has_not_arrived_holds_the_horizon_before_it() -> None:
    # 每 8 小時結算一次，最後一筆是 00:00：08:00 的那一筆還沒有，只能處理到 07:55
    result = horizon(feed(funding=(at(16, day=1), at(0))))

    assert result.as_of == at(7, 55)
    assert result.waiting_for == f"等待 {BTC} 在 2026-03-02 08:00 UTC 結算的資金費率"


def test_funding_that_has_arrived_does_not_hold_anything() -> None:
    result = horizon(feed(funding=(at(0), at(8))))

    assert result.as_of == at(10, 35)
    assert result.waiting_for is None


def test_settlement_interval_is_the_shortest_recent_gap() -> None:
    # 最近的結算間隔有 8 小時也有 4 小時：用最短的那個等下一筆（寧可多等，不要漏掉一次結算）
    times = (at(8, day=1), at(16, day=1), at(0), at(4))

    result = horizon(feed(funding=times))

    assert result.as_of == at(7, 55)
    assert result.waiting_for == f"等待 {BTC} 在 2026-03-02 08:00 UTC 結算的資金費率"


def test_hole_in_the_stored_settlements_does_not_lengthen_the_interval() -> None:
    # 中間少了一筆（00:00 → 16:00 隔了 16 小時）：仍然依 8 小時推算，下一筆是隔天 00:00
    times = (at(8, day=1), at(16, day=1), at(0), at(16))
    before = feed(m5=at(23, 55), m15=at(23, 45), h1=at(23), funding=times)
    after = feed(m5=at(0, 5, day=3), m15=at(0, 0, day=3), h1=at(0, day=3), funding=times)

    on_time = horizon(before, now=at(23, 59))
    overdue = horizon(after, now=at(0, 7, day=3))

    assert on_time.as_of == at(23, 55)
    assert on_time.waiting_for is None
    assert overdue.as_of == at(23, 55)
    assert overdue.waiting_for == f"等待 {BTC} 在 2026-03-03 00:00 UTC 結算的資金費率"


@pytest.mark.parametrize("funding", [(), (at(0),)])
def test_symbol_without_a_known_settlement_interval_is_not_held(
    funding: tuple[datetime, ...],
) -> None:
    assert horizon(feed(funding=funding)).as_of == at(10, 35)


def test_horizon_never_passes_now() -> None:
    late = feed(m5=at(10, 35), m15=at(10, 30), h1=at(10))

    assert horizon(late, now=at(10, 36) - timedelta(minutes=5)).as_of == at(10, 30)
