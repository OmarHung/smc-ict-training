"""Setup 分類模型：成交之後會先到停利、先到停損，還是持有到期。

三段資料各有用途，彼此不混用：

- **訓練集**：配適模型（含補值、標準化的參數）。
- **驗證集**：配適機率校準器。模型沒有看過它，所以校準不會被訓練時的過度配適誤導。
- **測試集**：只用來評估。模型與校準器都沒有看過它，報告的結論以它為準。

報告裡每一段都同時列出模型與基準的指標。**基準是同一套流程、但沒有特徵**：
永遠回答訓練集裡各類別的比例，有校準時再經過同樣的校準（用同一份驗證集）。
這樣模型與基準看到的資料完全相同，差別只在特徵。只拿訓練集的比例當基準的話，
類別比例隨時間改變時，校準器光靠驗證集的比例就會贏，與特徵有沒有用無關。

模型在測試集上沒有明確比基準好，就如實寫出來，不會把它包裝成有效的模型。
"""

from dataclasses import dataclass
from typing import Any

import numpy as np

from app.modules.training.algorithms import build_classifier, fit
from app.modules.training.calibration import Calibrator, fit_calibrator, identity_calibrator
from app.modules.training.metrics import (
    TP_INDEX,
    class_prior,
    classification_comparison,
    classification_metrics,
    per_sample_log_loss,
)
from app.modules.training.ranking import selection_report
from app.modules.training.samples import (
    CLASSES,
    SPLIT_ORDER,
    SplitData,
    TrainingData,
    TrainingDataError,
)
from app.modules.training.spec import CalibrationMethod, ClassWeight, TrainingSpec

RELIABLE_TRAIN_SAMPLES = 500
RELIABLE_TEST_SAMPLES = 200
"""低於這些數量時報告會加上警告。它們是經驗上的起點，不是統計上的保證。"""
OVERFIT_SKILL_GAP = 0.2
"""訓練集的改善幅度比測試集多出這麼多時，提醒可能過度配適。"""
SPLIT_TRAIN = "train"
SPLIT_TEST = "test"
NET_R = "realized_r_net"
SELECTION_SPLIT = "test"


@dataclass(frozen=True, slots=True, eq=False)
class TrainedClassifier:
    spec: TrainingSpec
    feature_names: tuple[str, ...]
    estimator: Any
    present: tuple[int, ...]
    """訓練集裡出現過的類別（`CLASSES` 裡的位置），也是 `estimator` 輸出欄位的順序。"""
    calibrator: Calibrator

    def raw_probabilities(self, features: np.ndarray) -> np.ndarray:
        """模型原本的輸出（未校準）。訓練集沒出現過的類別機率是 0。"""
        output = np.asarray(self.estimator.predict_proba(features), dtype=np.float64)
        full = np.zeros((len(features), len(CLASSES)), dtype=np.float64)
        full[:, list(self.present)] = output
        return full

    def probabilities(self, features: np.ndarray) -> np.ndarray:
        """校準後的機率（沒有設定校準時等於原本的輸出）。"""
        return self.calibrator.apply(self.raw_probabilities(features))


@dataclass(frozen=True, slots=True, eq=False)
class ClassifierResult:
    model: TrainedClassifier
    report: dict[str, Any]
    predictions: dict[str, np.ndarray]
    """每一段資料校準後的機率；列的順序同 `TrainingData` 裡那一段的樣本。"""


def fit_weights(spec: TrainingSpec, split: SplitData) -> np.ndarray:
    """訓練時每筆樣本的權重：資料集的樣本權重，必要時再乘上讓各類別總權重相等的係數。"""
    weights = split.weights.copy() if spec.use_sample_weight else np.ones(len(split))
    if spec.class_weight is ClassWeight.BALANCED:
        classes = split.classes
        present = np.unique(classes)
        for index in present:
            members = classes == index
            weights[members] *= len(classes) / (len(present) * members.sum())
    return weights


def _fit_estimator(
    spec: TrainingSpec, train: SplitData
) -> tuple[Any, tuple[int, ...], tuple[str, ...]]:
    classes = train.classes
    present = tuple(int(index) for index in np.unique(classes))
    if len(present) < 2:
        raise TrainingDataError(
            f"訓練集有成交的樣本全部是 {CLASSES[present[0]].value}，沒有辦法訓練分類模型"
        )
    encoded = np.searchsorted(np.array(present), classes)
    estimator = build_classifier(spec)
    problems = fit(estimator, train.features, encoded, fit_weights(spec, train))
    return estimator, present, problems


