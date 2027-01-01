"""模型漂移的門檻：假設沒有漂移，每週看一次，三年內任何一次誤報的機率要夠低。

作法是把訓練期切成連續 13 週的區塊，隨機重組出「沒有漂移」的行情。區塊保留一季之內的
波動群聚，所以一般的行情輪替不會算成漂移。只使用訓練期的資料。
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from app.modules.monitoring.model_drift import MIN_SAMPLES, psi

type Counts = NDArray[np.int64]
type Draw = Callable[[np.random.Generator], tuple[Counts, Counts]]
"""回傳一次模擬的（參考的次數，每週的次數）：形狀是（組）與（週, 組）。"""

BLOCK_WEEKS = 13
LOOKS = 156
"""三年，每週一次。"""
SIMULATIONS = 4000
FALSE_ALARM = 0.05
SCALE_QUANTILE = 0.99
SEED = 1


@dataclass(frozen=True, slots=True)
class Calibration:
    scales: Mapping[str, float]
    limit: float


def sample_weeks(rng: np.random.Generator, available: int, needed: int) -> NDArray[np.int64]:
    """由連續 13 週的區塊接成 `needed` 週；區塊從任何一週開始，超過尾端就接回開頭。"""
    starts = rng.integers(available, size=-(-needed // BLOCK_WEEKS))
    weeks = (starts[:, None] + np.arange(BLOCK_WEEKS)) % available
    return weeks.ravel()[:needed]


def block_draw(weekly: Counts, window_weeks: int) -> Draw:
    """`weekly`：訓練期每一週、每一組的次數。參考與最近的資料分別重組，兩邊的誤差都算進去。"""

    def draw(rng: np.random.Generator) -> tuple[Counts, Counts]:
        available = len(weekly)
        reference = weekly[sample_weeks(rng, available, available)].sum(axis=0)
        return reference, weekly[sample_weeks(rng, available, window_weeks + LOOKS - 1)]

    return draw


def share_draw(events: Counts, reference_count: int, share: float, window_weeks: int) -> Draw:
    """只知道參考期有多少筆、放行比例是多少時：每筆獨立放行。`events` 是訓練期每週的筆數。"""

    def draw(rng: np.random.Generator) -> tuple[Counts, Counts]:
        passed = rng.binomial(reference_count, share)
        weeks = events[sample_weeks(rng, len(events), window_weeks + LOOKS - 1)]
        chosen = rng.binomial(weeks, share)
        return (
            np.array([reference_count - passed, passed]),
            np.stack([weeks - chosen, chosen], axis=1),
        )

    return draw


def _windows(weekly: Counts, window_weeks: int) -> Counts:
    total = np.cumsum(np.pad(weekly, ((1, 0), (0, 0))), axis=0)
    result: Counts = total[window_weeks:] - total[:-window_weeks]
    return result


def calibrate(
    draw: Draw,
    groups: Sequence[tuple[str, slice]],
    window_weeks: int,
    false_alarm: float,
    simulations: int = SIMULATIONS,
) -> Calibration:
    """`groups`：每個欄位在次數陣列裡的位置。樣本不到下限的那幾週不會判斷，模擬時也不算。"""
    rng = np.random.default_rng(SEED)
    values = np.full((simulations, LOOKS, len(groups)), np.nan)
    for index in range(simulations):
        reference, weekly = draw(rng)
        recent = _windows(weekly, window_weeks)
        enough = recent[:, groups[0][1]].sum(axis=1) >= MIN_SAMPLES
        for column, (_, part) in enumerate(groups):
            values[index, enough, column] = psi(reference[part], recent[enough][:, part])
    if np.isnan(values).all():
        raise ValueError("訓練期的樣本太少：模擬裡沒有任何一週達到下限")
    scales = np.nanquantile(values.reshape(-1, len(groups)), SCALE_QUANTILE, axis=0)
    worst = np.nan_to_num(values / scales, nan=0.0).max(axis=(1, 2))
    return Calibration(
        {name: float(scale) for (name, _), scale in zip(groups, scales, strict=True)},
        float(np.quantile(worst, 1 - false_alarm)),
    )
