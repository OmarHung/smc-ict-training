"""演算法：把訓練設定轉成尚未訓練的模型。

- 重量級的套件（scikit-learn、XGBoost、LightGBM）在用到時才載入，
  API 行程不需要為了驗證設定而載入它們。
- 所有模型都固定亂數種子、單執行緒，同樣的資料與設定會訓練出同樣的模型。
- 缺值的處理：XGBoost、LightGBM、Random Forest 自己會處理缺值（不補值）；
  Logistic Regression 先以**訓練集**的中位數補值並加上「是否缺值」的欄位，再標準化。
  補值與標準化的參數只由訓練集決定，驗證集與測試集只是套用。
"""

import importlib.util
import warnings
from collections.abc import Callable
from typing import Any

import numpy as np

from app.modules.training.spec import Algorithm, TrainingSpec

LINEAR_MODEL_STEP = "model"
IMPUTER_STEP = "impute"
SCALER_STEP = "scale"
SINGLE_THREAD = 1
NOT_CONVERGED = (
    "模型的最佳化在迭代次數上限內沒有收斂：係數不是最佳解。"
    "請提高 max_iter，或檢查特徵有沒有極端的數值"
)
_PACKAGES = {Algorithm.XGBOOST: "xgboost", Algorithm.LIGHTGBM: "lightgbm"}
"""需要額外套件的演算法（其餘的只用 scikit-learn）。"""


class AlgorithmUnavailableError(RuntimeError):
    """這個環境無法使用某個演算法（套件沒有安裝，或它需要的系統函式庫不存在）。"""


def _lightgbm() -> Any:
    try:
        import lightgbm
    except (ImportError, OSError) as exc:
        raise AlgorithmUnavailableError(
            "LightGBM 無法載入。macOS 需要 OpenMP 函式庫（libomp）：請用 `make` 的指令啟動，"
            "或參考 docs/training/ML_TRAINING.md 的說明"
        ) from exc
    return lightgbm


def _xgboost() -> Any:
    try:
        import xgboost
    except (ImportError, OSError) as exc:
        raise AlgorithmUnavailableError("XGBoost 無法載入") from exc
    return xgboost


def _linear_pipeline(spec: TrainingSpec) -> Any:
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    model = LogisticRegression(
        alpha=spec.params["alpha"], max_iter=int(spec.params["max_iter"]), random_state=spec.seed
    )
    return Pipeline(
        [
            # 整欄都沒有值的特徵保留下來（補 0），輸出的欄位才能對回原本的特徵
            (
                IMPUTER_STEP,
                SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
            ),
            (SCALER_STEP, StandardScaler()),
            (LINEAR_MODEL_STEP, model),
        ]
    )


def _forest_params(spec: TrainingSpec) -> dict[str, Any]:
    return {
        "n_estimators": int(spec.params["n_estimators"]),
        "max_depth": int(spec.params["max_depth"]),
        "min_samples_leaf": int(spec.params["min_samples_leaf"]),
        "max_features": spec.params["max_features"],
        "random_state": spec.seed,
        "n_jobs": SINGLE_THREAD,
    }


def _boosting_params(spec: TrainingSpec) -> dict[str, Any]:
    return {
        "n_estimators": int(spec.params["n_estimators"]),
        "max_depth": int(spec.params["max_depth"]),
        "learning_rate": spec.params["learning_rate"],
        "subsample": spec.params["subsample"],
        "colsample_bytree": spec.params["colsample_bytree"],
        "reg_lambda": spec.params["reg_lambda"],
        "random_state": spec.seed,
        "n_jobs": SINGLE_THREAD,
    }


def _xgboost_params(spec: TrainingSpec) -> dict[str, Any]:
    return {
        **_boosting_params(spec),
        "min_child_weight": spec.params["min_child_weight"],
        "tree_method": "hist",
    }


