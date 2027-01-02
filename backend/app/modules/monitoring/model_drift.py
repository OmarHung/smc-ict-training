"""模型漂移：最近餵給模型的資料與模型的輸出，和訓練期相比有沒有明顯不同。

只比較分布，不看損益：輸入變了不代表模型一定失效，所以輸入與輸出分開判斷。
門檻由 `scripts/calibrate_model_drift.py` 只用訓練期的資料算出，存在 `model_drift_policy.json`；
說明見 `docs/concepts/MODEL_DRIFT.md`。
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from app.modules.monitoring.findings import Finding, Severity

type Floats = NDArray[np.float64]

MODEL = "model"
POLICY_VERSION = "1.0.0"
"""標準、分組方式或參考資料有任何改變都要遞增；不同版本的結果分開存。"""
MIN_SAMPLES = 100
"""最近的樣本不到這個數量就不判斷：樣本少時 PSI 本來就會偏高。"""
BINS = 5
SMOOTHING = 0.5
STALE_AFTER = timedelta(days=11)
"""每週一更新；再晚幾天還沒有新結果就提醒。"""


class DriftStatus(StrEnum):
    STABLE = "stable"
    """沒有明顯改變。"""
    DRIFTED = "drifted"
    """明顯和訓練期不同。"""
    INSUFFICIENT = "insufficient"
    NOT_CHECKED = "not_checked"
    """模型檔有問題，沒有計算。"""


@dataclass(frozen=True, slots=True)
class Reference:
    """一個欄位在訓練期的分布。`scale`：沒有漂移時，看一次的 PSI 有 99% 不會超過的值。"""

    edges: tuple[float, ...]
    counts: tuple[int, ...]
    scale: float
    low: float
    high: float


@dataclass(frozen=True, slots=True)
class Comparison:
    status: DriftStatus
    sample_count: int
    score: float | None
    """各欄位 PSI 除以自己的 `scale` 之後最大的一個；超過門檻就是漂移。"""
    psi: Mapping[str, float]


def bin_edges(values: Floats) -> tuple[float, ...]:
    """選項少的欄位一個值一組，其他依訓練期的分位數分成五組。只有一種值時沒有分界。"""
    unique = np.unique(values)
    if len(unique) <= BINS:
        return tuple(float(item) for item in (unique[1:] + unique[:-1]) / 2)
    quantiles = np.quantile(values, np.linspace(0, 1, BINS + 1)[1:-1])
    return tuple(float(item) for item in np.unique(quantiles))


def bin_counts(values: Floats, edges: Sequence[float]) -> NDArray[np.int64]:
    found = np.searchsorted(np.asarray(edges), values, side="right")
    return np.bincount(found, minlength=len(edges) + 1)


def psi(reference: NDArray[np.int64], recent: NDArray[np.int64]) -> Floats:
    """最後一軸是分組的次數。沒有樣本的組加上半筆，避免除以 0。"""
    size = reference.shape[-1]
    old = (reference + SMOOTHING) / (reference.sum(-1, keepdims=True) + SMOOTHING * size)
    new = (recent + SMOOTHING) / (recent.sum(-1, keepdims=True) + SMOOTHING * size)
    result: Floats = ((new - old) * np.log(new / old)).sum(-1)
    return result


def compare(
    references: Mapping[str, Reference], recent: Mapping[str, Floats], limit: float
) -> Comparison:
    """`recent`：每個欄位最近的值，每個欄位的長度相同；缺值不計入該欄位。"""
    count = min((len(recent[name]) for name in references), default=0)
    found = {
        name: float(psi(np.array(item.counts), bin_counts(_finite(recent[name]), item.edges)))
        for name, item in references.items()
        if item.edges and len(_finite(recent[name]))
    }
    if count < MIN_SAMPLES or not found:
        return Comparison(DriftStatus.INSUFFICIENT, count, None, found)
    score = max(value / references[name].scale for name, value in found.items())
    status = DriftStatus.DRIFTED if score > limit else DriftStatus.STABLE
    return Comparison(status, count, score, found)


def _finite(values: Floats) -> Floats:
    return values[np.isfinite(values)]


def missing_count(recent: Mapping[str, Floats]) -> int:
    """有任何欄位缺值的樣本數。"""
    columns = np.column_stack(list(recent.values()))
    return int((~np.isfinite(columns)).any(axis=1).sum())


def outside_count(references: Mapping[str, Reference], recent: Mapping[str, Floats]) -> int:
    """有任何欄位超出訓練期最大、最小值的樣本數。"""
    flags = [
        (recent[name] < item.low) | (recent[name] > item.high) for name, item in references.items()
    ]
    return int(np.any(flags, axis=0).sum())


def integrity_finding(key: str, name: str, problems: Sequence[str]) -> Finding:
    message = f"{name} 的模型或資料有問題：{'；'.join(problems)}"
    return Finding(
        "model_integrity", Severity.CRITICAL, MODEL, key, name, message, {"problems": [*problems]}
    )


def drift_finding(
    key: str, name: str, *, is_input: bool, score: float, limit: float, changed: Sequence[str]
) -> Finding:
    what = "最近的輸入" if is_input else "最近的分數"
    message = (
        f"{name}：{what}和訓練期明顯不同（{'、'.join(changed)}）。"
        "不代表模型已經失效，但訓練期的結果不一定還適用"
    )
    return Finding(
        "model_input_drift" if is_input else "model_output_drift",
        Severity.WARNING,
        MODEL,
        key,
        name,
        message,
        {"score": score, "limit": limit, "changed": [*changed]},
    )


def stale_finding(as_of: datetime, now: datetime) -> Finding | None:
    if now - as_of <= STALE_AFTER:
        return None
    message = (
        f"模型漂移從 {as_of:%Y-%m-%d} 之後沒有更新：請確認 Windows 排程有執行，"
        "或手動執行 `python -m scripts.check_model_drift`"
    )
    return Finding("model_drift_stale", Severity.WARNING, MODEL, "all", "模型漂移", message)


def retraining_finding(key: str, name: str, until: datetime) -> Finding:
    """使用中的模型很久沒有用新行情驗證過。"""
    message = (
        f"{name} 用的行情只到 {until:%Y-%m-%d}，可以用較新的行情重新訓練並比較。"
        "系統不會自動重新訓練，也不會自動更換模型"
    )
    return Finding("model_retraining_due", Severity.WARNING, MODEL, key, name, message)