@dataclass(frozen=True, slots=True)
class Baseline:
    """「沒有特徵」的模型。"""

    train_prior: np.ndarray
    """訓練集裡各類別的比例：校準之前的模型能知道的就只有這個。"""
    reference: np.ndarray
    """最後拿來和模型比較的機率：`train_prior` 經過和模型一樣的校準。沒有校準時兩者相同。"""


def fit_baseline(spec: TrainingSpec, data: TrainingData) -> Baseline:
    """把模型的流程原封不動套在「沒有特徵」的輸出上。"""
    train_prior = class_prior(data.train.classes)
    if spec.calibration is CalibrationMethod.NONE:
        return Baseline(train_prior, train_prior)
    validation = data.validation.classes
    calibrator = fit_calibrator(
        spec.calibration, np.tile(train_prior, (len(validation), 1)), validation
    )
    return Baseline(train_prior, calibrator.apply(train_prior[None, :])[0])


def _raw_skill(classes: np.ndarray, raw: np.ndarray, train_prior: np.ndarray) -> float | None:
    """校準之前的輸出相對於訓練集比例的改善比例（Log Loss）；基準的損失是 0 時沒有定義。"""
    baseline = float(per_sample_log_loss(classes, np.tile(train_prior, (len(classes), 1))).mean())
    if baseline <= 0:
        return None
    return 1.0 - float(per_sample_log_loss(classes, raw).mean()) / baseline


def _evaluate(
    model: TrainedClassifier, split: SplitData, baseline: Baseline
) -> tuple[dict[str, Any], np.ndarray]:
    classes = split.classes
    raw = model.raw_probabilities(split.features)
    final = model.calibrator.apply(raw)
    is_calibrated = model.spec.calibration is not CalibrationMethod.NONE
    reference = baseline.reference
    section = {
        "uncalibrated": classification_metrics(classes, raw),
        "calibrated": classification_metrics(classes, final) if is_calibrated else None,
        "baseline": classification_metrics(classes, np.tile(reference, (len(classes), 1))),
        # 比較用的是最後會輸出的機率（有校準就是校準後的），對手是經過同樣校準的基準
        "comparison": classification_comparison(classes, final, reference),
        # 校準之前的模型只看過訓練集，所以和訓練集的比例比
        "uncalibrated_skill": _raw_skill(classes, raw, baseline.train_prior),
    }
    return section, final


def _overfit_warning(splits: dict[str, Any], is_calibrated: bool) -> str | None:
    """訓練集比測試集好很多時的提醒。

    看的是**校準之前**的輸出：校準會把過度自信的輸出壓平，校準後的訓練集指標會變得和測試集差不多，
    看不出模型其實記住了訓練集的雜訊。
    """
    train_skill = splits[SPLIT_TRAIN]["uncalibrated_skill"]
    test_skill = splits[SPLIT_TEST]["uncalibrated_skill"]
    if train_skill is None or test_skill is None:
        return None
    if train_skill - test_skill <= OVERFIT_SKILL_GAP:
        return None
    prefix = "校準之前，" if is_calibrated else ""
    return (
        f"{prefix}訓練集的 Log Loss 比基準改善 {train_skill:.1%}，測試集只有 {test_skill:.1%}："
        "模型可能過度配適訓練資料"
    )


def _missing_class_warning(missing: list[str], is_calibrated: bool) -> str:
    names = "、".join(missing)
    if not is_calibrated:
        return f"訓練集沒有 {names} 的樣本，模型對這些結果的機率永遠是 0"
    return (
        f"訓練集沒有 {names} 的樣本，校準之前模型對這些結果的機率永遠是 0；"
        "校準之後的機率只反映驗證集裡這些結果的比例，與特徵無關"
    )


def _slope_warning(calibrator: Calibrator) -> str | None:
    """sigmoid 校準的斜率小於等於 0：模型的分數在驗證集上沒有用，或方向相反。"""
    rule = calibrator.per_class[TP_INDEX]
    if rule.kind != CalibrationMethod.SIGMOID.value or rule.slope > 0:
        return None
    return (
        f"停利機率校準的斜率是 {rule.slope:.3f}（小於等於 0）：在驗證集上，模型給的停利分數越高，"
        "實際停利的比例並沒有比較高。校準後的機率幾乎不隨模型的分數變化，或與模型的分數方向相反"
    )


