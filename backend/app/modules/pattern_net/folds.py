"""依時間往前切：訓練 → 驗證（測試年之前六個月）→ 測試（一整年）。

前一段最後一筆的答案，必須在下一段開始之前就已經揭曉，否則不使用。
"""

from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
from numpy.typing import NDArray

from app.modules.pattern_net.spec import VALIDATION_MONTHS

MONTHS_PER_YEAR = 12


@dataclass(frozen=True, slots=True, eq=False)
class Split:
    train: NDArray[np.bool_]
    validation: NDArray[np.bool_]
    test: NDArray[np.bool_]


def split_by_year(time: NDArray[np.float64], horizon_seconds: float, year: int) -> Split:
    """`time` 是每筆樣本的收盤時刻，答案最晚在 `horizon_seconds` 之後揭曉。"""
    month = MONTHS_PER_YEAR - VALIDATION_MONTHS + 1
    validation_start = datetime(year - 1, month, 1, tzinfo=UTC).timestamp()
    test_start = datetime(year, 1, 1, tzinfo=UTC).timestamp()
    test_end = datetime(year + 1, 1, 1, tzinfo=UTC).timestamp()
    answered = time + horizon_seconds
    return Split(
        train=answered < validation_start,
        validation=(time >= validation_start) & (answered < test_start),
        test=(time >= test_start) & (time < test_end),
    )
