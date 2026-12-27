"""PO3 準不準：和同時段的隨機時刻比，也和不是 PO3 的 Displacement 比。標準見 `PO3_STUDY.md`。"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from app.core.timeframes import Timeframe
from app.modules.pattern_study.path import PricePath, average_true_range, resample
from app.modules.pattern_study.scoring import ROUNDS, SECONDS_PER_DAY, Effect, Score, summarize
from app.modules.smc.types import Bar

HORIZON_SECONDS = SECONDS_PER_DAY
CONTROLS = 20
CONTROL_WINDOW_SECONDS = 30 * SECONDS_PER_DAY
BLOCK_SECONDS = 7 * SECONDS_PER_DAY
SEED = 7
SIGNIFICANCE = 0.05
MIN_EVENTS = 100
MIN_POSITIVE_YEARS = 5
RECENT_YEAR = 2023
type Floats = NDArray[np.float64]


class Verdict(StrEnum):
    PASSED = "passed"
    ONLY_DISPLACEMENT = "only_displacement"
    NO_EVIDENCE = "no_evidence"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True, eq=False)
class Outcomes:
    """每列一次事件；`hit` 是 nan 代表期限內兩邊都沒有到。"""

    hit: Floats
    expected: Floats
    block: NDArray[np.int64]
    year: NDArray[np.int64]
    side: NDArray[np.int64]

    def pick(self, mask: NDArray[np.bool_]) -> "Outcomes":
        return Outcomes(**{item.name: getattr(self, item.name)[mask] for item in fields(self)})

    @property
    def answered(self) -> "Outcomes":
        return self.pick(~np.isnan(self.hit) & ~np.isnan(self.expected))

    @classmethod
    def join(cls, parts: Sequence["Outcomes"]) -> "Outcomes":
        names = [item.name for item in fields(cls)]
        return cls(**{name: np.concatenate([getattr(p, name) for p in parts]) for name in names})


@dataclass(frozen=True, slots=True)
class Gap:
    value: float
    low: float
    high: float
    p_value: float


@dataclass(frozen=True, slots=True)
class Report:
    unanswered: int
    effect: Effect | None
    others: Effect | None
    over_others: Gap | None
    by_year: Mapping[int, float]
    recent: float | None


class Market:
    """一個商品：從任意一根 15 分鐘 K 線收盤起算，先到哪一邊。"""

    def __init__(self, bars: Sequence[Bar]) -> None:
        hours = resample(bars, Timeframe.H1)
        closed = np.array([bar.close_time.timestamp() for bar in hours])
        self.moments = np.array([bar.close_time.timestamp() for bar in bars])
        self._close = np.array([bar.close for bar in bars])
        self._path = PricePath.from_bars(bars)
        latest = np.searchsorted(closed, self.moments, side="right") - 1
        self._unit = np.where(latest >= 0, average_true_range(hours)[latest], np.nan)

    def allowed(self, start: float) -> NDArray[np.bool_]:
        """資料裡有完整期限，而且已經有 1H ATR 的 K 線。"""
        has_room = self.moments + HORIZON_SECONDS <= self.moments[-1]
        result: NDArray[np.bool_] = (self.moments >= start) & has_room & (self._unit > 0)
        return result

    def outcome(self, index: int, side: int) -> float:
        first = self._path.index_at(self.moments[index])
        entry, unit = self._close[index], self._unit[index]
        found = self._path.race(first, entry, side, unit, HORIZON_SECONDS, touched=False)
        return math.nan if found is None else float(found)

    def reaches(self, index: int, side: int, target: float) -> bool:
        first = self._path.index_at(self.moments[index])
        window = slice(first, self._path.index_at(self.moments[index] + HORIZON_SECONDS))
        if side > 0:
            return bool((self._path.high[window] >= target).any())
        return bool((self._path.low[window] <= target).any())

    def score(
        self, events: Sequence[tuple[int, int]], pool: NDArray[np.int64], years: Sequence[int]
    ) -> Outcomes:
        """`events` 是（第幾根、方向）；`pool` 是可以當隨機對照的 K 線；`years` 是每根的年份。"""
        rng = np.random.default_rng(SEED)
        times = self.moments[pool]
        expected = []
        for index, side in events:
            moment = self.moments[index]
            limits = [moment - CONTROL_WINDOW_SECONDS, moment + CONTROL_WINDOW_SECONDS]
            first, last = np.searchsorted(times, limits)
            picks = rng.choice(pool[first:last], CONTROLS)
            known = [self.outcome(int(pick), side) for pick in picks]
            known = [value for value in known if not math.isnan(value)]
            expected.append(float(np.mean(known)) if known else math.nan)
        index = np.array([item for item, _ in events], dtype=np.int64)
        return Outcomes(
            hit=np.array([self.outcome(item, side) for item, side in events], dtype=np.float64),
            expected=np.array(expected, dtype=np.float64),
            block=(self.moments[index] // BLOCK_SECONDS).astype(np.int64),
            year=np.array([years[item] for item in index], dtype=np.int64),
            side=np.array([side for _, side in events], dtype=np.int64),
        )


def effect_of(items: Outcomes) -> Effect | None:
    rows = zip(items.block, items.hit, items.expected, strict=True)
    return summarize([Score("", int(b), float(h), float(e)) for b, h, e in rows], SEED)


def _over(items: Outcomes, others: Outcomes) -> Gap | None:
    """兩群「比隨機多出的幅度」的差；兩群用同一組重抽的時間區塊。"""
    if not len(items.hit) or not len(others.hit):
        return None
    _, block = np.unique(np.concatenate([items.block, others.block]), return_inverse=True)
    blocks = int(block.max()) + 1
    picks = np.random.default_rng(SEED).integers(0, blocks, (ROUNDS, blocks))

    def means(group: Outcomes, where: NDArray[np.int64]) -> Floats:
        totals = np.bincount(where, group.hit - group.expected, blocks)
        counts = np.bincount(where, minlength=blocks)
        with np.errstate(invalid="ignore", divide="ignore"):
            samples = totals[picks].sum(axis=1) / counts[picks].sum(axis=1)
        return np.concatenate([[totals.sum() / counts.sum()], samples])

    size = len(items.hit)
    samples = means(items, block[:size]) - means(others, block[size:])
    rest = samples[1:][np.isfinite(samples[1:])]
    if not len(rest) or rest.std() == 0:
        return None
    low, high = (float(item) for item in np.percentile(rest, [2.5, 97.5]))
    value = float(samples[0])
    return Gap(value, low, high, math.erfc(abs(value) / float(rest.std()) / math.sqrt(2)))


def report_on(items: Outcomes, others: Outcomes) -> Report:
    known, rest = items.answered, others.answered
    edge = known.hit - known.expected
    recent = edge[known.year >= RECENT_YEAR]
    return Report(
        unanswered=len(items.hit) - len(known.hit),
        effect=effect_of(known),
        others=effect_of(rest),
        over_others=_over(known, rest),
        by_year={int(y): float(edge[known.year == y].mean()) for y in np.unique(known.year)},
        recent=float(recent.mean()) if len(recent) else None,
    )


def checks(report: Report) -> dict[int, bool]:
    effect, gap = report.effect, report.over_others
    return {
        1: effect is not None and effect.count >= MIN_EVENTS,
        2: effect is not None
        and effect.difference > 0
        and effect.p_value is not None
        and effect.p_value < SIGNIFICANCE,
        3: gap is not None and gap.value > 0 and gap.p_value < SIGNIFICANCE,
        4: sum(value > 0 for value in report.by_year.values()) >= MIN_POSITIVE_YEARS,
        5: report.recent is not None and report.recent > 0,
    }


def judge(report: Report) -> Verdict:
    passed = checks(report)
    if not passed[1]:
        return Verdict.INSUFFICIENT
    if all(passed.values()):
        return Verdict.PASSED
    if passed[2] and not passed[3]:
        return Verdict.ONLY_DISPLACEMENT
    return Verdict.NO_EVIDENCE
