"""把所有型態的時刻變成模型的輸入與答案。K 線的輸入與 1.0.0 相同，另外加上型態種類與數字。"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from app.core.timeframes import Timeframe
from app.modules.pattern_net import checks
from app.modules.pattern_net.dataset import (
    Dataset,
    bar_context,
    bar_windows,
    combine,
    feature_row,
)
from app.modules.pattern_net_all.moments import NUMBERS, Moment, MomentFinder
from app.modules.pattern_net_all.spec import KINDS, Kind
from app.modules.pattern_study.hypotheses import PatternEvent, trend_reader
from app.modules.pattern_study.path import PricePath, average_true_range, resample
from app.modules.pattern_study.scoring import STUDY_FRAMES, Market, StudySettings
from app.modules.research.observations import FeatureReader
from app.modules.smc.types import Bar

type Floats = NDArray[np.float32]
type Mask = NDArray[np.bool_]
TYPED_SHIFT = 0.15


@dataclass(frozen=True, slots=True, eq=False)
class Labelled:
    """`kinds` 每列是一次時刻、每欄是一種型態；`data.event_features` 是型態與背景的數字。"""

    data: Dataset
    kinds: Mask

    @property
    def simple_features(self) -> Floats:
        """簡單模型看到的：種類、有沒有值、數字；和神經網路的額外輸入相同。"""
        numbers = self.data.event_features
        return np.hstack([self.kinds, ~np.isnan(numbers), numbers]).astype(np.float32)


def _numbers(
    moments: Sequence[Moment], bars: Sequence[Bar], higher: Sequence[Bar], sweeps: Sequence[Moment]
) -> Floats:
    by_side = {side: [item.index for item in sweeps if item.side == side] for side in (1, -1)}
    reader = FeatureReader(bars, trend_reader(higher), by_side)
    rows = [
        [item.numbers.get(name, np.nan) for name in NUMBERS]
        + feature_row(reader.read(item.index, item.side))
        for item in moments
    ]
    return np.array(rows, dtype=np.float32)


def build(
    base: Sequence[Bar], timeframe: Timeframe, start: datetime, end: datetime, window: int
) -> Labelled:
    """一個商品的資料。"""
    bars = resample(base, timeframe)
    higher, days, block = STUDY_FRAMES[timeframe]
    settings = StudySettings(control_window_days=days, block_days=block)
    market = Market(bars, PricePath.from_bars(base), settings)
    allowed = market.candidates(start.timestamp(), end.timestamp())
    rows = allowed[(allowed >= window) & (average_true_range(bars)[allowed] > 0)]
    found = MomentFinder(bars).find(base if timeframe is Timeframe.H1 else None)
    asked = [PatternEvent("", item.index, item.side) for item in found]
    scores = market.score(asked, rows)
    by_key = {(item.index, item.side): item for item in found}
    moments = [by_key[score.index, score.side] for score in scores]
    index = np.array([item.index for item in moments], dtype=np.int64)
    sweeps = [item for item in found if Kind.SWEEP in item.kinds]
    outcomes = {
        side: np.array(
            [_number(market.outcome(int(row), side, None)) for row in rows], dtype=np.float32
        )
        for side in (1, -1)
    }
    data = Dataset(
        windows=bar_windows(bars, rows, window),
        context=bar_context(bars, rows),
        up=outcomes[1],
        down=outcomes[-1],
        time=np.array([bars[int(row)].close_time.timestamp() for row in rows]),
        event_row=np.searchsorted(rows, index),
        event_side=np.array([item.side for item in moments], dtype=np.int64),
        event_hit=np.array([item.hit for item in scores], dtype=np.float32),
        event_expected=np.array([item.expected for item in scores], dtype=np.float32),
        event_block=np.array([item.block for item in scores], dtype=np.int64),
        event_year=np.array([bars[i].close_time.astimezone(UTC).year for i in index]),
        event_features=_numbers(moments, bars, resample(base, higher), sweeps),
        horizon_seconds=settings.horizon_bars * timeframe.delta.total_seconds(),
    )
    return Labelled(data, np.array([[kind in m.kinds for kind in KINDS] for m in moments]))


def _number(value: bool | None) -> float:
    return np.nan if value is None else float(value)


def join(parts: Sequence[Labelled]) -> Labelled:
    return Labelled(
        combine([part.data for part in parts]), np.concatenate([part.kinds for part in parts])
    )


class FakeLabels(StrEnum):
    COIN = "coin"
    """丟硬幣：每一種都應該沒有證據。"""
    PLANTED = "planted"
    """和 1.0.0 相同，規律藏在 K 線圖形裡：所有型態都應該分得出高低。"""
    TYPED = "typed"
    """只有 FVG 有規律：回測淺的命中 65%、深的 35%。其他型態應該沒有證據。"""


def with_fake_labels(items: Labelled, kind: FakeLabels, seed: int) -> Labelled:
    """把所有答案換掉；真正的答案不會留在回傳的資料裡。"""
    if kind is not FakeLabels.TYPED:
        return replace(
            items, data=checks.with_fake_labels(items.data, checks.FakeLabels(kind), seed)
        )
    data = checks.with_fake_labels(items.data, checks.FakeLabels.COIN, seed)
    depth = data.event_features[:, NUMBERS.index("fvg_depth")]
    is_fvg = ~np.isnan(depth)
    shift = np.where(depth < np.nanmedian(depth), TYPED_SHIFT, -TYPED_SHIFT)
    drawn = np.random.default_rng(seed + 1).random(len(depth)) < 0.5 + shift
    hit = np.where(is_fvg, drawn, data.event_hit).astype(np.float32)
    return replace(items, data=replace(data, event_hit=hit))
