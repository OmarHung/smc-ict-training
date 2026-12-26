"""把訓練的結果登錄成模型：模型本身、模型檔、各段的指標與每筆 Setup 的預測。

全部寫在呼叫端的交易裡（不 commit）：任何一步失敗，這個模型就完全不存在。
"""

import math
import uuid
from collections.abc import Mapping
from typing import Any

import numpy as np
from sqlalchemy.orm import Session

from app.models import DatasetVersion, ModelArtifact, ModelRecord, TrainingJob
from app.modules.training.artifact import checksum, library_versions
from app.modules.training.classifier import ClassifierResult
from app.modules.training.explain import Explanation
from app.modules.training.gates import evaluate_gates
from app.modules.training.metrics import TP_INDEX
from app.modules.training.ranking import SL_INDEX, confidence, risk_score
from app.modules.training.regressor import PRIMARY_TARGET, RegressorResult
from app.modules.training.samples import CLASSES, SPLIT_ORDER, OutcomeClass, TrainingData
from app.repositories.training import next_model_version, write_evaluations, write_predictions
from app.services.training_jobs import TrainingJobError
from app.services.training_source import TrainingSource

SPLITS_KEY = "splits"
EXPLAINED_SPLIT = "test"
"""模型解釋是在測試集上做的，所以只有測試集的預測帶有各特徵的貢獻。"""
TIMEOUT_INDEX = CLASSES.index(OutcomeClass.TIMEOUT)
_EMPTY_PREDICTION: dict[str, Any] = {
    "probability_tp": None,
    "probability_sl": None,
    "probability_timeout": None,
    "risk_score": None,
    "confidence": None,
    "expected_r": None,
    "expected_mfe_r": None,
    "expected_mae_r": None,
    "expected_bars_held": None,
    "contributions": None,
}
_EXPECTED_COLUMNS = {
    "realized_r_net": "expected_r",
    "mfe_r": "expected_mfe_r",
    "mae_r": "expected_mae_r",
    "bars_held": "expected_bars_held",
}

type TrainingResult = ClassifierResult | RegressorResult


def json_safe(value: Any) -> Any:
    """轉成可以存成 JSON 的內容：numpy 的數值變成一般的數值，不是有限的數值變成空值。"""
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return json_safe(value.tolist())
    if isinstance(value, np.generic):
        return json_safe(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _require_finite(values: np.ndarray, what: str) -> None:
    if not np.isfinite(values).all():
        raise TrainingJobError(f"模型輸出的{what}含有不是有限數值的內容，沒有登錄這個模型")


def _base_row(
    model_id: uuid.UUID, source: TrainingSource, split: str, setup_id: str, explanation: Explanation
) -> dict[str, Any]:
    contributions = explanation.rows.get(setup_id) if split == EXPLAINED_SPLIT else None
    return {
        **_EMPTY_PREDICTION,
        "model_id": model_id,
        "setup_ref": source.setup_refs[setup_id],
        "split": split,
        "contributions": json_safe(contributions),
    }


def _classifier_rows(
    model_id: uuid.UUID,
    data: TrainingData,
    result: ClassifierResult,
    source: TrainingSource,
    explanation: Explanation,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name in SPLIT_ORDER:
        probabilities = result.predictions[name]
        _require_finite(probabilities, "機率")
        risks, certainty = risk_score(probabilities), confidence(probabilities)
        for index, sample in enumerate(data.split(name).samples):
            row = probabilities[index]
            rows.append(
                {
                    **_base_row(model_id, source, name, sample.setup_id, explanation),
                    "setup_score": float(row[TP_INDEX]),
                    "probability_tp": float(row[TP_INDEX]),
                    "probability_sl": float(row[SL_INDEX]),
                    "probability_timeout": float(row[TIMEOUT_INDEX]),
                    "risk_score": float(risks[index]),
                    "confidence": float(certainty[index]),
                }
            )
    return rows


def _regressor_rows(
    model_id: uuid.UUID,
    data: TrainingData,
    result: RegressorResult,
    source: TrainingSource,
    explanation: Explanation,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name in SPLIT_ORDER:
        predicted = result.predictions[name]
        for values in predicted.values():
            _require_finite(values, "預測值")
        for index, sample in enumerate(data.split(name).samples):
            expected = {
                column: float(predicted[target][index])
                for target, column in _EXPECTED_COLUMNS.items()
            }
            rows.append(
                {
                    **_base_row(model_id, source, name, sample.setup_id, explanation),
                    **expected,
                    "setup_score": float(predicted[PRIMARY_TARGET][index]),
                }
            )
    return rows


def prediction_rows(
    model_id: uuid.UUID,
    data: TrainingData,
    result: TrainingResult,
    source: TrainingSource,
    explanation: Explanation,
) -> list[dict[str, Any]]:
    """每一筆有成交的樣本一列預測，連回資料庫裡的那一筆 Setup。"""
    if isinstance(result, ClassifierResult):
        return _classifier_rows(model_id, data, result, source, explanation)
    return _regressor_rows(model_id, data, result, source, explanation)


def _model_record(
    session: Session,
    job: TrainingJob,
    version: DatasetVersion,
    report: Mapping[str, Any],
    explanation: Explanation,
    payload: bytes,
    feature_names: tuple[str, ...],
) -> ModelRecord:
    verdict = report["verdict"]
    return ModelRecord(
        id=uuid.uuid4(),
        training_job_id=job.id,
        dataset_version_id=version.id,
        name=job.name,
        version=next_model_version(session, job.name),
        task=job.task,
        algorithm=job.algorithm,
        spec=job.spec,
        spec_fingerprint=job.spec_fingerprint,
        training_version=job.training_version,
        feature_version=version.feature_version,
        dataset_versions={
            "rule": version.rule_version,
            "setup": version.setup_version,
            "feature": version.feature_version,
            "label": version.label_version,
            "dataset": version.dataset_version,
        },
        dataset_checksum=version.content_checksum,
        feature_names=list(feature_names),
        library_versions=library_versions(),
        artifact_checksum=checksum(payload),
        artifact_size=len(payload),
        report={key: value for key, value in report.items() if key != SPLITS_KEY},
        explanation=json_safe(explanation.summary),
        # 門檻用完整的報告判斷（含各段的指標）
        gates=evaluate_gates(report).to_dict(),
        beats_baseline=bool(verdict["beats_baseline"]),
        summary=str(verdict["summary"]),
        is_active=False,  # 啟用只能由管理員明確操作，訓練完成不會自動啟用
        created_by=job.requested_by,
    )


def store_model(
    session: Session,
    job: TrainingJob,
    version: DatasetVersion,
    *,
    data: TrainingData,
    result: TrainingResult,
    source: TrainingSource,
    explanation: Explanation,
    payload: bytes,
) -> ModelRecord:
    """登錄模型。新模型一律是「未使用」；要使用它必須另外通過啟用的檢查。"""
    report = json_safe(result.report)
    model = _model_record(session, job, version, report, explanation, payload, data.feature_names)
    session.add(model)
    session.flush()
    session.add(ModelArtifact(model_id=model.id, content=payload))
    write_evaluations(session, model.id, report[SPLITS_KEY], report["sample_counts"])
    write_predictions(session, prediction_rows(model.id, data, result, source, explanation))
    session.flush()
    return model
