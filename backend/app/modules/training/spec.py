"""訓練設定：要訓練哪一種模型、用哪個演算法與哪些超參數。

設定來自系統外部（API），所以一律嚴格檢查：不認得的參數、型別不對、超出範圍都直接拒絕，
不做型別轉換（`true`、`"3"` 都不是整數 3）。超參數沒有給的使用這裡的預設值；
完整的設定（含補上的預設值）會連同模型一起儲存，之後可以重現同一次訓練。

預設值是給「幾百到幾千筆樣本」的小資料集用的保守設定（樹淺、葉子大、學習率低），
不是調校過的最佳值。
"""

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

TRAINING_VERSION = "1.1.0"
"""訓練流程的版本。前處理、目標的定義、校準或評估的算法有任何會改變結果的修改時必須遞增。"""

FINGERPRINT_LENGTH = 16
MAX_SEED = 2**31 - 1
DEFAULT_SEED = 42


class TrainingTask(StrEnum):
    CLASSIFICATION = "classification"
    """成交之後會先到停利、先到停損，還是持有到期。"""
    REGRESSION = "regression"
    """成交之後的結果有多大：R（扣除成本）、最大有利幅度、最大不利幅度、持有的 K 線數。"""


class Algorithm(StrEnum):
    LOGISTIC_REGRESSION = "logistic_regression"
    RANDOM_FOREST = "random_forest"
    XGBOOST = "xgboost"
    LIGHTGBM = "lightgbm"


class CalibrationMethod(StrEnum):
    NONE = "none"
    SIGMOID = "sigmoid"
    """Platt scaling：兩個參數，樣本少的時候比較穩定。"""
    ISOTONIC = "isotonic"
    """保序迴歸：彈性大，校準樣本少的時候容易過度配適。"""


class ClassWeight(StrEnum):
    NONE = "none"
    BALANCED = "balanced"


@dataclass(frozen=True, slots=True)
class ParamSpec:
    """一個超參數：型別、允許的範圍與預設值。"""

    is_integer: bool
    minimum: float
    maximum: float
    default: float

    def problem(self, name: str, value: Any) -> str | None:
        kind = "整數" if self.is_integer else "數值"
        allowed = f"{name} 必須是 {self.minimum:g} 到 {self.maximum:g} 之間的{kind}"
        if isinstance(value, bool) or not isinstance(value, int | float):
            return allowed
        if self.is_integer and not isinstance(value, int):
            return allowed
        # 先比範圍：位數多到無法轉成浮點數的整數在這裡就會被擋下，不會讓 isfinite 丟出例外
        if not self.minimum <= value <= self.maximum or not math.isfinite(value):
            return allowed
        return None

    def normalise(self, value: int | float) -> int | float:
        return int(value) if self.is_integer else float(value)


def _integer(minimum: int, maximum: int, default: int) -> ParamSpec:
    return ParamSpec(True, minimum, maximum, default)


def _number(minimum: float, maximum: float, default: float) -> ParamSpec:
    return ParamSpec(False, minimum, maximum, default)


_BOOSTING_COMMON: dict[str, ParamSpec] = {
    "n_estimators": _integer(10, 5000, 300),
    "max_depth": _integer(1, 16, 3),
    "learning_rate": _number(0.001, 1.0, 0.05),
    "subsample": _number(0.1, 1.0, 0.8),
    "colsample_bytree": _number(0.1, 1.0, 0.8),
    "reg_lambda": _number(0.0, 1000.0, 1.0),
}

