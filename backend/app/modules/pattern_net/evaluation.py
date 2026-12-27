"""及格標準：模型給高分的型態，有沒有真的比低分的準；以及有沒有比簡單模型更會分。

所有比較都在同一年之內進行：型態的效果逐年變小，跨年比較會把「年份」誤認成模型的本事。
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from app.modules.pattern_net.spec import PassRule
from app.modules.pattern_study.scoring import ROUNDS, Effect, Score, holm, summarize

SEED = 7
type Floats = NDArray[np.float64]


class Verdict(StrEnum):
    CANDIDATE = "candidate"
    SIMPLE_IS_ENOUGH = "simple_is_enough"
    NO_EVIDENCE = "no_evidence"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True, eq=False)
class Scored:
    """測試期的每一次型態。`net_high`／`simple_high`：分數高於驗證期的中位數。"""

    year: NDArray[np.int64]
    block: NDArray[np.int64]
    hit: Floats
    expected: Floats
    net: Floats
    simple: Floats
    net_high: NDArray[np.bool_]
    simple_high: NDArray[np.bool_]


@dataclass(frozen=True, slots=True)
class Gap:
    value: float
    low: float
    high: float
    p_value: float


@dataclass(frozen=True, slots=True)
class Report:
    count: int
    high_share: float
    net_gap: Gap | None
    simple_gap: Gap | None
    net_over_simple: Gap | None
    high_effect: Effect | None
    all_effect: Effect | None
    year_gaps: Mapping[int, float | None]
    net_auc: float | None
    simple_auc: float | None


def _within_year(values: Floats, year: NDArray[np.int64]) -> Floats:
    _, group = np.unique(year, return_inverse=True)
    return values - (np.bincount(group, values) / np.bincount(group))[group]


def _gap_samples(items: Scored, is_high: NDArray[np.bool_], picks: NDArray[np.int64]) -> Floats:
    """第一個是實際值，其餘是以時間區塊重抽的值；同年之內高分減低分的加權平均。"""
    high = _within_year(is_high.astype(float), items.year)
    edge = _within_year(items.hit - items.expected, items.year)
    _, block = np.unique(items.block, return_inverse=True)
    top, bottom = np.bincount(block, high * edge), np.bincount(block, high * high)
    with np.errstate(invalid="ignore", divide="ignore"):
        samples = top[picks].sum(axis=1) / bottom[picks].sum(axis=1)
        return np.concatenate([[top.sum() / bottom.sum()], samples])


def _gap(samples: Floats) -> Gap | None:
    value, rest = float(samples[0]), samples[1:][np.isfinite(samples[1:])]
    if not math.isfinite(value) or not len(rest) or rest.std() == 0:
        return None
    low, high = (float(item) for item in np.percentile(rest, [2.5, 97.5]))
    return Gap(value, low, high, math.erfc(abs(value) / float(rest.std()) / math.sqrt(2)))


def auc(hit: Floats, score: Floats) -> float | None:
    """隨機挑一次命中與一次沒命中，命中的分數比較高的機率；0.5 等於亂猜。"""
    positive, negative = score[hit > 0.5], np.sort(score[hit <= 0.5])
    if not len(positive) or not len(negative):
        return None
    below = np.searchsorted(negative, positive, "left")
    ties = np.searchsorted(negative, positive, "right") - below
    return float((below + ties / 2).mean() / len(negative))


def _effect(items: Scored, mask: NDArray[np.bool_]) -> Effect | None:
    rows = zip(items.block[mask], items.hit[mask], items.expected[mask], strict=True)
    return summarize([Score("", int(b), float(h), float(e)) for b, h, e in rows], SEED)


def _year_gap(items: Scored, year: int) -> float | None:
    inside = items.year == year
    edge = items.hit - items.expected
    high, low = edge[inside & items.net_high], edge[inside & ~items.net_high]
    return float(high.mean() - low.mean()) if len(high) and len(low) else None


def evaluate(items: Scored) -> Report:
    blocks = len(np.unique(items.block))
    picks = np.random.default_rng(SEED).integers(0, max(blocks, 1), (ROUNDS, blocks))
    net = _gap_samples(items, items.net_high, picks)
    simple = _gap_samples(items, items.simple_high, picks)
    return Report(
        count=len(items.hit),
        high_share=float(items.net_high.mean()),
        net_gap=_gap(net),
        simple_gap=_gap(simple),
        net_over_simple=_gap(net - simple),
        high_effect=_effect(items, items.net_high),
        all_effect=_effect(items, np.ones(len(items.hit), dtype=bool)),
        year_gaps={int(year): _year_gap(items, int(year)) for year in np.unique(items.year)},
        net_auc=auc(items.hit, items.net),
        simple_auc=auc(items.hit, items.simple),
    )


def _is_useful(report: Report, adjusted_p: float, rule: PassRule) -> bool:
    """標準 1～3：分得出高低、高分的比隨機好、不是只有一兩年有效。"""
    effect = report.high_effect
    positive_years = sum(gap is not None and gap > 0 for gap in report.year_gaps.values())
    return (
        report.net_gap is not None
        and report.net_gap.value > 0
        and adjusted_p < rule.significance
        and effect is not None
        and effect.low is not None
        and effect.low > 0
        and positive_years >= rule.min_positive_years
    )


def judge(reports: Sequence[Report], rule: PassRule) -> list[tuple[Verdict, float]]:
    """每個時間框架的結論與修正後的 p 值；一起修正，因為試了不只一個。"""
    p_values = {i: item.net_gap.p_value if item.net_gap else 1.0 for i, item in enumerate(reports)}
    adjusted = holm(p_values)
    result = []
    for index, report in enumerate(reports):
        extra = report.net_over_simple
        if report.count < rule.min_test_events:
            verdict = Verdict.INSUFFICIENT
        elif not _is_useful(report, adjusted[index], rule):
            verdict = Verdict.NO_EVIDENCE
        elif extra is not None and extra.value > 0 and extra.p_value < rule.significance:
            verdict = Verdict.CANDIDATE
        else:
            verdict = Verdict.SIMPLE_IS_ENOUGH
        result.append((verdict, adjusted[index]))
    return result
