"""訓練設定的載入：把呼叫端傳入的 JSON（或先前儲存的設定）轉成 `TrainingSpec`。

輸入來自系統外部，所以一律嚴格檢查：不認得的欄位、型別不對、數值不合規則都直接拒絕，
不會默默忽略或改用預設值，型別之間也不互相轉換（`"42"`、`true` 都不是整數）。

沒有給 `calibration` 時，分類預設使用 sigmoid 校準、迴歸沒有校準。
"""

from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from app.modules.smc.config_io import reject_malformed
from app.modules.training.spec import (
    DEFAULT_SEED,
    TRAINING_VERSION,
    Algorithm,
    CalibrationMethod,
    ClassWeight,
    TrainingSpec,
    TrainingTask,
)

_REQUIRED = ("task", "algorithm")
_KNOWN = (
    *_REQUIRED,
    "params",
    "calibration",
    "class_weight",
    "use_sample_weight",
    "seed",
    "training_version",
)
_NAME_LIMIT = 64


def _check_shape(data: Mapping[str, Any]) -> None:
    unknown = sorted(str(key) for key in data if key not in _KNOWN)
    if unknown:
        raise ValueError(f"未知的欄位：{', '.join(unknown)[:200]}")
    missing = [key for key in _REQUIRED if key not in data]
    if missing:
        raise ValueError(f"缺少必要的欄位：{', '.join(missing)}")


def _check_version(data: Mapping[str, Any]) -> None:
    version = data.get("training_version", TRAINING_VERSION)
    if version != TRAINING_VERSION:
        raise ValueError(
            f"訓練版本不符：這份設定是 {str(version)[:_NAME_LIMIT]} 的，目前是 {TRAINING_VERSION}。"
            "不同版本的訓練流程可能產生不同的模型，不能直接沿用"
        )


def _choice[T: StrEnum](options: type[T], data: Mapping[str, Any], key: str, default: T) -> T:
    if key not in data:
        return default
    value = data[key]
    names = [item.value for item in options]
    if not isinstance(value, str) or value not in names:
        raise ValueError(f"{key} 必須是其中之一：{', '.join(names)}")
    return options(value)


def spec_from_dict(data: Mapping[str, Any]) -> TrainingSpec:
    """由 `TrainingSpec.to_dict()` 的輸出（或手寫的設定）建立訓練設定。

    任何問題都以 `ValueError` 回報，訊息可以直接告訴使用者。
    """
    if not isinstance(data, Mapping):
        raise ValueError("訓練設定必須是物件（欄位名稱對應到值）")
    reject_malformed(data, "")  # 先確認內容可以儲存、可以寫進錯誤訊息
    _check_shape(data)
    _check_version(data)
    task = _choice(TrainingTask, data, "task", TrainingTask.CLASSIFICATION)
    is_classification = task is TrainingTask.CLASSIFICATION
    params = data.get("params", {})
    if not isinstance(params, Mapping):
        raise ValueError("params 必須是物件（超參數名稱對應到值）")
    return TrainingSpec(
        task=task,
        algorithm=_choice(Algorithm, data, "algorithm", Algorithm.LOGISTIC_REGRESSION),
        params=params,
        calibration=_choice(
            CalibrationMethod,
            data,
            "calibration",
            CalibrationMethod.SIGMOID if is_classification else CalibrationMethod.NONE,
        ),
        class_weight=_choice(ClassWeight, data, "class_weight", ClassWeight.NONE),
        use_sample_weight=data.get("use_sample_weight", True),
        seed=data.get("seed", DEFAULT_SEED),
    )
