"""新的「成立」定義，以及有新資料（A）與沒有新資料（B）的兩份輸入。答案完全相同。"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from app.core.timeframes import Timeframe
from app.modules.pattern_net import checks
from app.modules.pattern_net.dataset import CHANNELS as CHART
from app.modules.pattern_net.dataset import Dataset, bar_context, bar_windows
from app.modules.pattern_net_all.dataset import Labelled, _number, _numbers, join
from app.modules.pattern_net_all.moments import MomentFinder
from app.modules.pattern_net_all.spec import KINDS, Kind
from app.modules.pattern_net_flow import flow
from app.modules.pattern_net_flow.spec import LOSS_COST, WIN_COST
from app.modules.pattern_study.hypotheses import PatternEvent
from app.modules.pattern_study.path import PricePath, average_true_range, resample
from app.modules.pattern_study.scoring import STUDY_FRAMES, Market, StudySettings
from app.modules.smc.types import Bar

type Floats = NDArray[np.float64]


class CostMarket(Market):
    """先往預期方向走 1 ATR 加成本是成立；先反向走 1 ATR，或同一根都碰到，是失敗。"""

    def __init__(
        self, bars: Sequence[Bar], path: PricePath, settings: StudySettings, cost: float
    ) -> None:
        super().__init__(bars, path, settings)
        self._cost = cost

    def outcome(self, index: int, side: int, depth: float | None) -> bool | None:
        if depth is not None:
            raise ValueError("只從收盤價起算")
        entry, unit, moment = self._closes[index], self._atr[index], self._times[index]
        window = slice(self._path.index_at(moment), self._path.index_at(moment + self._horizon))
        high, low = self._path.high[window], self._path.low[window]
        goal = unit + self._cost * entry
        good = high >= entry + goal if side > 0 else low <= entry - goal
        bad = low <= entry - unit if side > 0 else high >= entry + unit
        first_good = int(good.argmax()) if good.any() else None
        first_bad = int(bad.argmax()) if bad.any() else None
        if first_good is None:
            return None if first_bad is None else False
        return first_bad is None or first_good < first_bad


@dataclass(frozen=True, slots=True, eq=False)
class Pair:
    """`plain` 和 2.0.0 看到的一樣；`rich` 多了新資料。每一列是同一個時刻、同一個答案。"""

    rich: Labelled
    plain: Labelled
    unanswered: int


def build(
    base: Sequence[Bar],
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
    window: int,
    frames: flow.Frames,
    cost: float = WIN_COST,
) -> Pair:
    """一個商品的資料。"""
    bars = resample(base, timeframe)
    higher, days, block = STUDY_FRAMES[timeframe]
    settings = StudySettings(control_window_days=days, block_days=block)
    market = CostMarket(bars, PricePath.from_bars(base), settings, cost)
    allowed = market.candidates(start.timestamp(), end.timestamp())
    rows = allowed[(allowed >= window) & (average_true_range(bars)[allowed] > 0)]
    found = MomentFinder(bars).find(base if timeframe is Timeframe.H1 else None)
    scores = market.score([PatternEvent("", item.index, item.side) for item in found], rows)
    by_key = {(item.index, item.side): item for item in found}
    moments = [by_key[score.index, score.side] for score in scores]
    index = np.array([item.index for item in moments], dtype=np.int64)
    side = np.array([item.side for item in moments], dtype=np.int64)
    sweeps = [item for item in found if Kind.SWEEP in item.kinds]
    up, down = (
        np.array([_number(market.outcome(int(row), way, None)) for row in rows], np.float32)
        for way in (1, -1)
    )
    data = Dataset(
        windows=bar_windows(bars, rows, window),
        context=bar_context(bars, rows),
        up=up,
        down=down,
        time=np.array([bars[int(row)].close_time.timestamp() for row in rows]),
        event_row=np.searchsorted(rows, index),
        event_side=side,
        event_hit=np.array([item.hit for item in scores], dtype=np.float32),
        event_expected=np.array([item.expected for item in scores], dtype=np.float32),
        event_block=np.array([item.block for item in scores], dtype=np.int64),
        event_year=np.array([bars[i].close_time.astimezone(UTC).year for i in index]),
        event_features=_numbers(moments, bars, resample(base, higher), sweeps),
        horizon_seconds=settings.horizon_bars * timeframe.delta.total_seconds(),
    )
    plain = Labelled(data, np.array([[kind in m.kinds for kind in KINDS] for m in moments]))
    values = flow.flow_values(bars, frames)
    rich = replace(
        data,
        windows=np.concatenate([data.windows, flow.windows(values, rows, window)], axis=1),
        event_features=np.hstack([data.event_features, flow.totals(values, index, side)]),
    )
    usable = set(rows.tolist())
    asked = sum(item.index in usable for item in found)
    return Pair(replace(plain, data=rich), plain, asked - len(scores))


def join_pairs(parts: Sequence[Pair]) -> Pair:
    return Pair(
        join([part.rich for part in parts]),
        join([part.plain for part in parts]),
        sum(part.unanswered for part in parts),
    )


def net_r(data: Dataset) -> Floats:
    """每次扣成本後賺幾 R（1 R 是 1 ATR）：成立淨賺 1，失敗賠 1 再加停損的成本。"""
    share = np.exp(data.context[data.event_row, 0].astype(np.float64)) / 100
    result: Floats = np.where(data.event_hit > 0.5, 1.0, -1.0 - LOSS_COST / share)
    return result


class FakeLabels(StrEnum):
    COIN = "coin"
    """丟硬幣：都不能通過。"""
    CHART = "chart"
    """規律藏在 K 線裡：兩種模型都抓得到，不能說新資料有用。"""
    FLOW = "flow"
    """規律藏在主動買賣量裡：只有新版抓得到，要判定新資料有用。"""


def with_fake_labels(pair: Pair, kind: FakeLabels, seed: int) -> Pair:
    """兩份輸入換上同一組假答案；真正的答案不會留在回傳的資料裡。"""
    source = checks.FakeLabels.PLANTED if kind is FakeLabels.CHART else checks.FakeLabels.COIN
    data = pair.plain.data
    if kind is FakeLabels.FLOW:
        channel = len(CHART) + flow.CHANNELS.index("taker")
        moved = pair.rich.data.windows[:, channel, checks.PLANTED_BARS].sum(axis=1)
        chance = 0.5 + checks.PLANTED_SHIFT * np.sign(moved)
        up = (np.random.default_rng(seed).random(len(chance)) < chance).astype(np.float32)
        hit = np.where(data.event_side > 0, up[data.event_row], 1 - up[data.event_row])
        half = np.full(len(hit), 0.5, dtype=np.float32)
        fake = replace(data, up=up, down=1 - up, event_hit=hit, event_expected=half)
    else:
        fake = checks.with_fake_labels(data, source, seed)

    def copy(items: Labelled) -> Labelled:
        changed = replace(
            items.data,
            up=fake.up,
            down=fake.down,
            event_hit=fake.event_hit,
            event_expected=fake.event_expected,
        )
        return replace(items, data=changed)

    return replace(pair, rich=copy(pair.rich), plain=copy(pair.plain))
