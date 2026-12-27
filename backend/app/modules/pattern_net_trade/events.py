"""把每一次型態接上它的交易。

`pattern_net` 的資料會略過期限內沒有結果的型態，因為沒有答案可以學。實際進場時不會知道它沒有結果，
所以這裡把它們補回來：答案是 nan（訓練時不使用），交易照樣計算。
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime

import numpy as np

from app.modules.pattern_net import spec as net_spec
from app.modules.pattern_net.dataset import Dataset, build, feature_row
from app.modules.pattern_net_trade.spec import DISTANCE_ATR, HORIZON_BARS, TIMEFRAME
from app.modules.pattern_net_trade.trades import Candles, Exit, Fills
from app.modules.pattern_study.hypotheses import SWEEP, PatternEvent, find_events, trend_reader
from app.modules.pattern_study.path import average_true_range, resample
from app.modules.pattern_study.scoring import SECONDS_PER_DAY, STUDY_FRAMES
from app.modules.research.catalog import PATTERNS
from app.modules.research.observations import FeatureReader
from app.modules.smc.types import Bar


def build_events(
    base: Sequence[Bar], start: datetime, end: datetime, window: int = net_spec.NET.window
) -> tuple[Dataset, Fills]:
    """一個商品的資料與交易；兩者的型態順序相同。"""
    pattern = PATTERNS[net_spec.PATTERN]
    data = build(base, TIMEFRAME, pattern, start, end, window)
    bars = resample(base, TIMEFRAME)
    trend_at = trend_reader(resample(base, STUDY_FRAMES[TIMEFRAME][0]))
    events = find_events(bars, trend_at)
    row_of = {moment: row for row, moment in enumerate(data.time.tolist())}
    known = set(data.event_row.tolist())
    missing = [
        event
        for event in events
        if event.hypothesis == pattern.hypothesis
        and (row := row_of.get(bars[event.index].close_time.timestamp())) is not None
        and row not in known
    ]
    if missing:
        sweeps = {
            side: [e.index for e in events if e.hypothesis == SWEEP and e.side == side]
            for side in (1, -1)
        }
        reader = FeatureReader(bars, trend_at, sweeps)
        data = _add(data, bars, missing, reader)
    fills = _trade(data, bars, Candles.from_bars(base))
    _check(data, fills)
    return data, fills


def _add(
    data: Dataset, bars: Sequence[Bar], events: Sequence[PatternEvent], reader: FeatureReader
) -> Dataset:
    moments = np.array([bars[event.index].close_time.timestamp() for event in events])
    row = np.concatenate([data.event_row, np.searchsorted(data.time, moments)])
    order = np.argsort(row, kind="stable")
    block_seconds = STUDY_FRAMES[TIMEFRAME][2] * SECONDS_PER_DAY
    unknown = np.full(len(events), np.nan, dtype=np.float32)
    added = {
        "event_side": np.array([event.side for event in events], dtype=np.int64),
        "event_hit": unknown,
        "event_expected": unknown,
        "event_block": (moments // block_seconds).astype(np.int64),
        "event_year": np.array([datetime.fromtimestamp(item, UTC).year for item in moments]),
        "event_features": np.array(
            [feature_row(reader.read(event.index, event.side)) for event in events], np.float32
        ),
    }
    joined = {
        name: np.concatenate([getattr(data, name), values])[order] for name, values in added.items()
    }
    return replace(data, event_row=row[order], **joined)


def _trade(data: Dataset, bars: Sequence[Bar], candles: Candles) -> Fills:
    closed = np.array([bar.close_time.timestamp() for bar in bars])
    moments = data.time[data.event_row]
    index = np.searchsorted(closed, moments)
    unit = DISTANCE_ATR * average_true_range(bars)[index]
    entry = np.array([bars[int(item)].close for item in index])
    seconds = HORIZON_BARS * TIMEFRAME.delta.total_seconds()
    left = [
        candles.leave(float(moment), float(price), int(side), float(distance), seconds)
        for moment, price, side, distance in zip(moments, entry, data.event_side, unit, strict=True)
    ]
    return Fills(
        side=data.event_side,
        unit=unit,
        entry=entry,
        exit=np.array([price for _, price, _ in left], dtype=np.float64),
        reason=np.array([int(reason) for reason, _, _ in left], dtype=np.int64),
        opened_at=moments,
        closed_at=np.array([moment for _, _, moment in left], dtype=np.float64),
    )


def _check(data: Dataset, fills: Fills) -> None:
    """交易的結果必須與模型學的答案一致；不同代表兩邊的規則不一樣，不能繼續。"""
    expected = np.where(np.isnan(data.event_hit), int(Exit.TIMEOUT), 1 - data.event_hit)
    if not np.array_equal(expected, fills.reason):
        raise ValueError("交易的出場與型態的答案不一致，停止計算")
