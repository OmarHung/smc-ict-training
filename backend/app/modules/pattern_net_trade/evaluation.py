"""及格標準：高分的交易扣掉成本後有沒有剩、是不是模型分出來的、有沒有比簡單模型好。"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, fields
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from app.modules.pattern_net.evaluation import Gap, Scored, evaluate
from app.modules.pattern_net_trade.spec import PassRule
from app.modules.pattern_study.scoring import ROUNDS, Score, summarize

SEED = 7
type Floats = NDArray[np.float64]
type Mask = NDArray[np.bool_]


class Verdict(StrEnum):
    WORTH_FORWARD_TEST = "worth_forward_test"
    NOT_BETTER_THAN_SIMPLE = "not_better_than_simple"
    NO_EVIDENCE = "no_evidence"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True, eq=False)
class Results:
    """測試期的每一筆交易。`symbol` 是商品的編號；`net_high`／`simple_high` 是模型給高分的。"""

    year: NDArray[np.int64]
    block: NDArray[np.int64]
    symbol: NDArray[np.int64]
    side: NDArray[np.int64]
    net_r: Floats
    gross_r: Floats
    net: Floats
    simple: Floats
    net_high: Mask
    simple_high: Mask

    def pick(self, mask: Mask) -> "Results":
        return Results(**{item.name: getattr(self, item.name)[mask] for item in fields(self)})


@dataclass(frozen=True, slots=True)
class Average:
    """一群交易的平均淨 R 與 95% 區間（以時間區塊重抽）；區塊太少時沒有區間。"""

    count: int
    win_rate: float
    gross: float
    net: float
    low: float | None
    high: float | None


@dataclass(frozen=True, slots=True)
class Report:
    count: int
    high: Average | None
    everything: Average | None
    simple_high: Average | None
    high_minus_low: Gap | None
    """同一年之內比較，避免把年份誤認成模型的本事。"""
    over_simple: Gap | None
    high_by_year: Mapping[int, float | None]


def average(items: Results) -> Average | None:
    if not len(items.net_r):
        return None
    rows = zip(items.block, items.net_r, strict=True)
    found = summarize([Score("", int(block), float(value), 0.0) for block, value in rows], SEED)
    if found is None:
        return None
    return Average(
        count=found.count,
        win_rate=float((items.net_r > 0).mean()),
        gross=float(items.gross_r.mean()),
        net=found.difference,
        low=found.low,
        high=found.high,
    )


def _high_minus_low(items: Results) -> Gap | None:
    """沿用 `pattern_net` 的評分，只是把「有沒有命中」換成淨 R。"""
    scored = Scored(
        year=items.year,
        block=items.block,
        hit=items.net_r,
        expected=np.zeros(len(items.net_r)),
        net=items.net,
        simple=items.simple,
        net_high=items.net_high,
        simple_high=items.simple_high,
    )
    return evaluate(scored).net_gap


def _over_simple(items: Results) -> Gap | None:
    """神經網路高分交易的平均，減掉簡單模型高分交易的平均；兩邊用同一組重抽。"""
    _, block = np.unique(items.block, return_inverse=True)
    blocks = int(block.max()) + 1
    picks = np.random.default_rng(SEED).integers(0, blocks, (ROUNDS, blocks))

    def means(mask: Mask) -> Floats:
        totals = np.bincount(block, items.net_r * mask, blocks)
        counts = np.bincount(block, mask.astype(float), blocks)
        with np.errstate(invalid="ignore", divide="ignore"):
            samples = totals[picks].sum(axis=1) / counts[picks].sum(axis=1)
            return np.concatenate([[totals.sum() / counts.sum()], samples])

    samples = means(items.net_high) - means(items.simple_high)
    value, rest = float(samples[0]), samples[1:][np.isfinite(samples[1:])]
    if not math.isfinite(value) or not len(rest) or rest.std() == 0:
        return None
    low, high = (float(item) for item in np.percentile(rest, [2.5, 97.5]))
    return Gap(value, low, high, math.erfc(abs(value) / float(rest.std()) / math.sqrt(2)))


def _year_mean(items: Results, year: int) -> float | None:
    values = items.net_r[(items.year == year) & items.net_high]
    return float(values.mean()) if len(values) else None


def report_on(items: Results) -> Report:
    if not len(items.net_r):
        raise ValueError("測試期沒有任何交易")
    return Report(
        count=len(items.net_r),
        high=average(items.pick(items.net_high)),
        everything=average(items),
        simple_high=average(items.pick(items.simple_high)),
        high_minus_low=_high_minus_low(items),
        over_simple=_over_simple(items),
        high_by_year={int(year): _year_mean(items, int(year)) for year in np.unique(items.year)},
    )


def _is_better(gap: Gap | None, rule: PassRule) -> bool:
    return gap is not None and gap.value > 0 and gap.p_value < rule.significance


def checks(report: Report, rule: PassRule) -> dict[int, bool]:
    """四項標準各自有沒有符合。"""
    high = report.high
    positive_years = sum(item is not None and item > 0 for item in report.high_by_year.values())
    return {
        1: high is not None and high.low is not None and high.low > 0,
        2: _is_better(report.high_minus_low, rule),
        3: positive_years >= rule.min_positive_years,
        4: _is_better(report.over_simple, rule),
    }


def judge(report: Report, rule: PassRule) -> Verdict:
    passed = checks(report, rule)
    if report.high is None or report.high.count < rule.min_high_trades:
        return Verdict.INSUFFICIENT
    if not (passed[1] and passed[2] and passed[3]):
        return Verdict.NO_EVIDENCE
    return Verdict.WORTH_FORWARD_TEST if passed[4] else Verdict.NOT_BETTER_THAN_SIMPLE
