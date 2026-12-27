"""把 K 線變成模型的輸入與答案。

輸入只讀取那根 K 線（含）以前的資料，價格都換成「離當下收盤幾個 ATR」，所以不同年份可以相比。
視窗以「預測向上」的方向儲存；預測向下時用 `mirror` 把走勢上下翻轉，模型只需要學一個方向。
"""

from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from typing import Any

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from numpy.typing import NDArray

from app.core.timeframes import Timeframe
from app.modules.pattern_study.path import PricePath, average_true_range, resample
from app.modules.pattern_study.scoring import STUDY_FRAMES, Market, StudySettings
from app.modules.research.catalog import FEATURES, FeatureKind, Pattern
from app.modules.research.conditions import FeatureValue
from app.modules.research.observations import SATURDAY, observe
from app.modules.smc.types import Bar

type Floats = NDArray[np.float32]
type Ints = NDArray[np.int64]

CHANNELS = ("change", "body", "upper", "lower", "position", "volume")
MIRROR_ORDER = [0, 1, 3, 2, 4, 5]
MIRROR_SIGN = (-1.0, -1.0, 1.0, 1.0, -1.0, 1.0)
CONTEXT = ("log_atr_percent", "hour_sin", "hour_cos", "is_weekend")
POSITION_SCALE = 10.0
HOURS_PER_DAY = 24


@dataclass(frozen=True, slots=True, eq=False)
class Dataset:
    """`windows`、`context`、`up`、`down`、`time` 每列是一根 K 線；`event_*` 每列是一次型態。

    `up`／`down`：從收盤起算，先往上／往下走 1 ATR 是 1，先往反方向是 0，期限內都沒到是 nan。
    """

    windows: Floats
    context: Floats
    up: Floats
    down: Floats
    time: NDArray[np.float64]
    event_row: Ints
    event_side: Ints
    event_hit: Floats
    event_expected: Floats
    event_block: Ints
    event_year: Ints
    event_features: Floats
    horizon_seconds: float


def mirror(windows: Any, sign: Any) -> Any:
    """上下翻轉；`sign` 是 `MIRROR_SIGN`，型別要和 `windows` 相同（numpy 或 torch）。"""
    return windows[:, MIRROR_ORDER] * sign[:, None]


def bar_windows(bars: Sequence[Bar], rows: Ints, size: int) -> Floats:
    """`rows` 每一根 K 線收盤時，往回看 `size` 根的樣子（預測向上的方向）。"""
    opened, high, low, close, volume = (
        np.array([getattr(bar, name) for bar in bars])
        for name in ("open", "high", "low", "close", "volume")
    )
    unit = average_true_range(bars)[rows][:, None]
    previous = np.concatenate([close[:1], close[:-1]])

    def view(values: NDArray[np.float64]) -> NDArray[np.float64]:
        return sliding_window_view(values, size)[rows - size + 1]

    volumes = view(volume)
    average = np.maximum(volumes.mean(axis=1, keepdims=True), np.finfo(np.float64).tiny)
    channels = [
        view(close - previous) / unit,
        view(close - opened) / unit,
        view(high - close) / unit,
        view(close - low) / unit,
        (view(close) - close[rows][:, None]) / unit / POSITION_SCALE,
        np.log1p(volumes / average),
    ]
    return np.stack(channels, axis=1).astype(np.float32)


def bar_context(bars: Sequence[Bar], rows: Ints) -> Floats:
    atr = average_true_range(bars)
    result = []
    for row in rows:
        bar = bars[int(row)]
        opened = bar.open_time.astimezone(UTC)
        angle = 2 * np.pi * opened.hour / HOURS_PER_DAY
        percent = 100 * atr[row] / bar.close
        weekend = float(opened.weekday() >= SATURDAY)
        result.append((np.log(percent), np.sin(angle), np.cos(angle), weekend))
    return np.array(result, dtype=np.float32).reshape(-1, len(CONTEXT))


def feature_row(values: dict[str, FeatureValue]) -> list[float]:
    """簡單模型用的特徵：Research Lab 清單的全部條件，選項展開成 0／1，缺值是 nan。"""
    row: list[float] = []
    for key, feature in FEATURES.items():
        value = values[key]
        if feature.kind is FeatureKind.CHOICE:
            row.extend(float(value == choice) for choice in feature.choices)
        else:
            row.append(np.nan if value is None else float(value))
    return row


def build(
    base: Sequence[Bar],
    timeframe: Timeframe,
    pattern: Pattern,
    start: datetime,
    end: datetime,
    window: int,
) -> Dataset:
    """一個商品的資料。型態的命中與隨機對照直接沿用 Research Lab 的評分。"""
    bars = resample(base, timeframe)
    settings = StudySettings(block_days=STUDY_FRAMES[timeframe][2])
    market = Market(bars, PricePath.from_bars(base), settings)
    allowed = market.candidates(start.timestamp(), end.timestamp())
    atr = average_true_range(bars)
    rows = allowed[(allowed >= window) & (atr[allowed] > 0)]
    known = set(rows.tolist())
    events = [item for item in observe(base, timeframe, pattern, start, end) if item.index in known]
    index = np.array([item.index for item in events], dtype=np.int64)
    return Dataset(
        windows=bar_windows(bars, rows, window),
        context=bar_context(bars, rows),
        up=_outcomes(market, rows, 1),
        down=_outcomes(market, rows, -1),
        time=np.array([bars[int(row)].close_time.timestamp() for row in rows]),
        event_row=np.searchsorted(rows, index),
        event_side=np.array([item.side for item in events], dtype=np.int64),
        event_hit=np.array([item.hit for item in events], dtype=np.float32),
        event_expected=np.array([item.expected for item in events], dtype=np.float32),
        event_block=np.array([item.block for item in events], dtype=np.int64),
        event_year=np.array([item.year for item in events], dtype=np.int64),
        event_features=np.array([feature_row(dict(item.values)) for item in events], np.float32),
        horizon_seconds=settings.horizon_bars * timeframe.delta.total_seconds(),
    )


def _outcomes(market: Market, rows: Ints, side: int) -> Floats:
    found = (market.outcome(int(row), side, None) for row in rows)
    return np.array([np.nan if item is None else float(item) for item in found], np.float32)


def combine(parts: Sequence[Dataset]) -> Dataset:
    """把幾個商品接在一起。"""
    offsets = np.cumsum([0, *(len(part.time) for part in parts[:-1])])
    values: dict[str, Any] = {
        field.name: np.concatenate([getattr(part, field.name) for part in parts])
        for field in fields(Dataset)
        if field.name not in ("event_row", "horizon_seconds")
    }
    shifted = [part.event_row + offset for part, offset in zip(parts, offsets, strict=True)]
    return Dataset(
        **values,
        event_row=np.concatenate(shifted),
        horizon_seconds=parts[0].horizon_seconds,
    )
