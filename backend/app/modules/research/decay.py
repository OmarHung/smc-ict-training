"""效果有沒有隨時間變小，以及變小的部分能不能由另一個特徵解釋。

只用來理解開發資料，不產生候選條件。所有斜率都以時間區塊重抽。
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from app.modules.pattern_study.scoring import MIN_BLOCKS, ROUNDS
from app.modules.research.observations import Observation

SEED = 7
DAYS_PER_YEAR = 365.25
LOG_FEATURES = frozenset({"atr_percent", "volume_ratio"})
"""以倍數來看的特徵：斜率是「每增加一倍」。"""

type Matrix = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class Slope:
    value: float
    low: float
    high: float
    p_value: float


def covariate(item: Observation, feature: str) -> float | None:
    value = item.values[feature]
    if value is None:
        return None
    if isinstance(value, str):
        raise ValueError(f"{feature} 不是數字或是非，不能算斜率")
    number = float(value)
    if feature not in LOG_FEATURES:
        return number
    return math.log2(number) if number > 0 else None


def complete(items: Sequence[Observation], features: Sequence[str]) -> list[Observation]:
    """每個特徵都有值的觀察：比較「有沒有考慮它」時，兩邊要用同一批。"""
    return [item for item in items if all(covariate(item, key) is not None for key in features)]


def _columns(items: Sequence[Observation], features: Sequence[str]) -> list[Matrix]:
    return [np.array([covariate(item, key) for item in items], dtype=float) for key in features]


def _fit(columns: Sequence[Matrix], edges: Matrix, blocks: Sequence[int]) -> Slope | None:
    """最小平方法裡第一欄的斜率。每個區塊先加總，重抽時只要把區塊的總和相加。"""
    design = np.column_stack(columns)
    _, block = np.unique(blocks, return_inverse=True)
    size, width = int(block.max()) + 1, design.shape[1]
    if size < MIN_BLOCKS or np.linalg.matrix_rank(design) < width:
        return None
    squares = np.zeros((size, width, width))
    products = np.zeros((size, width))
    np.add.at(squares, block, design[:, :, None] * design[:, None, :])
    np.add.at(products, block, design * edges[:, None])
    value = float(np.linalg.solve(squares.sum(axis=0), products.sum(axis=0))[0])
    picks = np.random.default_rng(SEED).integers(0, size, (ROUNDS, size))
    samples = np.array(
        [
            (np.linalg.pinv(squares[pick].sum(axis=0)) @ products[pick].sum(axis=0))[0]
            for pick in picks
        ]
    )
    error = float(samples.std())
    if error <= 0:
        return None
    low, high = (float(item) for item in np.percentile(samples, [2.5, 97.5]))
    return Slope(value, low, high, math.erfc(abs(value) / error / math.sqrt(2)))


def time_slope(
    items: Sequence[Observation], block_days: float, controls: Sequence[str] = ()
) -> Slope | None:
    """每過一年，效果改變多少；`controls` 是同時考慮的特徵。"""
    kept = complete(items, controls)
    if not kept:
        return None
    years = np.array([item.block for item in kept]) * block_days / DAYS_PER_YEAR
    columns = [years - years.mean(), np.ones(len(kept)), *_columns(kept, controls)]
    edges = np.array([item.edge for item in kept])
    return _fit(columns, edges, [item.block for item in kept])


def within_year_slope(groups: Sequence[Sequence[Observation]], feature: str) -> Slope | None:
    """同一個商品、同一年之內，特徵比較高時效果是不是比較好。

    特徵與時間一起變化時，跨年份比較分不出是誰的影響；減去各自的年平均就只剩同一年內的差異。
    """
    values: list[float] = []
    edges: list[float] = []
    blocks: list[int] = []
    for group in groups:
        kept = complete(group, [feature])
        for year in sorted({item.year for item in kept}):
            members = [item for item in kept if item.year == year]
            [column] = _columns(members, [feature])
            gains = np.array([item.edge for item in members])
            values.extend(column - column.mean())
            edges.extend(gains - gains.mean())
            blocks.extend(item.block for item in members)
    if not values:
        return None
    return _fit([np.array(values)], np.array(edges), blocks)
