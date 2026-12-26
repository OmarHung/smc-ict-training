"""區塊拔靴法（block bootstrap）：依時間排序的數值，平均值的信賴區間。

交易的結果在時間上不是獨立的（同一段行情裡的幾筆交易會一起賺或一起賠），所以重抽的單位是
連續的一段（區塊）而不是單一筆：逐筆重抽會把區間算得太窄。區塊是環狀的（尾端接回開頭）。

亂數種子是固定的：同一段資料永遠得到同一個區間，而且同一段資料上的不同模型 / 策略
用的是同一組重抽，比較才公平。訓練的評估與回測的績效共用這裡的函式。
"""

import math
from typing import Any

import numpy as np

BOOTSTRAP_ROUNDS = 2000
BOOTSTRAP_SEED = 20261226
"""拔靴法固定的亂數種子。同一段資料上的每個模型都用同一組重抽，比較才公平。"""
MAX_BOOTSTRAP_CELLS = 2_000_000
"""一次展開的「輪數 × 樣本數」上限；超過就分批，記憶體才不會隨樣本數成長。"""
CONFIDENCE_LEVEL = 0.95


def block_length(count: int) -> int:
    """區塊長度：樣本數的立方根（無條件進位），而且一定比樣本數短。

    區塊和樣本一樣長的話（只有 2 筆時），每一輪都會抽到全部的樣本，算出來的區間寬度是 0，
    看起來像是「非常確定」——實際上是完全沒有重抽。
    """
    return max(1, min(math.ceil(count ** (1.0 / 3.0)), count - 1))


def resampled_means(columns: np.ndarray) -> np.ndarray:
    """環狀的區塊拔靴法：每一輪重抽之後各欄的平均（形狀：輪數 × 欄數）。

    `columns` 的列依時間排序。同一輪裡每一欄用的是同一組重抽的樣本，
    所以可以拿各欄的平均再算比值或差。各輪分批展開，記憶體不隨樣本數成長。
    """
    count = len(columns)
    length = block_length(count)
    blocks = math.ceil(count / length)
    starts = np.random.default_rng(BOOTSTRAP_SEED).integers(
        0, count, size=(BOOTSTRAP_ROUNDS, blocks)
    )
    offsets = np.arange(length)
    batch = max(1, MAX_BOOTSTRAP_CELLS // count)
    means = np.empty((BOOTSTRAP_ROUNDS, columns.shape[1]), dtype=np.float64)
    for first in range(0, BOOTSTRAP_ROUNDS, batch):
        chosen = starts[first : first + batch]
        index = ((chosen[:, :, None] + offsets) % count).reshape(len(chosen), -1)[:, :count]
        means[first : first + batch] = columns[index].mean(axis=1)
    return means


def interval(point: float, draws: np.ndarray, count: int) -> dict[str, Any]:
    """點估計與各輪重抽的結果 → 信賴區間。"""
    tail = (1.0 - CONFIDENCE_LEVEL) / 2.0
    return {
        "mean": float(point),
        "low": float(np.quantile(draws, tail)),
        "high": float(np.quantile(draws, 1.0 - tail)),
        "confidence_level": CONFIDENCE_LEVEL,
        "block_length": block_length(count),
        "rounds": BOOTSTRAP_ROUNDS,
    }


def bootstrap_mean(values: np.ndarray) -> dict[str, Any]:
    """`values`（依時間排序）平均值的信賴區間。"""
    draws = resampled_means(values[:, None])[:, 0]
    return interval(float(values.mean()), draws, len(values))
