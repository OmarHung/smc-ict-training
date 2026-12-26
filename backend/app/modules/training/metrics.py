"""模型的評估指標，以及「有沒有比什麼都不做的基準好」的比較。

- 分類看的是**機率的品質**（Log Loss、Brier Score、校準曲線），不只是分類對不對。
- 每個指標都附上基準：分類的基準是「永遠回答訓練集裡各類別的比例」，
  迴歸的基準是「永遠回答訓練集的平均」。
  模型沒有比基準好，就代表特徵沒有提供可用的資訊。
- 差異的信賴區間用**區塊拔靴法**（block bootstrap）估計：樣本依時間排序、相鄰的樣本彼此相關，
  一筆一筆獨立抽樣會讓區間看起來比實際窄。即使如此，區間仍然只反映這一段資料內的不確定性。
  抽樣用的亂數種子是固定的，與訓練設定的 `seed` 無關：換一個 seed 重跑不可以換到另一個區間。

所有輸出都是可以直接寫成 JSON 的 Python 數值；無法計算的指標是 `None`，不用 0 代替。
"""

import math
from typing import Any

import numpy as np
from scipy.stats import spearmanr
from sklearn.metrics import average_precision_score, roc_auc_score

from app.core.bootstrap import bootstrap_mean
from app.modules.training.samples import CLASSES, OutcomeClass

LOG_LOSS_FLOOR = 1e-12
"""計算 Log Loss 時機率的下限：模型把實際發生的類別說成 0 時，損失是有限的大數而不是無限大。"""
CALIBRATION_BINS = 10
MIN_BIN_SIZE = 5
HALF_NORMAL_MEAN = math.sqrt(2.0 / math.pi)
"""標準常態分布絕對值的平均。"""
TP_INDEX = CLASSES.index(OutcomeClass.TP)


