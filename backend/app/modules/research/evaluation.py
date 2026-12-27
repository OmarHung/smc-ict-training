"""依事先訂好的標準評分：一組條件有沒有用，以及在封存資料上還成不成立。

「有用」要同時做到兩件事：符合條件的比隨機時刻好，而且比「不符合條件的同一種型態」好。
只看第一件的話，任何條件套在本來就有效的型態上都會看起來有用。
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any

import numpy as np

from app.modules.pattern_study.scoring import (
    MIN_BLOCKS,
    ROUNDS,
    Effect,
    Score,
    holm,
    summarize,
)
from app.modules.research.catalog import Policy
from app.modules.research.conditions import Variant, matches_all
from app.modules.research.observations import Observation

SEED = 7


class Verdict(StrEnum):
    CANDIDATE = "candidate"
    REJECTED = "rejected"
    INSUFFICIENT = "insufficient"


class HoldoutVerdict(StrEnum):
    SUPPORTED = "supported"
    INCONCLUSIVE = "inconclusive"
    REFUTED = "refuted"


@dataclass(frozen=True, slots=True)
class Improvement:
    """符合條件的，比不符合條件的同一種型態好多少。"""

    difference: float
    low: float | None
    high: float | None
    p_value: float | None


@dataclass(frozen=True, slots=True)
class Measured:
    effect: Effect | None
    improvement: Improvement | None
    years: Mapping[int, tuple[int, float]]
    """每一年的筆數與平均差距。"""


def effect_of(items: Sequence[Observation]) -> Effect | None:
    """這些觀察比隨機時刻好多少，區間以時間區塊重抽。"""
    return summarize([Score("", item.block, item.hit, item.expected) for item in items], SEED)


def _compare(inside: Sequence[Observation], outside: Sequence[Observation]) -> Improvement | None:
    """兩群一起以時間區塊重抽：同一段行情會同時影響兩群。"""
    if not inside or not outside:
        return None
    items = [*inside, *outside]
    edges = np.array([item.edge for item in items])
    is_inside = np.arange(len(items)) < len(inside)
    difference = float(edges[is_inside].mean() - edges[~is_inside].mean())
    _, block = np.unique([item.block for item in items], return_inverse=True)
    size = int(block.max()) + 1
    sides = [
        (np.bincount(block[mask], edges[mask], size), np.bincount(block[mask], minlength=size))
        for mask in (is_inside, ~is_inside)
    ]
    if any((counts > 0).sum() < MIN_BLOCKS for _, counts in sides):
        return Improvement(difference, None, None, None)
    picks = np.random.default_rng(SEED).integers(0, size, (ROUNDS, size))
    with np.errstate(invalid="ignore", divide="ignore"):
        first, second = (
            totals[picks].sum(axis=1) / counts[picks].sum(axis=1) for totals, counts in sides
        )
    samples = (first - second)[np.isfinite(first - second)]
    error = float(samples.std())
    low, high = (float(value) for value in np.percentile(samples, [2.5, 97.5]))
    p_value = math.erfc(abs(difference) / error / math.sqrt(2)) if error > 0 else None
    return Improvement(difference, low, high, p_value)


def _by_year(items: Sequence[Observation]) -> dict[int, tuple[int, float]]:
    years: dict[int, list[float]] = {}
    for item in items:
        years.setdefault(item.year, []).append(item.edge)
    return {year: (len(edges), float(np.mean(edges))) for year, edges in sorted(years.items())}


def measure(observations: Sequence[Observation], variant: Variant) -> Measured:
    """當時資料不足以判斷條件的觀察，兩邊都不算。"""
    marked = [(item, matches_all(variant, item.values)) for item in observations]
    inside = [item for item, matched in marked if matched]
    outside = [item for item, matched in marked if matched is False]
    return Measured(
        effect=effect_of(inside),
        improvement=_compare(inside, outside) if variant else None,
        years=_by_year(inside),
    )


def _adjust(p_values: Sequence[float | None]) -> list[float | None]:
    """沒有 p 值的也算試過一次（當成 1）。"""
    adjusted = holm({index: 1.0 if p is None else p for index, p in enumerate(p_values)})
    return [None if p is None else adjusted[index] for index, p in enumerate(p_values)]


def _is_significant(value: float, adjusted: float | None, policy: Policy) -> bool:
    return value > 0 and adjusted is not None and adjusted < policy.significance


def _failures(
    item: Measured, edge_p: float | None, improvement_p: float | None, policy: Policy
) -> list[str]:
    """沒有達到的標準。"""
    failures = []
    if item.effect is None or not _is_significant(item.effect.difference, edge_p, policy):
        failures.append("edge")
    if item.improvement is not None and not _is_significant(
        item.improvement.difference, improvement_p, policy
    ):
        failures.append("improvement")
    counted = [edge for count, edge in item.years.values() if count >= policy.min_year_events]
    positive = sum(edge > 0 for edge in counted)
    if not counted or positive / len(counted) < policy.min_positive_year_share:
        failures.append("years")
    return failures


def _describe(item: Measured, edge_p: float | None, improvement_p: float | None) -> dict[str, Any]:
    return {
        "effect": None if item.effect is None else asdict(item.effect),
        "improvement": None if item.improvement is None else asdict(item.improvement),
        "years": [
            {"year": year, "count": count, "difference": edge}
            for year, (count, edge) in item.years.items()
        ],
        "adjusted_p": edge_p,
        "improvement_adjusted_p": improvement_p,
    }


def judge_development(items: Sequence[Measured], policy: Policy) -> list[dict[str, Any]]:
    """同一個實驗裡的每一組條件一起修正多重比較。"""
    edges = _adjust([item.effect.p_value if item.effect else None for item in items])
    improvements = _adjust(
        [item.improvement.p_value if item.improvement else None for item in items]
    )
    results = []
    for item, edge_p, improvement_p in zip(items, edges, improvements, strict=True):
        failures = _failures(item, edge_p, improvement_p, policy)
        verdict = Verdict.REJECTED if failures else Verdict.CANDIDATE
        if item.effect is None or item.effect.count < policy.min_events:
            verdict = Verdict.INSUFFICIENT
        results.append(
            {
                **_describe(item, edge_p, improvement_p),
                "verdict": verdict.value,
                "failures": failures,
            }
        )
    return results


def _holdout_verdict(item: Measured, edge_p: float | None, policy: Policy) -> HoldoutVerdict:
    if item.effect is None or item.effect.count < policy.min_holdout_events:
        return HoldoutVerdict.INCONCLUSIVE
    is_better = item.improvement is None or item.improvement.difference > 0
    if item.effect.difference <= 0 or not is_better:
        return HoldoutVerdict.REFUTED
    if _is_significant(item.effect.difference, edge_p, policy):
        return HoldoutVerdict.SUPPORTED
    return HoldoutVerdict.INCONCLUSIVE


def judge_holdout(items: Sequence[Measured], policy: Policy) -> list[dict[str, Any]]:
    """所有送驗的條件一起修正。封存資料比較短，所以「比不符合的好」只要求方向一致。"""
    edges = _adjust([item.effect.p_value if item.effect else None for item in items])
    improvements = _adjust(
        [item.improvement.p_value if item.improvement else None for item in items]
    )
    return [
        {
            **_describe(item, edge_p, improvement_p),
            "verdict": _holdout_verdict(item, edge_p, policy).value,
        }
        for item, edge_p, improvement_p in zip(items, edges, improvements, strict=True)
    ]
