"""型態原理檢驗：路徑判斷、不偷看未來、對沒有效果與有效果的資料給出正確結論。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.core.timeframes import Timeframe
from app.modules.pattern_study.hypotheses import (
    DISPLACEMENT,
    HYPOTHESES,
    PatternEvent,
    find_events,
    trend_reader,
)
from app.modules.pattern_study.path import PricePath, average_true_range, resample
from app.modules.pattern_study.scoring import Market, Score, StudySettings, holm, summarize
from app.modules.smc.types import Bar, Direction

START = datetime(2024, 1, 1, tzinfo=UTC)
M15 = Timeframe.M15.delta


def bar(index: int, high: float, low: float, close: float | None = None) -> Bar:
    opened = START + index * M15
    middle = (high + low) / 2
    return Bar(opened, opened + M15, middle, high, low, middle if close is None else close, 1.0)


def random_walk(count: int, seed: int = 3) -> list[Bar]:
    rng = np.random.default_rng(seed)
    bars, price = [], 1000.0
    for index in range(count):
        steps = price + np.cumsum(rng.normal(0, 1, 8))
        opened = START + index * M15
        points = [price, *steps]
        bars.append(
            Bar(opened, opened + M15, price, max(points), min(points), float(steps[-1]), 1.0)
        )
        price = float(steps[-1])
    return bars


@pytest.fixture(scope="module")
def walk() -> list[Bar]:
    return random_walk(24_000)


# ---- 路徑 ----
def test_resample_merges_and_drops_incomplete_groups() -> None:
    bars = [bar(index, 10 + index, 5 - index) for index in range(8)]
    merged = resample([*bars[:4], *bars[5:]], Timeframe.H1)
    assert [(item.open_time, item.high, item.low) for item in merged] == [(START, 13, 2)]
    assert merged[0].close_time == START + timedelta(hours=1)
    assert resample([], Timeframe.H1) == []


def test_atr_needs_enough_bars_and_includes_the_current_one() -> None:
    bars = [bar(index, 11, 9) for index in range(14)]
    assert np.isnan(average_true_range(bars[:13])).all()
    assert average_true_range([*bars[:13], bar(13, 24, 9)])[13] == pytest.approx((13 * 2 + 15) / 14)


@pytest.mark.parametrize(
    ("ranges", "side", "touched", "expected"),
    [
        ([(100.5, 99.5), (101.2, 100)], 1, False, True),
        ([(100.5, 99.5), (101.2, 100)], -1, False, False),
        ([(100.5, 99.5), (101.2, 98.8)], 1, False, False),  # 同一根兩邊都到
        ([(101.2, 99.5), (100.5, 98.8)], 1, True, False),  # 觸價那一根的有利不算
        ([(101.2, 99.5), (100.5, 98.8)], 1, False, True),
        ([(100.5, 99.5), (100.5, 99.5)], 1, False, None),
    ],
)
def test_race(
    ranges: list[tuple[float, float]], side: int, touched: bool, expected: bool | None
) -> None:
    path = PricePath.from_bars([bar(index, *item) for index, item in enumerate(ranges)])
    assert path.race(0, 100.0, side, 1.0, 1e6, touched=touched) is expected


def test_race_and_touch_respect_the_time_limit() -> None:
    path = PricePath.from_bars([bar(0, 100.5, 99.5), bar(1, 100.5, 99.5), bar(2, 105, 95)])
    begin, limit = START.timestamp(), 2 * M15.total_seconds()
    assert path.race(0, 100.0, 1, 1.0, limit, touched=False) is None
    assert path.race(3, 100.0, 1, 1.0, limit, touched=False) is None
    assert path.touch(begin, 98.0, 1, limit) is None
    assert path.touch(begin, 98.0, 1, 2 * limit) == 2
    assert path.touch(begin, 104.0, -1, 2 * limit) == 2


# ---- 事件 ----
def test_events_do_not_depend_on_later_bars(walk: list[Bar]) -> None:
    bars = resample(walk, Timeframe.H1)
    higher = resample(walk, Timeframe.H4)
    cut = 1500
    moment = bars[cut - 1].close_time
    full = find_events(bars, trend_reader(higher))
    early = find_events(
        bars[:cut], trend_reader([item for item in higher if item.close_time <= moment])
    )
    assert set(early) == {event for event in full if event.index < cut}
    assert {event.hypothesis for event in full} == set(HYPOTHESES)


def test_trend_only_uses_closed_bars(walk: list[Bar]) -> None:
    higher = resample(walk, Timeframe.H4)
    read = trend_reader(higher)
    trends = [read(item.close_time) for item in higher]
    change = next(i for i in range(1, len(trends)) if trends[i - 1] and trends[i] != trends[i - 1])
    assert read(higher[change].close_time - timedelta(seconds=1)) is trends[change - 1]
    assert read(START) is None
    assert trends[change] in set(Direction)


# ---- 計分 ----
def market_of(walk: list[Bar]) -> tuple[Market, np.ndarray]:
    market = Market(resample(walk, Timeframe.H1), PricePath.from_bars(walk), StudySettings())
    return market, market.candidates(START.timestamp(), 1e12)


def test_no_effect_on_a_random_walk_but_a_planted_effect_is_found(walk: list[Bar]) -> None:
    market, allowed = market_of(walk)
    rng = np.random.default_rng(5)
    picks = [int(index) for index in rng.choice(allowed, 600)]
    chance = [PatternEvent("chance", index, int(rng.choice([-1, 1]))) for index in picks]
    known = [
        PatternEvent("known", index, 1 if market.outcome(index, 1, None) else -1)
        for index in picks[:300]
    ]
    nothing = summarize(market.score(chance, allowed))
    planted = summarize(market.score(known, allowed))
    assert nothing and nothing.low is not None and nothing.high is not None
    assert nothing.low < 0 < nothing.high
    assert planted and planted.p_value is not None
    assert planted.difference > 0.4
    assert planted.p_value < 0.001


def test_events_outside_the_period_are_not_scored(walk: list[Bar]) -> None:
    market, allowed = market_of(walk)
    outside = [PatternEvent("x", 0, 1), PatternEvent("x", int(allowed[-1]) + 1, 1)]
    assert market.score(outside, allowed) == []


def test_zone_depth_is_carried_over_to_the_controls(walk: list[Bar]) -> None:
    market, allowed = market_of(walk)
    bars = resample(walk, Timeframe.H1)
    index = int(allowed[100])
    unit = average_true_range(bars)[index]
    event = PatternEvent("zone", index, 1, bars[index].close - 0.5 * unit)
    assert market.depth(event) == pytest.approx(0.5)
    assert market.depth(replace(event, edge=None)) is None
    assert market.outcome(index, 1, 500.0) is None  # 價格回不到那麼遠


def test_summary_without_enough_blocks_has_no_interval() -> None:
    assert summarize([]) is None
    effect = summarize([Score(DISPLACEMENT, block, 1.0, 0.5) for block in range(3)])
    assert effect and effect.difference == 0.5
    assert (effect.low, effect.high, effect.p_value) == (None, None, None)


def test_holm_adjusts_in_order_and_never_exceeds_one() -> None:
    assert holm({"a": 0.01, "b": 0.04, "c": 0.03}) == pytest.approx(
        {"a": 0.03, "b": 0.06, "c": 0.06}
    )
    assert holm({"a": 0.9, "b": 0.8}) == {"a": 1.0, "b": 1.0}