def _number(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def per_sample_log_loss(classes: np.ndarray, probabilities: np.ndarray) -> np.ndarray:
    chosen = probabilities[np.arange(len(classes)), classes]
    return -np.log(np.clip(chosen, LOG_LOSS_FLOOR, 1.0))


def per_sample_brier(classes: np.ndarray, probabilities: np.ndarray) -> np.ndarray:
    """多類別的 Brier Score：每個類別的（機率 − 是否發生）平方後加總。"""
    actual = np.eye(len(CLASSES))[classes]
    return ((probabilities - actual) ** 2).sum(axis=1)


def class_prior(classes: np.ndarray) -> np.ndarray:
    """各類別在這段資料裡的比例（基準模型的輸出）。"""
    counts = np.bincount(classes, minlength=len(CLASSES)).astype(np.float64)
    return counts / counts.sum()


def _calibration_groups(predicted: np.ndarray) -> list[np.ndarray]:
    """依預測值由低到高分成筆數相近的幾組；**相同的預測值一定在同一組**。

    先照筆數等分，再把每個分界往前移到那個預測值第一次出現的位置。
    移動之後有一邊不到 `MIN_BIN_SIZE` 筆的分界就不用（兩組合併）。
    """
    count = len(predicted)
    wanted = max(1, min(CALIBRATION_BINS, count // MIN_BIN_SIZE))
    order = np.argsort(predicted, kind="stable")
    ranked = predicted[order]
    sizes = [len(chunk) for chunk in np.array_split(order, wanted)]
    cuts: list[int] = []
    for edge in np.cumsum(sizes)[:-1]:
        cut = int(np.searchsorted(ranked, ranked[edge], side="left"))
        previous = cuts[-1] if cuts else 0
        if cut - previous >= MIN_BIN_SIZE and count - cut >= MIN_BIN_SIZE:
            cuts.append(cut)
    return np.split(order, cuts)


def calibration_bins(positives: np.ndarray, predicted: np.ndarray) -> list[dict[str, Any]]:
    """把樣本依預測的機率由低到高分組，比較每組的平均預測與實際發生的比例。"""
    return [
        {
            "count": len(group),
            "mean_predicted": float(predicted[group].mean()),
            "observed_rate": float(positives[group].mean()),
        }
        for group in _calibration_groups(predicted)
    ]


def expected_calibration_error(bins: list[dict[str, Any]]) -> float:
    total = sum(item["count"] for item in bins)
    return sum(
        item["count"] / total * abs(item["observed_rate"] - item["mean_predicted"]) for item in bins
    )


def calibration_noise(predicted: np.ndarray) -> float:
    """機率**完全準確**時，同樣的分組下 ECE 的期望值（常態近似）。

    每一組實際發生的比例都有抽樣誤差，所以完全準確的機率算出來的 ECE 也不是 0；
    樣本越少這個數字越大。ECE 與它差不多大時，看不出機率有沒有偏差。
    """
    spread = sum(
        math.sqrt(float((predicted[group] * (1.0 - predicted[group])).sum()))
        for group in _calibration_groups(predicted)
    )
    return HALF_NORMAL_MEAN * spread / len(predicted)


def _ranking_quality(positives: np.ndarray, predicted: np.ndarray) -> dict[str, float | None]:
    """ROC AUC 與 PR AUC；這段資料只有單一結果時無法計算。"""
    if positives.all() or not positives.any():
        return {"roc_auc_tp": None, "pr_auc_tp": None}
    return {
        "roc_auc_tp": float(roc_auc_score(positives, predicted)),
        "pr_auc_tp": float(average_precision_score(positives, predicted)),
    }


def classification_metrics(classes: np.ndarray, probabilities: np.ndarray) -> dict[str, Any]:
    """一段資料上的分類指標。`classes` 是實際類別在 `CLASSES` 裡的位置。"""
    positives = classes == TP_INDEX
    predicted_tp = probabilities[:, TP_INDEX]
    predicted_class = probabilities.argmax(axis=1)
    confusion = np.zeros((len(CLASSES), len(CLASSES)), dtype=np.int64)
    np.add.at(confusion, (classes, predicted_class), 1)
    bins = calibration_bins(positives, predicted_tp)
    return {
        "count": len(classes),
        "class_counts": {
            name.value: int((classes == index).sum()) for index, name in enumerate(CLASSES)
        },
        "tp_rate": float(positives.mean()),
        "mean_predicted_tp": float(predicted_tp.mean()),
        "log_loss": float(per_sample_log_loss(classes, probabilities).mean()),
        "brier_multiclass": float(per_sample_brier(classes, probabilities).mean()),
        "brier_tp": float(((predicted_tp - positives) ** 2).mean()),
        "accuracy": float((predicted_class == classes).mean()),
        **_ranking_quality(positives, predicted_tp),
        "expected_calibration_error_tp": expected_calibration_error(bins),
        "calibration_noise_tp": calibration_noise(predicted_tp),
        "calibration_curve_tp": bins,
        # 列是實際的類別、欄是機率最高的類別，順序同 CLASSES
        "confusion_matrix": confusion.tolist(),
    }


def improvement(baseline_loss: np.ndarray, model_loss: np.ndarray) -> dict[str, Any]:
    """每筆樣本「基準的損失 − 模型的損失」的平均與信賴區間；正的代表模型比較好。

    `is_better` 只有在整個信賴區間都大於 0 時才是 `True`。
    """
    result = bootstrap_mean(baseline_loss - model_loss)
    return {**result, "is_better": result["low"] > 0.0}


def _skill(model: float, baseline: float) -> float | None:
    """相對於基準改善了多少比例（1 是完美、0 是和基準一樣、負的是比基準差）。"""
    return _number(1.0 - model / baseline) if baseline > 0 else None


def classification_comparison(
    classes: np.ndarray, probabilities: np.ndarray, prior: np.ndarray
) -> dict[str, Any]:
    """模型與「永遠回答 `prior`」這個基準在同一段資料上的比較。"""
    constant = np.tile(prior, (len(classes), 1))
    model_loss = per_sample_log_loss(classes, probabilities)
    baseline_loss = per_sample_log_loss(classes, constant)
    model_brier = per_sample_brier(classes, probabilities)
    baseline_brier = per_sample_brier(classes, constant)
    return {
        "baseline_log_loss": float(baseline_loss.mean()),
        "baseline_brier_multiclass": float(baseline_brier.mean()),
        "log_loss_skill": _skill(float(model_loss.mean()), float(baseline_loss.mean())),
        "brier_skill": _skill(float(model_brier.mean()), float(baseline_brier.mean())),
        "log_loss_improvement": improvement(baseline_loss, model_loss),
        "brier_improvement": improvement(baseline_brier, model_brier),
    }


def spearman(actual: np.ndarray, predicted: np.ndarray) -> float | None:
    """等級相關；任一邊沒有變化時沒有定義，回傳 `None`。"""
    if np.ptp(actual) == 0 or np.ptp(predicted) == 0:
        return None
    return _number(float(spearmanr(actual, predicted).statistic))


def regression_metrics(actual: np.ndarray, predicted: np.ndarray) -> dict[str, Any]:
    error = predicted - actual
    variance = float(((actual - actual.mean()) ** 2).sum())
    return {
        "count": len(actual),
        "mean_actual": float(actual.mean()),
        "mean_predicted": float(predicted.mean()),
        "mae": float(np.abs(error).mean()),
        "rmse": float(np.sqrt((error**2).mean())),
        # 以這段資料自己的平均為基準的 R²；負的代表比「回答平均值」還差
        "r2": _number(1.0 - float((error**2).sum()) / variance) if variance > 0 else None,
        "spearman": spearman(actual, predicted),
    }


def regression_comparison(
    actual: np.ndarray, predicted: np.ndarray, constant: float
) -> dict[str, Any]:
    """模型與「永遠回答 `constant`（訓練集的平均）」這個基準的比較。"""
    model_error = np.abs(predicted - actual)
    baseline_error = np.abs(constant - actual)
    model_squared = (predicted - actual) ** 2
    baseline_squared = (constant - actual) ** 2
    return {
        "baseline_value": float(constant),
        "baseline_mae": float(baseline_error.mean()),
        "baseline_rmse": float(np.sqrt(baseline_squared.mean())),
        "mae_skill": _skill(float(model_error.mean()), float(baseline_error.mean())),
        "mae_improvement": improvement(baseline_error, model_error),
        "squared_error_improvement": improvement(baseline_squared, model_squared),
    }
