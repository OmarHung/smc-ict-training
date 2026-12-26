"""模型解釋（SHAP）：模型的輸出依據哪些特徵。

- 樹模型（Random Forest、XGBoost、LightGBM）用 `shap.TreeExplainer`；
  SHAP 會自己檢查「各特徵的貢獻加總 = 模型輸出」，不成立就視為解釋失敗。
- Logistic Regression 是線性模型，SHAP 值有封閉解：係數 × 標準化後的值
  （背景是訓練集，標準化之後平均是 0）。「是否缺值」欄位的貢獻併回原本的特徵。
- 解釋的是**校準之前**的模型輸出。單位依演算法而不同：Random Forest 是機率，
  其他分類模型是 log-odds 尺度的原始分數，迴歸是目標本身的單位。不同單位之間不能互相比較大小。

SHAP 只描述模型怎麼用這些特徵，不代表特徵是價格變動的原因；
相關的特徵之間，貢獻怎麼分配也不是唯一的。
解釋失敗不會讓已經完成的訓練作廢：結果會標成 `available: false` 並寫出原因。
非預期的例外只留下類別名稱（原文在 worker 日誌），因為這個原因會經由公開的 API 送出去。
執行環境的「時間到了」訊號（`stop_errors`）不算解釋失敗，會原樣往外傳。
"""

import logging
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from app.modules.training.algorithms import IMPUTER_STEP, LINEAR_MODEL_STEP, SCALER_STEP, is_linear
from app.modules.training.classifier import TrainedClassifier
from app.modules.training.metrics import spearman
from app.modules.training.regressor import PRIMARY_TARGET, TrainedRegressor
from app.modules.training.samples import CLASSES, OutcomeClass, SplitData
from app.modules.training.spec import Algorithm, CalibrationMethod

logger = logging.getLogger(__name__)

MAX_EXPLAINED_ROWS = 2000
"""最多解釋這麼多筆；超過時等距取樣（依時間），不是隨機抽。"""
TOP_FEATURES = 10
ROW_CONTRIBUTIONS = 5
"""每筆樣本記錄貢獻最大的幾個特徵。"""
MIN_DIRECTION_SAMPLES = 20
REASON_LIMIT = 300
FAILURE_NOTE = "模型解釋失敗，詳細內容請查看 worker 日誌"
StopErrors = tuple[type[BaseException], ...]

UNIT_PROBABILITY = "probability"
UNIT_RAW_SCORE = "raw_score"
UNIT_TARGET = "target"
METHOD_TREE = "tree_shap"
METHOD_LINEAR = "linear_shap"

NON_CAUSAL_NOTE = (
    "SHAP 描述的是模型的輸出依據哪些特徵，不代表這些特徵是價格變動的原因；"
    "特徵彼此相關時，貢獻怎麼分配也不是唯一的"
)
UNCALIBRATED_NOTE = "解釋的是校準之前的模型輸出"
REVERSED_NOTE = (
    "這個模型停利機率校準的斜率是負的：校準後的停利機率大致與這裡解釋的分數方向相反，"
    "把停利分數往上推的特徵，校準後的停利機率反而比較低"
)
LOSS_NOTE = (
    "「偏向停損」列的是模型在實際停損的樣本上把停損分數往上推的特徵，是模型的依據，不是虧損的原因"
)
NEGATIVE_NOTE = (
    "「偏向虧損」列的是模型在實際虧損的樣本上把預測往下拉的特徵，是模型的依據，不是虧損的原因"
)


class ExplanationError(RuntimeError):
    """無法解釋這個模型。"""


@dataclass(frozen=True, slots=True, eq=False)
class Explanation:
    summary: dict[str, Any]
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    """`setup_id` → 這筆樣本貢獻最大的幾個特徵（只有被解釋到的樣本）。"""


def _unavailable(reason: str) -> Explanation:
    return Explanation({"available": False, "reason": reason[:REASON_LIMIT]})


def _chosen_rows(count: int) -> np.ndarray:
    if count <= MAX_EXPLAINED_ROWS:
        return np.arange(count)
    return np.unique(np.linspace(0, count - 1, MAX_EXPLAINED_ROWS).round().astype(np.int64))


def _tree_contributions(estimator: Any, features: np.ndarray) -> np.ndarray:
    """形狀 (列, 特徵, 輸出)。二元的 boosting 模型只輸出第二個類別，這裡補成兩個。"""
    import shap

    with warnings.catch_warnings():
        # LightGBM 二元分類時 SHAP 會提醒輸出格式改過；格式在下面依形狀處理
        warnings.filterwarnings(
            "ignore", message="LightGBM binary classifier", category=UserWarning
        )
        raw = shap.TreeExplainer(estimator).shap_values(features)
    values = np.asarray(raw, dtype=np.float64)
    if values.ndim == 2:
        is_classifier = hasattr(estimator, "predict_proba")
        return np.stack([-values, values], axis=2) if is_classifier else values[:, :, None]
    if values.ndim != 3:
        raise ExplanationError(f"SHAP 的輸出形狀不是預期的：{values.shape}")
    return values


