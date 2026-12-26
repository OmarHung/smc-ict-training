"""把登錄好的模型記到追蹤伺服器（MLflow）。

在訓練的交易 commit **之後**才做：追蹤伺服器上的是副本，模型以本系統資料庫裡的為準。
所以追蹤失敗不影響訓練的結果，只會在模型上留下失敗的原因；也不會因為訓練失敗而在
追蹤伺服器上留下沒有對應模型的紀錄。
"""

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.locks import LockNotAcquiredError, advisory_lock, uuid_lock_key
from app.models import DatasetVersion, FeatureDataset, ModelArtifact, ModelRecord
from app.modules.training.tracking import (
    ExperimentTracker,
    NullTracker,
    TrackingRecord,
    flatten_metrics,
)
from app.repositories.training import evaluations_stmt

logger = logging.getLogger(__name__)

MODEL_FILE = "model.joblib"
REPORT_FILE = "report.json"
EXPLANATION_FILE = "explanation.json"
GATES_FILE = "gates.json"
SPLITS_KEY = "splits"


def full_report(session: Session, model: ModelRecord) -> dict[str, Any]:
    """完整的評估報告：模型上不分切分的部分，加上各段的指標。"""
    evaluations = session.scalars(evaluations_stmt(model.id)).all()
    return {**model.report, SPLITS_KEY: {row.split: row.metrics for row in evaluations}}


def _params(model: ModelRecord, dataset_name: str, dataset_number: int) -> dict[str, Any]:
    spec = model.spec
    settings = {key: value for key, value in spec.items() if key != "params"}
    hyper = {f"params.{key}": value for key, value in spec.get("params", {}).items()}
    return {
        **settings,
        **hyper,
        "dataset": f"{dataset_name} v{dataset_number}",
        "dataset_version_id": str(model.dataset_version_id),
        "dataset_checksum": model.dataset_checksum,
        "feature_version": model.feature_version,
        "feature_count": len(model.feature_names),
        **{f"dataset_versions.{key}": value for key, value in model.dataset_versions.items()},
        **{f"library.{key}": value for key, value in model.library_versions.items()},
    }


def _tags(model: ModelRecord) -> dict[str, str]:
    return {
        "model_id": str(model.id),
        "model_name": model.name,
        "model_version": str(model.version),
        "training_job_id": str(model.training_job_id),
        "task": model.task,
        "algorithm": model.algorithm,
        "spec_fingerprint": model.spec_fingerprint,
        "artifact_checksum": model.artifact_checksum,
        "beats_baseline": str(model.beats_baseline).lower(),
        "gates_passed": str(bool(model.gates.get("passed"))).lower(),
    }


def tracking_record(session: Session, model: ModelRecord) -> TrackingRecord:
    """模型在追蹤伺服器上的內容：設定、各段的指標、報告、解釋與模型檔。"""
    version = session.get_one(DatasetVersion, model.dataset_version_id)
    dataset = session.get_one(FeatureDataset, version.dataset_id)
    artifact = session.get_one(ModelArtifact, model.id)
    report = full_report(session, model)
    return TrackingRecord(
        run_name=f"{model.name}-v{model.version}",
        params=_params(model, dataset.name, version.version),
        metrics=flatten_metrics(report[SPLITS_KEY]),
        tags=_tags(model),
        documents={
            REPORT_FILE: report,
            EXPLANATION_FILE: model.explanation,
            GATES_FILE: model.gates,
        },
        files={MODEL_FILE: artifact.content},
    )


def log_model(session: Session, job_id: uuid.UUID, tracker: ExperimentTracker) -> None:
    """把訓練工作登錄的模型記到追蹤伺服器，並把結果（run id 或失敗的原因）寫回模型。

    沒有設定追蹤伺服器、這個工作沒有模型、或模型已經記錄過時，什麼都不做。
    記錄期間持有這個工作的 advisory lock：同一個工作的訊息被重複投遞時，
    第二個執行者拿不到鎖就略過，不會在第一個還在上傳的時候再記一筆。
    """
    if isinstance(tracker, NullTracker):
        return
    try:
        with advisory_lock(session, uuid_lock_key(job_id)):
            _log_once(session, job_id, tracker)
    except LockNotAcquiredError:
        logger.info("訓練工作 %s 的模型正由另一個執行者記錄到 MLflow，略過", job_id)


def _log_once(session: Session, job_id: uuid.UUID, tracker: ExperimentTracker) -> None:
    model = session.scalar(select(ModelRecord).where(ModelRecord.training_job_id == job_id))
    if model is None or model.mlflow_run_id is not None:
        return
    result = tracker.log(tracking_record(session, model))
    model.mlflow_run_id = result.run_id
    model.tracking_error = result.error
    session.commit()
    if result.is_logged:
        logger.info("模型 %s 已記錄到 MLflow run=%s", model.id, result.run_id)
