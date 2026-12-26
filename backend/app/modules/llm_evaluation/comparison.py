"""幾份審查的交易面比較：同一組 Setup，成對地比。

每個 Setup 的價值是「核准就得到它的淨 R，不核准就是 0」。基準有兩個：全部照規則做，以及全部不做。
只看平均會被「剛好擋掉一筆大賠」騙到，所以每個差異都有信賴區間，而且樣本不夠時不下結論。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

import numpy as np

from app.core.bootstrap import interval, resampled_means

MIN_SETUPS = 30
MIN_DIFFERING = 10
"""兩邊做法不同的 Setup 至少要有幾個：其餘的 Setup 差異是 0，不提供任何資訊。"""


class Conclusion(StrEnum):
    BETTER = "better"
    WORSE = "worse"
    NO_CLEAR_DIFFERENCE = "no_clear_difference"
    INSUFFICIENT_DATA = "insufficient_data"
    NOT_EVIDENCE = "not_evidence"
    """離線 provider，或行情可能是模型訓練時看過的：數字只供檢查流程。"""


@dataclass(frozen=True, slots=True)
class ReviewedSetup:
    setup_id: str
    decided_at: datetime
    net_r: float
    approvals: tuple[bool, ...]
    """每一份審查有沒有核准，順序與比較的審查相同。"""


def _conclusion(count: int, differing: int, low: float, high: float) -> Conclusion:
    if count < MIN_SETUPS or differing < MIN_DIFFERING:
        return Conclusion.INSUFFICIENT_DATA
    if low > 0:
        return Conclusion.BETTER
    return Conclusion.WORSE if high < 0 else Conclusion.NO_CLEAR_DIFFERENCE


def _difference(
    values: np.ndarray, draws: np.ndarray, column: int, base: int | None, is_evidence: bool
) -> dict[str, Any]:
    """`base` 是 None 時與「全部不做」（0）比較。"""
    gap = values[:, column] - (values[:, base] if base is not None else 0.0)
    gap_draws = draws[:, column] - (draws[:, base] if base is not None else 0.0)
    count, differing = len(gap), int(np.count_nonzero(gap))
    found = interval(float(gap.mean()), gap_draws, count)
    conclusion = _conclusion(count, differing, found["low"], found["high"])
    return {
        **found,
        "differing_setups": differing,
        "conclusion": (conclusion if is_evidence else Conclusion.NOT_EVIDENCE).value,
    }


def compare_trading(setups: Sequence[ReviewedSetup], *, is_evidence: bool) -> dict[str, Any] | None:
    """沒有任何 Setup 可以比較時回傳 None。"""
    ordered = sorted(setups, key=lambda item: (item.decided_at, item.setup_id))
    if not ordered:
        return None
    net = np.array([item.net_r for item in ordered])
    approvals = np.array([item.approvals for item in ordered], dtype=bool)
    # 第 0 欄是「全部照規則做」，之後每一欄是一份審查
    values = np.column_stack([net, np.where(approvals, net[:, None], 0.0)])
    draws = resampled_means(values)
    reviews = [
        {
            "approved_count": int(approvals[:, column - 1].sum()),
            "vs_take_none": _difference(values, draws, column, None, is_evidence),
            "vs_take_all": _difference(values, draws, column, 0, is_evidence),
            "vs_first": (
                _difference(values, draws, column, 1, is_evidence) if column > 1 else None
            ),
        }
        for column in range(1, values.shape[1])
    ]
    return {
        "setup_count": len(ordered),
        "start": ordered[0].decided_at,
        "end": ordered[-1].decided_at,
        "take_all": interval(float(net.mean()), draws[:, 0], len(net)),
        "reviews": reviews,
    }
