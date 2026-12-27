"""把主動買賣量、溢價、資金費率與未平倉量，換成每根 K 線收盤時已經知道的數字。"""

import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
import polars as pl
from numpy.typing import NDArray

from app.modules.pattern_net_flow.spec import DIGESTS, SCALE_DAYS, TOTAL_BARS
from app.modules.smc.types import Bar

type Floats = NDArray[np.float64]
type Frames = Mapping[str, pl.DataFrame]
VALUES = ("taker", "premium", "premium_change", "funding", "open_interest")
VALUE_SIGN = np.array([-1.0, -1.0, -1.0, -1.0, 1.0], dtype=np.float32)
"""看跌時要不要反過來：未平倉量的增減沒有方向。"""
CHANNELS = (*VALUES, "premium_known", "open_interest_known")
CHANNEL_SIGN = np.concatenate([VALUE_SIGN, np.ones(2, dtype=np.float32)])
TOTALS = tuple(f"{name}_{bars}" for bars in TOTAL_BARS for name in VALUES)
QUARTER = 900.0
HOUR = 3600.0
MAX_AGE = 3 * HOUR
"""未平倉量超過這麼久沒有更新，就當成沒有。"""
LIMIT = 5.0
DAY = 86400.0


class FlowDataError(RuntimeError):
    """檔案不存在，或內容和訓練前檢查過的不同。"""


def load_frames(folder: Path, symbol: str) -> dict[str, pl.DataFrame]:
    result = {}
    for name in ("candles", "premium", "funding", "open_interest"):
        path = folder / f"{symbol}-{name}.parquet"
        if not path.exists():
            raise FlowDataError(f"找不到 {path.name}，先執行 scripts.fetch_market_flow fetch")
        if hashlib.sha256(path.read_bytes()).hexdigest() != DIGESTS[f"{symbol}-{name}"]:
            raise FlowDataError(f"{path.name} 的內容和檢查過的不同")
        result[name] = pl.read_parquet(path)
    return result


def _latest(time: Floats, values: Floats, moments: Floats, max_age: float) -> Floats:
    """每個時刻（含）以前最近的一筆；太舊或沒有就是 nan。"""
    place = np.searchsorted(time, moments, side="right") - 1
    known = (place >= 0) & (moments - time[np.maximum(place, 0)] <= max_age)
    return np.where(known, values[np.maximum(place, 0)], np.nan)


def _seconds(frame: pl.DataFrame) -> Floats:
    return frame["time"].to_numpy() / 1000.0


def _taker(candles: pl.DataFrame, opened: Floats, closed: Floats) -> Floats:
    """這根 K 線期間（主動買 − 主動賣）÷ 成交量；期間內缺任何一根就是 nan。"""
    time = _seconds(candles)
    volume, buy = (candles[name].to_numpy() for name in ("volume", "taker_buy"))
    first, last = np.searchsorted(time, opened), np.searchsorted(time, closed)
    sums = [np.concatenate([[0.0], np.cumsum(values)]) for values in (volume, buy)]
    total, bought = (values[last] - values[first] for values in sums)
    complete = (last - first == np.round((closed - opened) / QUARTER)) & (total > 0)
    return np.where(complete, (2 * bought - total) / np.where(total > 0, total, 1.0), np.nan)


def _change(values: Floats) -> Floats:
    return np.concatenate([[np.nan], np.diff(values)])


def raw_values(bars: Sequence[Bar], frames: Frames) -> Floats:
    """每根 K 線一列、`VALUES` 每種一欄；沒有的是 nan。只用收盤當下已經知道的資料。"""
    opened = np.array([bar.open_time.timestamp() for bar in bars])
    closed = np.array([bar.close_time.timestamp() for bar in bars])
    premium_frame, funding_frame = frames["premium"], frames["funding"]
    premium = _latest(
        _seconds(premium_frame) + QUARTER, premium_frame["premium"].to_numpy(), closed, 0.0
    )
    # 結算時間有幾毫秒的誤差；和收盤同時結算的費率一律算「還不知道」
    settled = np.floor(_seconds(funding_frame) / 60) * 60
    funding = _latest(settled, funding_frame["value"].to_numpy(), closed - 60, DAY)
    interest_frame = frames["open_interest"].filter(pl.col("value") > 0)
    interest = _latest(
        _seconds(interest_frame), np.log(interest_frame["value"].to_numpy()), closed - HOUR, MAX_AGE
    )
    taker = _taker(frames["candles"], opened, closed)
    columns = [taker, premium, _change(premium), funding, _change(interest)]
    return np.stack(columns, axis=1)


def relative(values: Floats, size: int) -> Floats:
    """和之前 `size` 根（不含這根）的平均與標準差比；之前的資料不到一半就是 nan。"""
    known = ~np.isnan(values)
    filled = np.where(known, values, 0.0)

    def total(items: Floats) -> Floats:
        sums = np.concatenate([np.zeros((1, items.shape[1])), np.cumsum(items, axis=0)])
        place = np.arange(len(items))
        result: Floats = sums[place] - sums[np.maximum(place - size, 0)]
        return result

    count = total(known.astype(np.float64))
    safe = np.maximum(count, 1.0)
    mean = total(filled) / safe
    spread = np.sqrt(np.maximum(total(filled**2) / safe - mean**2, 0.0))
    usable = known & (count >= size / 2) & (spread > 1e-12)
    return np.where(
        usable, np.clip((filled - mean) / np.where(usable, spread, 1.0), -LIMIT, LIMIT), np.nan
    )


def flow_values(bars: Sequence[Bar], frames: Frames) -> Floats:
    step = (bars[0].close_time - bars[0].open_time).total_seconds()
    return relative(raw_values(bars, frames), round(SCALE_DAYS * DAY / step))


def windows(values: Floats, rows: NDArray[np.int64], size: int) -> NDArray[np.float32]:
    """`rows` 每根收盤時往回看 `size` 根；沒有的填 0，並用最後兩欄標明有沒有。"""
    known = ~np.isnan(values)
    flags = known[:, [VALUES.index("premium"), VALUES.index("open_interest")]]
    table = np.hstack([np.where(known, values, 0.0), flags]).astype(np.float32)
    view = np.lib.stride_tricks.sliding_window_view(table, size, axis=0)
    result: NDArray[np.float32] = np.ascontiguousarray(view[rows - size + 1])
    return result


def totals(
    values: Floats, index: NDArray[np.int64], side: NDArray[np.int64]
) -> NDArray[np.float32]:
    """最近 4 根、24 根的平均，已經轉成預測的方向；全部都沒有就是 nan。"""
    known = ~np.isnan(values)
    zeros = np.zeros((1, values.shape[1]))
    sums = np.concatenate([zeros, np.cumsum(np.where(known, values, 0.0), axis=0)])
    counts = np.concatenate([zeros, np.cumsum(known, axis=0)])
    sign = np.where(side[:, None] > 0, 1.0, VALUE_SIGN)
    parts = []
    for size in TOTAL_BARS:
        first = np.maximum(index + 1 - size, 0)
        count = counts[index + 1] - counts[first]
        mean = (sums[index + 1] - sums[first]) / np.maximum(count, 1)
        parts.append(np.where(count > 0, mean * sign, np.nan))
    return np.hstack(parts).astype(np.float32)
