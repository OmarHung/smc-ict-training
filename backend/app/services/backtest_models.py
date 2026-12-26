"""回測的 AI 過濾：載入已登錄的模型，替每一個 Setup 算出分數（在 worker 內進行）。

模型只是多一道門檻——分數不夠的 Setup 不交易；它不能放行規則或風險檢查沒有通過的 Setup
（見 `modules/decision`）。模型能不能用在這次回測上的規則見 `backtest_model_rules.py`。

分數的意義：分類模型是校準後的停利機率；迴歸模型是預測的淨損益（R）。
特徵只用 Setup 成立當下的值（由 `generate_signals` 產生，與資料集建置是同一段程式）。
"""

import logging
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
from sqlalchemy.orm import Session

from app.models import DatasetVersion, ModelArtifact, ModelRecord
from app.modules.backtesting.config import AiFilter, BacktestSpec
from app.modules.backtesting.simulator import ModelFilter
from app.modules.backtesting.types import Signal
from app.modules.training.artifact import ArtifactError, deserialize
from app.modules.training.classifier import TrainedClassifier
from app.modules.training.metrics import TP_INDEX
from app.modules.training.regressor import TrainedRegressor
from app.modules.training.samples import PRIMARY_TARGET
from app.modules.training.spec import TrainingTask
from app.services.backtest_model_rules import (
    ModelFilterError,
    in_sample_from,
    model_name,
    model_problem,
    model_warnings,
    out_of_sample_from,
)

VARIANT_PREFIX = "ai:"
NAME_SHOWN = 64

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, eq=False)
class LoadedModel:
    """一個已載入、確認過可以用在這次回測上的模型。"""

    filter: AiFilter
    model_id: uuid.UUID
    name: str
    """`<名稱> v<版本>`。"""
    task: TrainingTask
    feature_names: tuple[str, ...]
    predictor: TrainedClassifier | TrainedRegressor
    out_of_sample_from: datetime | None
    """這個時刻之後成立的 Setup，模型在訓練與校準時都沒有看過（資料集測試段的起點）。
    不知道界線時是 None。"""
    in_sample_from: datetime | None
    """在這個時刻之前成立的 Setup，模型也沒有看過（訓練資料開始之前，留了間隔）。
    不知道時是 None：`out_of_sample_from` 之前的一律當作看過。"""
    warnings: tuple[str, ...]

    @property
    def variant(self) -> str:
        return f"{VARIANT_PREFIX}{self.model_id}"

    @property
    def label(self) -> str:
        return f"規則 + {self.name}（分數 ≥ {self.filter.threshold:g}）"


def _load_predictor(session: Session, model: ModelRecord) -> TrainedClassifier | TrainedRegressor:
    name = model_name(model)
    artifact = session.get(ModelArtifact, model.id)
    if artifact is None:
        raise ModelFilterError(f"模型 {name} 沒有模型檔，無法載入")
    try:
        predictor = deserialize(artifact.content, model.artifact_checksum, model.library_versions)
    except ArtifactError as exc:
        raise ModelFilterError(f"模型 {name} 無法載入：{exc}") from exc
    except ImportError as exc:
        # 例外的原文常帶著安裝路徑；失敗的原因不需要登入就讀得到，所以原文只寫進日誌
        logger.exception("載入模型 %s 時缺少套件", name)
        raise ModelFilterError(
            f"模型 {name} 無法載入：這個環境缺少模型需要的套件，詳細內容請查看 worker 日誌"
        ) from exc
    if not isinstance(predictor, TrainedClassifier | TrainedRegressor):
        raise ModelFilterError(f"模型 {name} 的模型檔不是本系統訓練出來的格式")
    if tuple(predictor.feature_names) != tuple(model.feature_names):
        raise ModelFilterError(f"模型 {name} 的模型檔與登錄的特徵清單不一致，拒絕使用")
    return predictor


def _load_model(session: Session, spec: BacktestSpec, item: AiFilter) -> LoadedModel:
    model = session.get(ModelRecord, uuid.UUID(item.model_id))
    if model is None:
        raise ModelFilterError(f"找不到模型 {item.model_id}")
    version = session.get(DatasetVersion, model.dataset_version_id)
    problem = model_problem(spec, item, model, version)
    if problem or version is None:
        raise ModelFilterError(problem or "找不到模型訓練用的資料集版本")
    cutoff, since = out_of_sample_from(version), in_sample_from(version, spec)
    return LoadedModel(
        filter=item,
        model_id=model.id,
        name=model_name(model),
        task=TrainingTask(model.task),
        feature_names=tuple(model.feature_names),
        predictor=_load_predictor(session, model),
        out_of_sample_from=cutoff,
        in_sample_from=since,
        warnings=model_warnings(spec, model, version, cutoff, since),
    )


def load_models(session: Session, spec: BacktestSpec) -> tuple[LoadedModel, ...]:
    """載入回測設定裡的每一個模型；任何一個不能用就丟出 `ModelFilterError`。"""
    return tuple(_load_model(session, spec, item) for item in spec.ai_filters)


# ---- 評分 ----
def _feature_row(signal: Signal, names: Sequence[str]) -> list[float]:
    features = signal.features or {}
    row: list[float] = []
    for name in names:
        value: Any = features.get(name)
        if value is None:
            row.append(math.nan)
            continue
        is_number = isinstance(value, int | float) and not isinstance(value, bool)
        if not is_number or not math.isfinite(value):
            raise ModelFilterError(
                f"Setup {signal.setup.setup_id} 的特徵 {name[:NAME_SHOWN]} "
                "不是有限的數值（也不是空值）"
            )
        row.append(float(value))
    return row


def _predict(model: LoadedModel, matrix: np.ndarray) -> np.ndarray:
    if isinstance(model.predictor, TrainedClassifier):
        return np.asarray(model.predictor.probabilities(matrix)[:, TP_INDEX], dtype=np.float64)
    return np.asarray(model.predictor.predict(matrix)[PRIMARY_TARGET], dtype=np.float64)


def score_signals(model: LoadedModel, signals: Sequence[Signal]) -> tuple[ModelFilter, list[str]]:
    """替每一個有特徵的 Setup 算出分數，回傳（過濾, 提醒）。

    沒有特徵的 Setup（規則引擎判定不成立的）沒有分數；模型輸出不是有限數值的也當作沒有分數。
    沒有分數的 Setup 不會通過模型門檻。
    """
    scored = [signal for signal in signals if signal.features is not None]
    scores: dict[str, float | None] = {}
    notes: list[str] = []
    if scored:
        matrix = np.array(
            [_feature_row(signal, model.feature_names) for signal in scored], dtype=np.float64
        )
        predicted = _predict(model, matrix)
        for signal, value in zip(scored, predicted, strict=True):
            scores[signal.setup.setup_id] = float(value) if math.isfinite(value) else None
        unusable = sum(1 for value in scores.values() if value is None)
        if unusable:
            notes.append(
                f"{model.name} 對 {unusable} 個 Setup 的輸出不是有限的數值；"
                "這些 Setup 當作沒有通過模型門檻。"
            )
    return ModelFilter(model.name, model.filter.threshold, scores), notes