def _linear_contributions(pipeline: Any, features: np.ndarray) -> np.ndarray:
    """線性模型的 SHAP 值：係數 × 標準化後的值；缺值指標欄位併回原本的特徵。"""
    imputer = pipeline.named_steps[IMPUTER_STEP]
    scaled = pipeline.named_steps[SCALER_STEP].transform(imputer.transform(features))
    coefficients = np.asarray(pipeline.named_steps[LINEAR_MODEL_STEP].coef_, dtype=np.float64)
    if coefficients.shape[0] == 1:
        coefficients = np.vstack([-coefficients[0], coefficients[0]])
    width = features.shape[1]
    indicator = getattr(imputer, "indicator_", None)
    extra = [] if indicator is None else [int(index) for index in indicator.features_]
    source = np.array([*range(width), *extra], dtype=np.int64)
    if len(source) != scaled.shape[1]:
        raise ExplanationError("補值後的欄位數與特徵對不起來")
    spread = scaled[:, :, None] * coefficients.T[None, :, :]
    folded = np.zeros((len(features), width, coefficients.shape[0]), dtype=np.float64)
    np.add.at(folded, (slice(None), source), spread)
    return folded


def contributions(estimator: Any, features: np.ndarray) -> tuple[np.ndarray, str]:
    """每筆樣本、每個特徵對每個輸出的貢獻，形狀 (列, 特徵, 輸出)，以及使用的方法。"""
    if is_linear(estimator):
        return _linear_contributions(estimator, features), METHOD_LINEAR
    return _tree_contributions(estimator, features), METHOD_TREE


def _direction(values: np.ndarray, contributions: np.ndarray) -> float | None:
    """特徵值與它的貢獻之間的等級相關：正的代表特徵值越大，把輸出推得越高。"""
    known = ~np.isnan(values)
    if known.sum() < MIN_DIRECTION_SAMPLES:
        return None
    return spearman(values[known], contributions[known])


def _feature_rows(
    names: Sequence[str], features: np.ndarray, contributions: np.ndarray
) -> list[dict[str, Any]]:
    """每個特徵的整體重要性，依平均絕對貢獻由大到小排列。"""
    magnitude = np.abs(contributions).mean(axis=0)
    total = float(magnitude.sum())
    rows = [
        {
            "feature": name,
            "mean_abs": float(magnitude[index]),
            "share": float(magnitude[index] / total) if total > 0 else 0.0,
            "mean": float(contributions[:, index].mean()),
            "direction": _direction(features[:, index], contributions[:, index]),
            "missing_share": float(np.isnan(features[:, index]).mean()),
        }
        for index, name in enumerate(names)
    ]
    return sorted(rows, key=lambda row: (-row["mean_abs"], row["feature"]))


def _top_by_mean(
    names: Sequence[str], contributions: np.ndarray, sign: float
) -> list[dict[str, Any]]:
    """平均貢獻往 `sign` 方向最大的幾個特徵。"""
    mean = contributions.mean(axis=0)
    order = sorted(range(len(names)), key=lambda index: (-sign * mean[index], names[index]))
    return [
        {"feature": names[index], "mean": float(mean[index])}
        for index in order[:TOP_FEATURES]
        if sign * mean[index] > 0
    ]


def _by_definition(
    names: Sequence[str], split: SplitData, chosen: np.ndarray, contributions: np.ndarray
) -> dict[str, Any]:
    definitions = np.array([split.samples[index].definition for index in chosen])
    result: dict[str, Any] = {}
    for definition in sorted(set(definitions)):
        members = definitions == definition
        features = split.features[chosen][members]
        rows = _feature_rows(names, features, contributions[members])
        result[definition] = {"row_count": int(members.sum()), "features": rows[:TOP_FEATURES]}
    return result


def _row_details(
    names: Sequence[str], split: SplitData, chosen: np.ndarray, contributions: np.ndarray
) -> dict[str, list[dict[str, Any]]]:
    details: dict[str, list[dict[str, Any]]] = {}
    for position, index in enumerate(chosen):
        row = contributions[position]
        order = np.argsort(-np.abs(row), kind="stable")[:ROW_CONTRIBUTIONS]
        values = split.features[index]
        details[split.samples[index].setup_id] = [
            {
                "feature": names[column],
                "value": None if np.isnan(values[column]) else float(values[column]),
                "contribution": float(row[column]),
            }
            for column in order
        ]
    return details


