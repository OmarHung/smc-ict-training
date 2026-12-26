"""機率校準：把模型輸出的分數調整成「說 30% 的時候，實際上大約 30% 會發生」。

沒有校準過的模型輸出只是分數，不可以直接當成勝率。校準器必須用**訓練模型時沒有看過**的資料來配適
（這裡是驗證集），而且不可以用測試集——測試集只用來評估校準之後的結果。

做法與 scikit-learn 相同：每個類別各自校準（該類別對其他類別），再把每一列重新調整成總和為 1。
校準器只保存參數（不保存任何物件），所以可以直接寫成 JSON。
"""

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
from sklearn.isotonic import IsotonicRegression

from app.modules.training.samples import CLASSES
from app.modules.training.spec import CalibrationMethod

PROBABILITY_FLOOR = 1e-6
"""換算成 log-odds 之前先把機率夾在 [floor, 1 - floor]，避免 0 與 1 變成無限大。"""
IDENTITY = "identity"


def _log_odds(probabilities: np.ndarray) -> np.ndarray:
    clipped = np.clip(probabilities, PROBABILITY_FLOOR, 1.0 - PROBABILITY_FLOOR)
    return np.log(clipped) - np.log1p(-clipped)


@dataclass(frozen=True, slots=True)
class ClassCalibration:
    """一個類別的校準函式。"""

    kind: str
    slope: float = 1.0
    intercept: float = 0.0
    thresholds: tuple[float, ...] = ()
    values: tuple[float, ...] = ()

    def apply(self, probabilities: np.ndarray) -> np.ndarray:
        if self.kind == CalibrationMethod.SIGMOID.value:
            return expit(self.slope * _log_odds(probabilities) + self.intercept)
        if self.kind == CalibrationMethod.ISOTONIC.value:
            return np.interp(probabilities, self.thresholds, self.values)
        return probabilities

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "slope": self.slope,
            "intercept": self.intercept,
            "thresholds": list(self.thresholds),
            "values": list(self.values),
        }


@dataclass(frozen=True, slots=True)
class Calibrator:
    method: CalibrationMethod
    per_class: tuple[ClassCalibration, ...]
    notes: tuple[str, ...] = ()

    def apply(self, probabilities: np.ndarray) -> np.ndarray:
        """校準後的機率；每一列的總和是 1。"""
        if self.method is CalibrationMethod.NONE:
            return probabilities
        columns = [rule.apply(probabilities[:, index]) for index, rule in enumerate(self.per_class)]
        calibrated = np.column_stack(columns)
        totals = calibrated.sum(axis=1, keepdims=True)
        # 全部類別都被校準成 0 時沒有辦法重新分配，保留原本的輸出
        return np.where(totals > 0, calibrated / np.where(totals > 0, totals, 1.0), probabilities)

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method.value,
            "per_class": {
                name.value: rule.to_dict()
                for name, rule in zip(CLASSES, self.per_class, strict=True)
            },
            "notes": list(self.notes),
        }


def _fit_sigmoid(probabilities: np.ndarray, positives: np.ndarray) -> ClassCalibration:
    """Platt scaling。目標值依 Platt (1999) 稍微往中間收，完全可分的資料才不會讓參數發散。"""
    scores = _log_odds(probabilities)
    positive_count = float(positives.sum())
    negative_count = float(len(positives) - positive_count)
    targets = np.where(
        positives, (positive_count + 1.0) / (positive_count + 2.0), 1.0 / (negative_count + 2.0)
    )

    def loss(params: np.ndarray) -> tuple[float, np.ndarray]:
        margin = params[0] * scores + params[1]
        error = expit(margin) - targets
        value = float(np.sum(np.logaddexp(0.0, margin) - targets * margin))
        return value, np.array([np.sum(error * scores), np.sum(error)])

    result = minimize(loss, x0=np.array([1.0, 0.0]), jac=True, method="BFGS")
    return ClassCalibration(
        CalibrationMethod.SIGMOID.value, slope=float(result.x[0]), intercept=float(result.x[1])
    )


def _fit_isotonic(probabilities: np.ndarray, positives: np.ndarray) -> ClassCalibration:
    model = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip")
    model.fit(probabilities, positives.astype(np.float64))
    return ClassCalibration(
        CalibrationMethod.ISOTONIC.value,
        thresholds=tuple(float(value) for value in model.X_thresholds_),
        values=tuple(float(value) for value in model.y_thresholds_),
    )


_FITTERS = {
    CalibrationMethod.SIGMOID: _fit_sigmoid,
    CalibrationMethod.ISOTONIC: _fit_isotonic,
}


def identity_calibrator() -> Calibrator:
    """不做任何調整的校準器。"""
    return Calibrator(CalibrationMethod.NONE, tuple(ClassCalibration(IDENTITY) for _ in CLASSES))


def fit_calibrator(
    method: CalibrationMethod, probabilities: np.ndarray, classes: np.ndarray
) -> Calibrator:
    """用一段**模型沒有看過**的資料配適校準器。

    `probabilities` 是模型對這段資料的輸出（形狀：樣本數 × 類別數），`classes` 是實際的類別。
    某個類別在這段資料裡完全沒有出現（或全部都是它）時無從校準，該類別維持原本的輸出並留下說明。
    """
    if method is CalibrationMethod.NONE:
        return identity_calibrator()
    identity = ClassCalibration(IDENTITY)
    rules: list[ClassCalibration] = []
    notes: list[str] = []
    for index, name in enumerate(CLASSES):
        positives = classes == index
        if positives.all() or not positives.any():
            rules.append(identity)
            notes.append(f"校準資料裡 {name.value} 只有單一結果，這個類別沒有校準")
            continue
        rules.append(_FITTERS[method](probabilities[:, index], positives))
    return Calibrator(method, tuple(rules), tuple(notes))
