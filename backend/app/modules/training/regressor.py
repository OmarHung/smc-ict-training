"""Expected R 模型：成交之後的結果有多大。

一次訓練四個目標，各自一個模型：扣除成本的 R（`realized_r_net`）、最大有利幅度（`mfe_r`）、
最大不利幅度（`mae_r`）、持有的 K 線數（`bars_held`）。

基準是「永遠回答訓練集的平均」（不加權，和評估時的算法一致）。結論看的是測試集上 `realized_r_net`
的平方誤差有沒有明確比基準小——模型是以平方誤差訓練的，對這個損失而言「平均」是最好的常數，
所以拿它比才公平。

迴歸沒有驗證集的用途（沒有校準），驗證集只用來評估。
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.modules.training.algorithms import build_regressor, fit
from app.modules.training.classifier import (
    OVERFIT_SKILL_GAP,
    RELIABLE_TEST_SAMPLES,
    RELIABLE_TRAIN_SAMPLES,
)
from app.modules.training.metrics import regression_comparison, regression_metrics
from app.modules.training.ranking import selection_report
from app.modules.training.samples import (
    PRIMARY_TARGET,
    REGRESSION_TARGETS,
    SPLIT_ORDER,
    SplitData,
    TrainingData,
)
from app.modules.training.spec import TrainingSpec

SELECTION_SPLIT = "test"


@dataclass(frozen=True, slots=True, eq=False)
class TrainedRegressor:
    spec: TrainingSpec
    feature_names: tuple[str, ...]
    estimators: Mapping[str, Any]
    """目標名稱 → 訓練好的模型。"""

    def predict(self, features: np.ndarray) -> dict[str, np.ndarray]:
        return {
            name: np.asarray(estimator.predict(features), dtype=np.float64)
            for name, estimator in self.estimators.items()
        }


@dataclass(frozen=True, slots=True, eq=False)
class RegressorResult:
    model: TrainedRegressor
    report: dict[str, Any]
    predictions: dict[str, dict[str, np.ndarray]]
    """切分 → 目標 → 預測值；列的順序同 `TrainingData` 裡那一段的樣本。"""


def _weights(spec: TrainingSpec, split: SplitData) -> np.ndarray:
    return split.weights.copy() if spec.use_sample_weight else np.ones(len(split))


def _evaluate(actual: np.ndarray, predicted: np.ndarray, constant: float) -> dict[str, Any]:
    return {
        "model": regression_metrics(actual, predicted),
        "baseline": regression_metrics(actual, np.full(len(actual), constant)),
        "comparison": regression_comparison(actual, predicted, constant),
    }


def _warnings(data: TrainingData, splits: dict[str, Any]) -> list[str]:
    found: list[str] = []
    if len(data.train) < RELIABLE_TRAIN_SAMPLES:
        found.append(
            f"訓練集只有 {len(data.train)} 筆有成交的樣本（建議至少 {RELIABLE_TRAIN_SAMPLES} 筆），"
            "模型很容易記住雜訊"
        )
    if len(data.test) < RELIABLE_TEST_SAMPLES:
        found.append(
            f"測試集只有 {len(data.test)} 筆有成交的樣本（建議至少 {RELIABLE_TEST_SAMPLES} 筆），"
            "評估結果的不確定性很大"
        )
    train_skill = splits["train"][PRIMARY_TARGET]["comparison"]["mae_skill"]
    test_skill = splits["test"][PRIMARY_TARGET]["comparison"]["mae_skill"]
    has_both = train_skill is not None and test_skill is not None
    if has_both and train_skill - test_skill > OVERFIT_SKILL_GAP:
        found.append(
            f"訓練集的誤差比基準小 {train_skill:.1%}，測試集只有 {test_skill:.1%}："
            "模型可能過度配適訓練資料"
        )
    return found


def _verdict(test: dict[str, Any]) -> dict[str, Any]:
    change = test["comparison"]["squared_error_improvement"]
    interval = f"{change['low']:+.4f} ～ {change['high']:+.4f}"
    if change["is_better"]:
        summary = (
            f"測試集上 {PRIMARY_TARGET} 的平方誤差比基準小 {change['mean']:.4f}"
            f"（95% 區間 {interval}），區間不包含 0：在這段資料上，模型的預測比「回答平均值」準確。"
            "這不代表它可以獲利"
        )
    elif change["high"] < 0:
        summary = (
            f"測試集上 {PRIMARY_TARGET} 的平方誤差比基準大 {-change['mean']:.4f}"
            f"（95% 區間 {interval}）：模型比「回答平均值」還差，不應該使用"
        )
    else:
        summary = (
            f"測試集上 {PRIMARY_TARGET} 的平方誤差與基準的差距是 {change['mean']:+.4f}"
            f"（95% 區間 {interval}），區間包含 0：沒有證據顯示模型比基準好"
        )
    return {
        "beats_baseline": bool(change["is_better"]),
        "metric": "squared_error",
        "target": PRIMARY_TARGET,
        "summary": summary,
    }


def train_regressor(spec: TrainingSpec, data: TrainingData) -> RegressorResult:
    """對每個目標各訓練一個模型並評估。"""
    weights = _weights(spec, data.train)
    estimators: dict[str, Any] = {}
    constants: dict[str, float] = {}
    splits: dict[str, dict[str, Any]] = {name: {} for name in SPLIT_ORDER}
    predictions: dict[str, dict[str, np.ndarray]] = {name: {} for name in SPLIT_ORDER}
    for target in REGRESSION_TARGETS:
        actual = data.train.target(target)
        estimator = build_regressor(spec)
        fit(estimator, data.train.features, actual, weights)
        estimators[target] = estimator
        constants[target] = float(actual.mean())
        for name in SPLIT_ORDER:
            split = data.split(name)
            predicted = np.asarray(estimator.predict(split.features), dtype=np.float64)
            predictions[name][target] = predicted
            splits[name][target] = _evaluate(split.target(target), predicted, constants[target])
    report = {
        "task": spec.task.value,
        "targets": list(REGRESSION_TARGETS),
        "primary_target": PRIMARY_TARGET,
        "feature_count": len(data.feature_names),
        "sample_counts": {name: len(data.split(name)) for name in SPLIT_ORDER},
        "baseline": {"kind": "training_mean", "fitted_on": "train", "values": constants},
        # 和分類的報告一樣以切分為第一層：切分 → 目標 → 模型、基準與兩者的比較
        "splits": splits,
        "selection": {
            "score": "expected_r",
            "split": SELECTION_SPLIT,
            **selection_report(
                predictions[SELECTION_SPLIT][PRIMARY_TARGET],
                data.split(SELECTION_SPLIT).target(PRIMARY_TARGET),
            ),
        },
        "notes": [],
        "warnings": _warnings(data, splits),
        "verdict": _verdict(splits["test"][PRIMARY_TARGET]),
    }
    return RegressorResult(
        TrainedRegressor(spec, data.feature_names, estimators), report, predictions
    )
