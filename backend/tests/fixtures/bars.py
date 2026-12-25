"""規則引擎測試用的合成 K 線建構工具。

合成 K 線只用來建立「結果可以事先推算」的測試案例，不會進入資料庫，也不代表任何真實行情。
"""

import random
from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import groupby

from app.core.timeframes import Timeframe
from app.modules.smc.types import Bar

BAR_START = datetime(2026, 3, 2, tzinfo=UTC)  # 星期一
DEFAULT_TIMEFRAME = Timeframe.M15


def make_bar(
    index: int,
    open_: float,
    high: float,
    low: float,
    close: float,
    *,
    volume: float = 100.0,
    timeframe: Timeframe = DEFAULT_TIMEFRAME,
    start: datetime = BAR_START,
) -> Bar:
    open_time = start + index * timeframe.delta
    return Bar(open_time, open_time + timeframe.delta, open_, high, low, close, volume)


def hlc_bars(
    rows: Sequence[tuple[float, float, float]],
    *,
    first_open: float | None = None,
    timeframe: Timeframe = DEFAULT_TIMEFRAME,
    start: datetime = BAR_START,
) -> list[Bar]:
    """由 (high, low, close) 建立連續的 K 線；每根的開盤價等於前一根的收盤價。"""
    bars: list[Bar] = []
    previous_close = first_open if first_open is not None else rows[0][2]
    for index, (high, low, close) in enumerate(rows):
        open_ = min(max(previous_close, low), high)
        bars.append(make_bar(index, open_, high, low, close, timeframe=timeframe, start=start))
        previous_close = close
    return bars


def ohlc_bars(
    rows: Sequence[tuple[float, float, float, float]],
    *,
    timeframe: Timeframe = DEFAULT_TIMEFRAME,
    start: datetime = BAR_START,
) -> list[Bar]:
    return [
        make_bar(index, *row, timeframe=timeframe, start=start) for index, row in enumerate(rows)
    ]


def bar_time(index: int, *, timeframe: Timeframe = DEFAULT_TIMEFRAME) -> datetime:
    """第 `index` 根 K 線的開盤時間。"""
    return BAR_START + index * timeframe.delta


def close_time(index: int, *, timeframe: Timeframe = DEFAULT_TIMEFRAME) -> datetime:
    """第 `index` 根 K 線的收盤時間。"""
    return BAR_START + (index + 1) * timeframe.delta


def random_walk_bars(
    count: int,
    *,
    seed: int,
    timeframe: Timeframe = DEFAULT_TIMEFRAME,
    start: datetime = BAR_START,
    missing_ratio: float = 0.0,
) -> list[Bar]:
    """固定亂數種子的隨機走勢，用來檢查「不論走勢長什麼樣都必須成立」的性質。

    大約每 20 根出現一次大實體 K 線（讓 Displacement、FVG、結構突破都會發生）；
    `missing_ratio` > 0 時隨機抽掉一部分 K 線，模擬資料缺漏。
    """
    generator = random.Random(seed)
    bars: list[Bar] = []
    price = 100.0
    for index in range(count):
        step = generator.gauss(0.0, 0.004) * (5.0 if generator.random() < 0.05 else 1.0)
        open_ = price
        close = max(open_ * (1.0 + step), 1.0)
        high = max(open_, close) * (1.0 + abs(generator.gauss(0.0, 0.0015)))
        low = min(open_, close) * (1.0 - abs(generator.gauss(0.0, 0.0015)))
        volume = generator.uniform(50.0, 150.0) * (1.0 + abs(step) * 200.0)
        price = close
        is_missing = generator.random() < missing_ratio
        if not is_missing:
            bars.append(
                make_bar(
                    index, open_, high, low, close, volume=volume, timeframe=timeframe, start=start
                )
            )
    return bars


def aggregate_bars(bars: Sequence[Bar], timeframe: Timeframe, per: int) -> list[Bar]:
    """把小週期 K 線合成 `timeframe`；不滿 `per` 根的那一根不產生（它還沒收盤）。"""
    merged: list[Bar] = []
    for open_time, group in groupby(bars, key=lambda bar: timeframe.floor(bar.open_time)):
        parts = list(group)
        if len(parts) != per:
            continue
        merged.append(
            Bar(
                open_time=open_time,
                close_time=open_time + timeframe.delta,
                open=parts[0].open,
                high=max(part.high for part in parts),
                low=min(part.low for part in parts),
                close=parts[-1].close,
                volume=sum(part.volume for part in parts),
            )
        )
    return merged
