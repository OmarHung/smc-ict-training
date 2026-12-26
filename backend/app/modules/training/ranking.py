"""Setup 排序：用模型的分數挑 Setup，挑出來的有沒有比較好。

每個模型用自己的輸出當排序分數：分類模型是校準後的停利機率，Expected R 模型是預測的淨 R。
評估的方式是在測試集上取分數最高的一部分（預設 20%），看它們**實際**的淨 R：

- `lift`：挑出來的平均淨 R − 全部的平均淨 R。區間不包含 0 才算「挑得出比較好的」。
- `selected`：挑出來的平均淨 R 本身。區間的下限大於 0 才算「挑出來的是正期望值」。

兩個區間用同一組重抽：每一輪重抽整段測試集，再算「這一輪裡被挑中的樣本的平均」與
「這一輪全部樣本的平均」。這樣 `lift` 的區間不會因為淨 R 整體偏高或偏低而變寬或變窄。

兩者是不同的問題：模型可能挑得出「比較不差」的 Setup，但挑出來的仍然是負期望值。
門檻是用同一段資料的分數排序決定的，所以這是事後的描述，不是可以直接照做的交易規則。
"""

import math
from typing import Any

import numpy as np

from app.core.bootstrap import interval, resampled_means
from app.modules.training.metrics import spearman
from app.modules.training.samples import CLASSES, OutcomeClass

TOP_SHARE = 0.2
MIN_SELECTED = 20
"""挑出來的樣本少於這個數量時不評估：平均值的不確定性太大。"""
SL_INDEX = CLASSES.index(OutcomeClass.SL)


def confidence(probabilities: np.ndarray) -> np.ndarray:
    """模型對自己的答案有多確定：1 − 正規化的熵。三個類別機率相同時是 0，完全確定時是 1。"""
    clipped = np.clip(probabilities, 1e-12, 1.0)
    entropy = -(probabilities * np.log(clipped)).sum(axis=1)
    return np.clip(1.0 - entropy / math.log(probabilities.shape[1]), 0.0, 1.0)


def risk_score(probabilities: np.ndarray) -> np.ndarray:
    """風險分數：模型認為會先到停損的機率。"""
    return probabilities[:, SL_INDEX].copy()


def _positive(point: float, draws: np.ndarray, count: int) -> dict[str, Any]:
    result = interval(point, draws, count)
    return {**result, "is_positive": result["low"] > 0.0}


def selection_report(score: np.ndarray, realized_r: np.ndarray) -> dict[str, Any]:
    """依 `score` 取最高的 `TOP_SHARE`，回報它們實際的淨 R（樣本依時間排序）。"""
    count = len(score)
    selected_count = math.ceil(count * TOP_SHARE)
    report: dict[str, Any] = {
        "top_share": TOP_SHARE,
        "count": count,
        "mean_r": float(realized_r.mean()),
        "score_spearman": spearman(score, realized_r),
        "selected_count": selected_count,
        "selected": None,
        "lift": None,
        "note": None,
    }
    if selected_count < MIN_SELECTED:
        report["note"] = (
            f"挑出來的樣本只有 {selected_count} 筆（至少要 {MIN_SELECTED} 筆），沒有評估"
        )
        return report
    if np.ptp(score) == 0:
        report["note"] = "所有樣本的分數都相同，沒有辦法排序"
        return report
    # 分數相同時以時間較早的優先，結果才固定
    order = np.argsort(-score, kind="stable")[:selected_count]
    chosen = np.zeros(count, dtype=bool)
    chosen[order] = True
    picked = chosen.astype(np.float64)
    means = resampled_means(np.column_stack([realized_r * picked, picked, realized_r]))
    usable = means[:, 1] > 0  # 極少數的重抽完全沒有抽到被挑中的樣本
    selected = means[usable, 0] / means[usable, 1]
    selected_mean = float(realized_r[chosen].mean())
    report["selected"] = _positive(selected_mean, selected, count)
    report["lift"] = _positive(
        selected_mean - float(realized_r.mean()), selected - means[usable, 2], count
    )
    return report