def _lightgbm_params(spec: TrainingSpec) -> dict[str, Any]:
    return {
        **_boosting_params(spec),
        "num_leaves": int(spec.params["num_leaves"]),
        "min_child_samples": int(spec.params["min_child_samples"]),
        # subsample 要搭配 subsample_freq 才會生效
        "subsample_freq": 1,
        "deterministic": True,
        "force_row_wise": True,
        "verbose": -1,
    }


def _forest_classifier(spec: TrainingSpec) -> Any:
    from sklearn.ensemble import RandomForestClassifier

    return RandomForestClassifier(**_forest_params(spec))


def _forest_regressor(spec: TrainingSpec) -> Any:
    from sklearn.ensemble import RandomForestRegressor

    return RandomForestRegressor(**_forest_params(spec))


_CLASSIFIERS: dict[Algorithm, Callable[[TrainingSpec], Any]] = {
    Algorithm.LOGISTIC_REGRESSION: _linear_pipeline,
    Algorithm.RANDOM_FOREST: _forest_classifier,
    Algorithm.XGBOOST: lambda spec: _xgboost().XGBClassifier(**_xgboost_params(spec)),
    Algorithm.LIGHTGBM: lambda spec: _lightgbm().LGBMClassifier(**_lightgbm_params(spec)),
}
_REGRESSORS: dict[Algorithm, Callable[[TrainingSpec], Any]] = {
    Algorithm.RANDOM_FOREST: _forest_regressor,
    Algorithm.XGBOOST: lambda spec: _xgboost().XGBRegressor(**_xgboost_params(spec)),
    Algorithm.LIGHTGBM: lambda spec: _lightgbm().LGBMRegressor(**_lightgbm_params(spec)),
}
_LOADERS: dict[Algorithm, Callable[[], Any]] = {
    Algorithm.XGBOOST: _xgboost,
    Algorithm.LIGHTGBM: _lightgbm,
}


def build_classifier(spec: TrainingSpec) -> Any:
    return _CLASSIFIERS[spec.algorithm](spec)


def build_regressor(spec: TrainingSpec) -> Any:
    return _REGRESSORS[spec.algorithm](spec)


def missing_package(algorithm: Algorithm) -> str | None:
    """`algorithm` 需要、但這個環境沒有安裝的套件名稱；有安裝（或不需要額外套件）時是 `None`。

    只查詢套件在不在，不載入它：API 行程用這個判斷，不需要為此載入整個套件。
    套件有安裝但載入失敗（例如缺少系統函式庫）要到訓練時才會發現。
    """
    package = _PACKAGES.get(algorithm)
    if package is None or importlib.util.find_spec(package) is not None:
        return None
    return package


def unavailable_reason(algorithm: Algorithm) -> str | None:
    """這個環境不能使用 `algorithm` 的原因；可以使用時是 `None`。"""
    loader = _LOADERS.get(algorithm)
    if loader is None:
        return None
    try:
        loader()
    except AlgorithmUnavailableError as exc:
        return str(exc)
    return None


def is_linear(estimator: Any) -> bool:
    return hasattr(estimator, "named_steps") and LINEAR_MODEL_STEP in estimator.named_steps


def fit(
    estimator: Any, features: np.ndarray, target: np.ndarray, weights: np.ndarray
) -> tuple[str, ...]:
    """訓練模型，回傳訓練過程中發現的問題（沒有問題時是空的）。

    樣本權重只影響最後的模型本身，不影響補值與標準化。
    最佳化沒有收斂時模型仍然可以用，但係數不是最佳解：這件事要寫進評估報告，不能只留在日誌裡。
    """
    from sklearn.exceptions import ConvergenceWarning

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        if is_linear(estimator):
            estimator.fit(features, target, **{f"{LINEAR_MODEL_STEP}__sample_weight": weights})
        else:
            estimator.fit(features, target, sample_weight=weights)
    problems: list[str] = []
    for item in caught:
        if issubclass(item.category, ConvergenceWarning):
            problems.append(NOT_CONVERGED)
        else:  # 其他警告照原樣發出，不在這裡吞掉
            warnings.warn_explicit(item.message, item.category, item.filename, item.lineno)
    return tuple(dict.fromkeys(problems))
