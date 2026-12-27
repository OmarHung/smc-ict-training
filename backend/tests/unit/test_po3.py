"""PO3 的偵測、評分與結論。"""

import math
from dataclasses import replace
from datetime import datetime, timedelta

import numpy as np
import pytest

from app.modules.pattern_study.hypotheses import DISPLACEMENT, find_events
from app.modules.pattern_study.po3 import (
    ZONE,
    Po3,
    displacement_sides,
    find_po3,
    in_window,
    local_times,
)
from app.modules.pattern_study.po3_scoring import (
    Market,
    Outcomes,
    Verdict,
    checks,
    judge,
    report_on,
)
from app.modules.smc.types import Bar
from tests.unit.test_pattern_net_trade import make_bars

QUARTER = timedelta(minutes=15)
FIRST = datetime(2024, 5, 1, tzinfo=ZONE)
DAYS = 26
DAY = FIRST + timedelta(days=24)
"""要檢查的那一天；前面都是安靜的日子，區間固定是 99～101。"""


def quiet() -> dict[datetime, Bar]:
    result = {}
    for number in range(96 * DAYS):
        opened = FIRST + number * QUARTER
        result[opened] = Bar(opened, opened + QUARTER, 100.0, 101.0, 99.0, 100.0, 1.0)
    return result


def at(hour: int, minute: int = 0) -> datetime:
    return DAY + timedelta(hours=hour, minutes=minute)


def detect(changes: dict[datetime, tuple[float, float, float, float]], flip: bool = False) -> list:
    bars = quiet()
    for opened, (o, h, low, c) in changes.items():
        bars[opened] = replace(bars[opened], open=o, high=h, low=low, close=c)
    items = list(bars.values())
    if flip:
        items = [
            replace(b, open=200 - b.open, high=200 - b.low, low=200 - b.high, close=200 - b.close)
            for b in items
        ]
    times = local_times(items)
    sides = displacement_sides(items)
    return [
        (items[e.index].open_time, e.side, e.target)
        for e in find_po3(items, times, sides)
        if times[e.index].day == DAY.date()
    ]


SWEEP = (100.0, 100.5, 98.0, 98.5)
BACK = (98.5, 99.8, 98.4, 99.5)
UP = (97.0, 101.0, 97.0, 100.9)
"""實體 3.9，ATR 約 2：是向上的 Displacement。"""


def test_the_whole_sequence_is_found_in_both_directions() -> None:
    day = {at(3): SWEEP, at(3, 15): BACK, at(4): UP}
    assert detect(day) == [(at(4), 1, 101.0)]
    assert detect(day, flip=True) == [(at(4), -1, 99.0)]


def test_reclaim_and_confirmation_can_be_the_same_bar() -> None:
    assert detect({at(3): SWEEP, at(3, 15): UP}) == [(at(3, 15), 1, 101.0)]


@pytest.mark.parametrize(
    "day",
    [
        {at(3): SWEEP, at(3, 15): BACK},  # 沒有 Displacement
        {at(4): (96.5, 101.0, 96.5, 100.9)},  # 一根就越過太深
        {at(1): SWEEP, at(3): SWEEP, at(3, 15): BACK, at(4): UP},  # 02:00 以前就突破
        {at(3): (100.0, 100.5, 96.9, 98.5), at(3, 15): BACK, at(4): UP},  # 太深
        {at(3): SWEEP, at(3, 15): (98.5, 101.5, 98.6, 99.5), at(4): UP},  # 另一端也被越過
        {at(3): (100.0, 101.5, 98.0, 100.0), at(4): UP},  # 同一根越過兩端
        {at(10): SWEEP, at(10, 15): BACK, at(10, 30): UP},  # 過了假突破的時段
        {at(3): SWEEP, at(3, 15): BACK, at(11): UP},  # 確認太晚
        {at(3): SWEEP, at(3, 15): BACK, at(4): (100.9, 101.0, 97.1, 97.2)},  # 反方向
    ],
)
def test_incomplete_sequences_are_not_po3(day: dict) -> None:
    assert detect(day) == []


def test_depth_is_only_checked_until_the_reclaim() -> None:
    again = (99.5, 99.6, 96.5, 97.0)
    assert detect({at(3): SWEEP, at(3, 15): BACK, at(3, 30): again, at(4): UP}) != []


def test_not_back_before_ten_is_not_po3() -> None:
    day = {at(9) + n * QUARTER: (98.5, 98.8, 98.0, 98.5) for n in range(5)}
    assert detect({**day, at(10, 15): UP}) == []