def _summary(
    names: Sequence[str],
    split: SplitData,
    chosen: np.ndarray,
    score: np.ndarray,
    extra: dict[str, Any],
) -> dict[str, Any]:
    features = split.features[chosen]
    return {
        "available": True,
        "row_count": len(chosen),
        "total_rows": len(split),
        "features": _feature_rows(names, features, score),
        "by_definition": _by_definition(names, split, chosen, score),
        **extra,
    }


def _guarded(build: Callable[[], Explanation], stop_errors: StopErrors) -> Explanation:
    try:
        return build()
    except stop_errors:
        raise
    except ExplanationError as exc:  # 自己丟出的錯誤，訊息可以直接給使用者看
        logger.warning("模型解釋失敗：%s", exc)
        return _unavailable(str(exc))
    except Exception as exc:  # SHAP 與各模型套件的錯誤型別不固定；解釋失敗不能讓訓練作廢
        logger.warning("模型解釋失敗", exc_info=True)
        return _unavailable(f"{type(exc).__name__}：{FAILURE_NOTE}")


def _classifier_notes(model: TrainedClassifier, tp: int) -> list[str]:
    """解釋的是校準之前的分數；校準把方向反過來時要說清楚，否則讀的人會看反。"""
    notes = [NON_CAUSAL_NOTE, UNCALIBRATED_NOTE, LOSS_NOTE]
    rule = model.calibrator.per_class[tp]
    if rule.kind == CalibrationMethod.SIGMOID.value and rule.slope < 0:
        notes.append(REVERSED_NOTE)
    return notes


def _classifier_explanation(model: TrainedClassifier, split: SplitData) -> Explanation:
    tp, sl = CLASSES.index(OutcomeClass.TP), CLASSES.index(OutcomeClass.SL)
    if tp not in model.present:
        return _unavailable("訓練集沒有先到停利的樣本，模型沒有停利分數可以解釋")
    chosen = _chosen_rows(len(split))
    values, method = contributions(model.estimator, split.features[chosen])
    if values.shape[2] != len(model.present):
        raise ExplanationError(
            f"SHAP 的輸出有 {values.shape[2]} 個類別，模型有 {len(model.present)} 個"
        )
    score = values[:, :, model.present.index(tp)]
    loss = None
    stopped = split.classes[chosen] == sl
    if sl in model.present and stopped.any():
        towards = values[:, :, model.present.index(sl)][stopped]
        loss = {
            "class": OutcomeClass.SL.value,
            "row_count": int(stopped.sum()),
            "features": _top_by_mean(model.feature_names, towards, 1.0),
        }
    is_probability = model.spec.algorithm is Algorithm.RANDOM_FOREST
    summary = _summary(
        model.feature_names,
        split,
        chosen,
        score,
        {
            "method": method,
            "unit": UNIT_PROBABILITY if is_probability else UNIT_RAW_SCORE,
            "explained_output": OutcomeClass.TP.value,
            "loss": loss,
            "notes": _classifier_notes(model, tp),
        },
    )
    return Explanation(summary, _row_details(model.feature_names, split, chosen, score))


def _regressor_explanation(model: TrainedRegressor, split: SplitData) -> Explanation:
    chosen = _chosen_rows(len(split))
    values, method = contributions(model.estimators[PRIMARY_TARGET], split.features[chosen])
    score = values[:, :, 0]
    losing = split.target(PRIMARY_TARGET)[chosen] < 0
    loss = None
    if losing.any():
        loss = {
            "target": PRIMARY_TARGET,
            "row_count": int(losing.sum()),
            "features": _top_by_mean(model.feature_names, score[losing], -1.0),
        }
    summary = _summary(
        model.feature_names,
        split,
        chosen,
        score,
        {
            "method": method,
            "unit": UNIT_TARGET,
            "explained_output": PRIMARY_TARGET,
            "loss": loss,
            "notes": [NON_CAUSAL_NOTE, NEGATIVE_NOTE],
        },
    )
    return Explanation(summary, _row_details(model.feature_names, split, chosen, score))


def explain_classifier(
    model: TrainedClassifier, split: SplitData, *, stop_errors: StopErrors = ()
) -> Explanation:
    """解釋分類模型的「停利分數」在 `split` 這段資料上依據哪些特徵。"""
    return _guarded(lambda: _classifier_explanation(model, split), stop_errors)


def explain_regressor(
    model: TrainedRegressor, split: SplitData, *, stop_errors: StopErrors = ()
) -> Explanation:
    """解釋 Expected R 模型對淨 R 的預測在 `split` 這段資料上依據哪些特徵。"""
    return _guarded(lambda: _regressor_explanation(model, split), stop_errors)
