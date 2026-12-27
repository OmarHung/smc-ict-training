"""每一種型態分開評分：分不分得出好壞、分數最高的兩成是不是「高機率」。"""

from collections.abc import Mapping
from dataclasses import dataclass, fields
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from app.core.timeframes import Timeframe
from app.modules.pattern_net.evaluation import SEED, Report, Scored, evaluate
from app.modules.pattern_net.folds import Split
from app.modules.pattern_net_all.dataset import Labelled
from app.modules.pattern_net_all.spec import KINDS, Kind, PassRule
from app.modules.pattern_study.scoring import Effect, Score, holm, summarize

type Mask = NDArray[np.bool_]
type Floats = NDArray[np.float64]
type Key = tuple[Timeframe, Kind]


class Verdict(StrEnum):
    HIGH_PROBABILITY = "high_probability"
    USEFUL = "useful"
    NO_EVIDENCE = "no_evidence"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True, eq=False)
class KindScores:
    """一種型態在測試期的結果；`*_top` 是分數最高的兩成（門檻由驗證期決定）。"""

    scored: Scored
    net_top: Mask
    simple_top: Mask


@dataclass(frozen=True, slots=True)
class KindReport:
    """`net_top`／`simple_top`：最高兩成的命中率（不是和隨機的差）與區間。"""

    report: Report
    net_top: Effect | None
    simple_top: Effect | None


@dataclass(frozen=True, slots=True)
class Judgement:
    verdict: Verdict
    adjusted_p: float | None
    checks: Mapping[int, bool]


def score_year(
    items: Labelled, split: Split, net: Floats, simple: Floats, rule: PassRule
) -> dict[Kind, KindScores]:
    """門檻用同一種型態在驗證期的分數；測試年開始之前就知道。"""
    data, result = items.data, {}
    for column, kind in enumerate(KINDS):
        test, valid = (part & items.kinds[:, column] for part in (split.test, split.validation))
        if not test.any() or not valid.any():
            continue

        def above(score: Floats, level: float, test: Mask = test, valid: Mask = valid) -> Mask:
            result: Mask = score[test] > np.quantile(score[valid], level)
            return result

        result[kind] = KindScores(
            scored=Scored(
                year=data.event_year[test],
                block=data.event_block[test],
                hit=data.event_hit[test].astype(np.float64),
                expected=data.event_expected[test].astype(np.float64),
                net=net[test],
                simple=simple[test],
                net_high=above(net, 0.5),
                simple_high=above(simple, 0.5),
            ),
            net_top=above(net, rule.top_quantile),
            simple_top=above(simple, rule.top_quantile),
        )
    return result


def join_years(years: list[dict[Kind, KindScores]]) -> dict[Kind, KindScores]:
    result = {}
    for kind in KINDS:
        parts = [year[kind] for year in years if kind in year]
        if not parts:
            continue
        names = [item.name for item in fields(Scored)]
        scored = {name: np.concatenate([getattr(p.scored, name) for p in parts]) for name in names}
        result[kind] = KindScores(
            scored=Scored(**scored),
            net_top=np.concatenate([part.net_top for part in parts]),
            simple_top=np.concatenate([part.simple_top for part in parts]),
        )
    return result


def _hit_rate(items: Scored, mask: Mask) -> Effect | None:
    """對照設為 0，所以「差」就是命中率本身。"""
    rows = zip(items.block[mask], items.hit[mask], strict=True)
    return summarize([Score("", int(block), float(hit), 0.0) for block, hit in rows], SEED)


def report_on(items: KindScores) -> KindReport:
    return KindReport(
        report=evaluate(items.scored),
        net_top=_hit_rate(items.scored, items.net_top),
        simple_top=_hit_rate(items.scored, items.simple_top),
    )


def _checks(item: KindReport, adjusted_p: float, rule: PassRule, even: float) -> dict[int, bool]:
    report, high, top = item.report, item.report.high_effect, item.net_top
    extra = report.net_over_simple
    years = sum(gap is not None and gap > 0 for gap in report.year_gaps.values())
    return {
        1: report.net_gap is not None
        and report.net_gap.value > 0
        and adjusted_p < rule.significance,
        2: high is not None and high.low is not None and high.low > 0,
        3: years >= rule.min_positive_years,
        4: extra is not None and extra.value > 0 and extra.p_value < rule.significance,
        5: top is not None
        and top.low is not None
        and top.hit_rate >= rule.min_hit_rate
        and top.low > even,
    }


def judge(
    reports: Mapping[Key, KindReport], judged: Mapping[Timeframe, tuple[Kind, ...]], rule: PassRule
) -> dict[Key, Judgement]:
    """事先選定的組別一起修正；其他的一律「樣本不足」，只列數字。"""
    chosen = [key for key in reports if key[1] in judged[key[0]]]
    gaps = {key: reports[key].report.net_gap for key in chosen}
    adjusted = holm({key: 1.0 if gap is None else gap.p_value for key, gap in gaps.items()})
    result = {}
    for key, item in reports.items():
        p_value = adjusted.get(key)
        passed = _checks(item, 1.0 if p_value is None else p_value, rule, rule.break_even[key[0]])
        if p_value is None or item.report.count < rule.min_test_events:
            verdict = Verdict.INSUFFICIENT
        elif not (passed[1] and passed[2] and passed[3]):
            verdict = Verdict.NO_EVIDENCE
        else:
            verdict = Verdict.HIGH_PROBABILITY if passed[5] else Verdict.USEFUL
        result[key] = Judgement(verdict, p_value, passed)
    return result