def test_a_wide_asian_session_is_not_a_consolidation() -> None:
    evening = DAY - timedelta(hours=2)
    wide = {evening: (100.0, 101.0, 97.5, 100.0)}
    day = {at(3): (100.0, 100.5, 97.0, 98.0), at(3, 15): UP}
    assert detect(day) != []
    assert detect({**wide, **day}) == []


def test_missing_asian_candles_skip_the_day() -> None:
    bars = quiet()
    for opened, row in {at(3): SWEEP, at(3, 15): UP}.items():
        bars[opened] = replace(bars[opened], open=row[0], high=row[1], low=row[2], close=row[3])
    del bars[DAY - timedelta(hours=1)]
    items = list(bars.values())
    assert find_po3(items, local_times(items), displacement_sides(items)) == []


def test_displacement_is_the_same_as_the_engine() -> None:
    bars = make_bars(5000)
    events = find_events(bars, lambda _: None)
    expected = {(e.index, e.side) for e in events if e.hypothesis == DISPLACEMENT}
    sides = displacement_sides(bars)
    assert {(int(i), int(sides[i])) for i in np.flatnonzero(sides)} == expected
    assert len(expected) > 50


@pytest.mark.leakage
def test_later_candles_do_not_change_what_was_found() -> None:
    bars = make_bars(96 * 300)

    def find(items: list[Bar]) -> list[Po3]:
        return find_po3(items, local_times(items), displacement_sides(items))

    full = find(bars)
    assert len(full) > 3
    for event in full[:3]:
        assert find(bars[: event.index + 1])[-1] == event


def test_window_uses_new_york_time() -> None:
    bars = make_bars(96)  # 2022-01-01 UTC，紐約比 UTC 晚 5 小時
    times = local_times(bars)
    hours = {bar.open_time.hour for bar, ok in zip(bars, in_window(times), strict=True) if ok}
    assert hours == set(range(7, 16))


def test_outcome_uses_the_hourly_range_and_24_hours() -> None:
    bars = [replace(b, open=100, high=101, low=99, close=100) for b in make_bars(96 * 4)]
    bars[200] = replace(bars[200], high=102.5)
    market = Market(bars)  # 1H ATR 是 2
    assert market.outcome(190, 1) == 1 and market.outcome(190, -1) == 0
    assert math.isnan(market.outcome(201, 1))
    assert market.outcome(200, 1) != 1  # 成立那一根本身不算
    assert market.outcome(200 - 96, 1) == 1 and math.isnan(market.outcome(200 - 97, 1))
    assert market.reaches(190, 1, 102.0) and not market.reaches(190, -1, 98.0)
    allowed = market.allowed(0)
    assert allowed[len(bars) - 97] and not allowed[len(bars) - 96] and not allowed[10]


def test_random_events_match_their_controls() -> None:
    bars = make_bars(96 * 200)
    market = Market(bars)
    pool = np.flatnonzero(market.allowed(0))
    chosen = np.random.default_rng(1).choice(pool, 1500)
    items = market.score([(int(i), 1) for i in chosen], pool, [2022] * len(bars)).answered
    assert abs((items.hit - items.expected).mean()) < 0.05


def outcomes(chance: float, count: int, seed: int) -> Outcomes:
    rng = np.random.default_rng(seed)
    position = np.arange(count)
    return Outcomes(
        hit=(rng.random(count) < chance).astype(float),
        expected=np.full(count, 0.5),
        block=position * 300 // count,
        year=2020 + position * 7 // count,
        side=np.where(position % 2, 1, -1),
    )


@pytest.mark.parametrize(
    ("chance", "other", "count", "expected"),
    [
        (0.75, 0.5, 400, Verdict.PASSED),
        (0.7, 0.7, 400, Verdict.ONLY_DISPLACEMENT),
        (0.5, 0.5, 400, Verdict.NO_EVIDENCE),
        (0.3, 0.5, 400, Verdict.NO_EVIDENCE),
        (0.9, 0.5, 90, Verdict.INSUFFICIENT),
    ],
)
def test_verdicts(chance: float, other: float, count: int, expected: Verdict) -> None:
    assert judge(report_on(outcomes(chance, count, 1), outcomes(other, 4000, 2))) is expected


def test_the_effect_must_still_exist_recently() -> None:
    items = outcomes(0.75, 700, 1)
    faded = replace(items, hit=np.where(items.year >= 2023, 0.0, 1.0))
    passed = checks(report_on(faded, outcomes(0.5, 4000, 2)))
    assert not passed[4] and not passed[5]


def test_unanswered_events_are_listed_but_not_scored() -> None:
    items = outcomes(0.75, 400, 1)
    missing = replace(items, hit=np.where(np.arange(400) < 50, np.nan, items.hit))
    report = report_on(missing, outcomes(0.5, 4000, 2))
    assert report.unanswered == 50
    assert report.effect is not None and report.effect.count == 350