def _warnings(
    data: TrainingData,
    splits: dict[str, Any],
    model: TrainedClassifier,
    fit_problems: tuple[str, ...],
) -> list[str]:
    found: list[str] = list(fit_problems)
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
    missing = [CLASSES[index].value for index in range(len(CLASSES)) if index not in model.present]
    is_calibrated = model.spec.calibration is not CalibrationMethod.NONE
    if missing:
        found.append(_missing_class_warning(missing, is_calibrated))
    for warning in (_overfit_warning(splits, is_calibrated), _slope_warning(model.calibrator)):
        if warning:
            found.append(warning)
    return found


def _verdict(test: dict[str, Any]) -> dict[str, Any]:
    change = test["comparison"]["log_loss_improvement"]
    interval = f"{change['low']:+.4f} ～ {change['high']:+.4f}"
    if change["is_better"]:
        summary = (
            f"測試集的 Log Loss 比基準低 {change['mean']:.4f}（95% 區間 {interval}），"
            "區間不包含 0：在這段資料上，模型的機率比基準準確。這不代表它可以獲利"
        )
    elif change["high"] < 0:
        summary = (
            f"測試集的 Log Loss 比基準高 {-change['mean']:.4f}（95% 區間 {interval}）："
            "模型比「永遠回答各類別的比例」還差，不應該使用"
        )
    else:
        summary = (
            f"測試集的 Log Loss 與基準的差距是 {change['mean']:+.4f}（95% 區間 {interval}），"
            "區間包含 0：沒有證據顯示模型比基準好"
        )
    return {"beats_baseline": bool(change["is_better"]), "metric": "log_loss", "summary": summary}


def _selection(data: TrainingData, model: TrainedClassifier, final: np.ndarray) -> dict[str, Any]:
    """測試集上依校準後的停利機率挑 Setup，挑出來的實際淨 R。"""
    realized = data.split(SELECTION_SPLIT).target(NET_R)
    return {
        "score": "p_tp",
        "split": SELECTION_SPLIT,
        **selection_report(final[:, TP_INDEX], realized),
    }


def _shares(probabilities: np.ndarray) -> dict[str, float]:
    return {name.value: float(probabilities[index]) for index, name in enumerate(CLASSES)}


def _baseline_section(baseline: Baseline, method: CalibrationMethod) -> dict[str, Any]:
    is_calibrated = method is not CalibrationMethod.NONE
    return {
        "kind": "calibrated_class_prior" if is_calibrated else "class_prior",
        "fitted_on": "train+validation" if is_calibrated else "train",
        "probabilities": _shares(baseline.reference),
        "train_probabilities": _shares(baseline.train_prior),
    }


def _report(
    data: TrainingData,
    model: TrainedClassifier,
    baseline: Baseline,
    splits: dict[str, Any],
    selection: dict[str, Any],
    fit_problems: tuple[str, ...],
) -> dict[str, Any]:
    method = model.spec.calibration
    notes = list(model.calibrator.notes)
    if method is not CalibrationMethod.NONE:
        notes.append("校準器是用驗證集配適的，所以驗證集「校準後」的指標偏樂觀；結論請看測試集")
    return {
        "task": model.spec.task.value,
        "classes": [name.value for name in CLASSES],
        "feature_count": len(data.feature_names),
        "sample_counts": {name: len(data.split(name)) for name in SPLIT_ORDER},
        "baseline": _baseline_section(baseline, method),
        "calibration": {
            "method": method.value,
            "fitted_on": None if method is CalibrationMethod.NONE else "validation",
            "parameters": model.calibrator.to_dict()["per_class"],
        },
        "splits": splits,
        "selection": selection,
        "notes": notes,
        "warnings": _warnings(data, splits, model, fit_problems),
        "verdict": _verdict(splits["test"]),
    }


def train_classifier(spec: TrainingSpec, data: TrainingData) -> ClassifierResult:
    """訓練、校準並評估一個分類模型。"""
    estimator, present, fit_problems = _fit_estimator(spec, data.train)
    uncalibrated = TrainedClassifier(
        spec, data.feature_names, estimator, present, identity_calibrator()
    )
    calibrator = fit_calibrator(
        spec.calibration,
        uncalibrated.raw_probabilities(data.validation.features),
        data.validation.classes,
    )
    model = TrainedClassifier(spec, data.feature_names, estimator, present, calibrator)
    baseline = fit_baseline(spec, data)
    splits: dict[str, Any] = {}
    predictions: dict[str, np.ndarray] = {}
    for name in SPLIT_ORDER:
        splits[name], predictions[name] = _evaluate(model, data.split(name), baseline)
    selection = _selection(data, model, predictions[SELECTION_SPLIT])
    report = _report(data, model, baseline, splits, selection, fit_problems)
    return ClassifierResult(model, report, predictions)