PARAM_SPECS: dict[Algorithm, dict[str, ParamSpec]] = {
    Algorithm.LOGISTIC_REGRESSION: {
        # 正則化的強度（L2）；越大越保守。scikit-learn 1.10 起用 alpha 取代舊的 C（alpha = 1 / C）
        "alpha": _number(1e-4, 1e4, 1.0),
        "max_iter": _integer(50, 5000, 1000),
    },
    Algorithm.RANDOM_FOREST: {
        "n_estimators": _integer(10, 2000, 300),
        "max_depth": _integer(1, 64, 6),
        "min_samples_leaf": _integer(1, 1000, 20),
        "max_features": _number(0.05, 1.0, 0.5),
    },
    Algorithm.XGBOOST: {
        **_BOOSTING_COMMON,
        "min_child_weight": _number(0.0, 1000.0, 5.0),
    },
    Algorithm.LIGHTGBM: {
        **_BOOSTING_COMMON,
        "num_leaves": _integer(2, 1024, 7),
        "min_child_samples": _integer(1, 10000, 20),
    },
}

ALGORITHMS_BY_TASK: dict[TrainingTask, tuple[Algorithm, ...]] = {
    TrainingTask.CLASSIFICATION: (
        Algorithm.LOGISTIC_REGRESSION,
        Algorithm.RANDOM_FOREST,
        Algorithm.XGBOOST,
        Algorithm.LIGHTGBM,
    ),
    TrainingTask.REGRESSION: (
        Algorithm.RANDOM_FOREST,
        Algorithm.XGBOOST,
        Algorithm.LIGHTGBM,
    ),
}


def resolve_params(algorithm: Algorithm, given: Mapping[str, Any]) -> dict[str, int | float]:
    """檢查超參數並補上沒有給的預設值。"""
    specs = PARAM_SPECS[algorithm]
    unknown = sorted(str(name) for name in given if name not in specs)
    if unknown:
        raise ValueError(
            f"{algorithm.value} 沒有這些超參數：{', '.join(unknown)[:200]}；"
            f"可用的有：{', '.join(specs)}"
        )
    for name, value in given.items():
        problem = specs[name].problem(name, value)
        if problem:
            raise ValueError(problem)
    return {name: spec.normalise(given.get(name, spec.default)) for name, spec in specs.items()}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True, slots=True)
class TrainingSpec:
    """一次訓練的完整設定。`params` 一定是補齊預設值之後的完整超參數。"""

    task: TrainingTask
    algorithm: Algorithm
    params: Mapping[str, int | float] = field(default_factory=dict)
    calibration: CalibrationMethod = CalibrationMethod.SIGMOID
    class_weight: ClassWeight = ClassWeight.NONE
    use_sample_weight: bool = True
    """訓練時是否使用資料集的樣本權重（標籤區間重疊的樣本權重較低）。"""
    seed: int = DEFAULT_SEED

    def __post_init__(self) -> None:
        allowed = ALGORITHMS_BY_TASK[self.task]
        _require(
            self.algorithm in allowed,
            f"{self.task.value} 不支援 {self.algorithm.value}；"
            f"可用的演算法：{', '.join(item.value for item in allowed)}",
        )
        object.__setattr__(self, "params", resolve_params(self.algorithm, self.params))
        _require(
            isinstance(self.seed, int)
            and not isinstance(self.seed, bool)
            and 0 <= self.seed <= MAX_SEED,
            f"seed 必須是 0 到 {MAX_SEED} 之間的整數",
        )
        _require(isinstance(self.use_sample_weight, bool), "use_sample_weight 必須是布林值")
        if self.task is TrainingTask.REGRESSION:
            _require(
                self.calibration is CalibrationMethod.NONE
                and self.class_weight is ClassWeight.NONE,
                "regression 沒有機率校準與類別權重：calibration 與 class_weight 必須是 none",
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task.value,
            "algorithm": self.algorithm.value,
            "params": dict(self.params),
            "calibration": self.calibration.value,
            "class_weight": self.class_weight.value,
            "use_sample_weight": self.use_sample_weight,
            "seed": self.seed,
            "training_version": TRAINING_VERSION,
        }

    def fingerprint(self) -> str:
        """設定的識別碼：內容相同就相同，與欄位的順序、整數或浮點數的寫法無關。"""
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()[:FINGERPRINT_LENGTH]
