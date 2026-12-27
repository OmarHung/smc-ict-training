"""及格標準：每一種型態是否分得出來，以及新資料有沒有用。"""

from collections.abc import Mapping
from dataclasses import dataclass, fields

import numpy as np
from numpy.typing import NDArray

from app.core.timeframes import Timeframe
from app.modules.pattern_net.evaluation import Report, Scored, evaluate
from app.modules.pattern_net_all import evaluation as earlier
from app.modules.pattern_net_all.evaluation import (
    Judgement,
    KindReport,
    KindScores,
    Verdict,
    report_on,
)
from app.modules.pattern_net_all.spec import JUDGED, Kind
from app.modules.pattern_net_flow.spec import PASS_RULE, RECENT_YEAR
from app.modules.pattern_study.scoring import holm

type Key = tuple[Timeframe, Kind]
type Floats = NDArray[np.float64]


@dataclass(frozen=True, slots=True, eq=False)
class KindResult:
    """一種型態的測試結果。`scores`：新版對簡單模型；`versus`：新版對沒有新資料的模型。"""

    scores: KindScores
    versus: Scored
    net_r: Floats


@dataclass(frozen=True, slots=True)
class FlowReport:
    kind: KindReport
    recent_gap: float | None
    """2025、2026 年合計的高分減低分（同一年之內比）。"""
    versus: Report
    high_net_r: float | None
    top_net_r: float | None


@dataclass(frozen=True, slots=True)
class Benefit:
    """新資料有沒有用：所有型態合在一起，新版對沒有新資料的模型。"""

    report: Report
    adjusted_p: float
    is_useful: bool


def _recent_gap(items: Scored) -> float | None:
    mask = items.year >= RECENT_YEAR
    if not mask.any():
        return None
    part = Scored(**{item.name: getattr(items, item.name)[mask] for item in fields(Scored)})
    gap = evaluate(part).net_gap
    return None if gap is None else gap.value


def _mean(values: Floats) -> float | None:
    return float(values.mean()) if len(values) else None


def report_flow(items: KindResult) -> FlowReport:
    return FlowReport(
        kind=report_on(items.scores),
        recent_gap=_recent_gap(items.scores.scored),
        versus=evaluate(items.versus),
        high_net_r=_mean(items.net_r[items.scores.scored.net_high]),
        top_net_r=_mean(items.net_r[items.scores.net_top]),
    )


def judge(reports: Mapping[Key, FlowReport]) -> dict[Key, Judgement]:
    """修正與前三項沿用 2.0.0；第 3 項多要求近兩年合計，第 4 項是「高機率」。"""
    base = earlier.judge({key: item.kind for key, item in reports.items()}, JUDGED, PASS_RULE)
    result = {}
    for key, item in base.items():
        recent = reports[key].recent_gap
        checks = {
            1: item.checks[1],
            2: item.checks[2],
            3: item.checks[3] and recent is not None and recent > 0,
            4: item.checks[5],
        }
        verdict = item.verdict
        if verdict is not Verdict.INSUFFICIENT:
            if not (checks[1] and checks[2] and checks[3]):
                verdict = Verdict.NO_EVIDENCE
            else:
                verdict = Verdict.HIGH_PROBABILITY if checks[4] else Verdict.USEFUL
        result[key] = Judgement(verdict, item.adjusted_p, checks)
    return result


def judge_benefit(pooled: Mapping[Timeframe, Scored]) -> dict[Timeframe, Benefit]:
    reports = {key: evaluate(items) for key, items in pooled.items()}
    gaps = {key: item.net_over_simple for key, item in reports.items()}
    adjusted = holm({key: 1.0 if gap is None else gap.p_value for key, gap in gaps.items()})
    result = {}
    for key, report in reports.items():
        gap = gaps[key]
        useful = gap is not None and gap.value > 0 and adjusted[key] < PASS_RULE.significance
        result[key] = Benefit(report, adjusted[key], useful)
    return result
