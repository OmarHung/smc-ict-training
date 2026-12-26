"""模型訓練的資料存取：登錄模型時的寫入，以及訓練工作、模型與預測的查詢。

寫入都發生在呼叫端的交易裡：這裡不 commit，訓練失敗時整批內容會一起 rollback。
"""

import uuid
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from sqlalchemy import Select, func, insert, select, text
from sqlalchemy.orm import Session, defer

from app.models import (
    DatasetVersion,
    DetectedSetupRecord,
    FeatureDataset,
    LabelRecord,
    ModelEvaluation,
    ModelRecord,
    PredictionRecord,
    TradingSymbol,
    TrainingJob,
)

BATCH_SIZE = 1000
TEST_SPLIT = "test"
# 以名稱為鍵、交易結束時自動釋放的鎖：同名的模型同時登錄時依序取號
_NAME_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))")
# 清單用不到的大欄位
_MODEL_DETAIL_COLUMNS = (
    ModelRecord.spec,
    ModelRecord.report,
    ModelRecord.explanation,
    ModelRecord.feature_names,
    ModelRecord.library_versions,
)


def _batches(rows: Sequence[Mapping[str, Any]]) -> Iterator[Sequence[Mapping[str, Any]]]:
    for start in range(0, len(rows), BATCH_SIZE):
        yield rows[start : start + BATCH_SIZE]


# ---- 寫入 ----
def next_model_version(session: Session, name: str) -> int:
    """同名模型的下一個版本號。取號到交易結束之間，其他人不能替同一個名稱取號。"""
    session.execute(_NAME_LOCK, {"key": f"model-name:{name}"})
    latest = session.scalar(select(func.max(ModelRecord.version)).where(ModelRecord.name == name))
    return (latest or 0) + 1


def write_evaluations(
    session: Session,
    model_id: uuid.UUID,
    splits: Mapping[str, Any],
    sample_counts: Mapping[str, int],
) -> None:
    session.execute(
        insert(ModelEvaluation),
        [
            {
                "model_id": model_id,
                "split": name,
                "sample_count": sample_counts[name],
                "metrics": metrics,
            }
            for name, metrics in splits.items()
        ],
    )


def write_predictions(session: Session, rows: Sequence[Mapping[str, Any]]) -> None:
    for batch in _batches(rows):
        session.execute(insert(PredictionRecord), list(batch))


# ---- 查詢 ----
def jobs_stmt() -> Select[tuple[TrainingJob, DatasetVersion, FeatureDataset, uuid.UUID | None]]:
    """訓練工作、它的資料集版本，以及訓練出來的模型（還沒有時是 None），最新的在前。"""
    return (
        select(TrainingJob, DatasetVersion, FeatureDataset, ModelRecord.id)
        .join(DatasetVersion, DatasetVersion.id == TrainingJob.dataset_version_id)
        .join(FeatureDataset, FeatureDataset.id == DatasetVersion.dataset_id)
        .outerjoin(ModelRecord, ModelRecord.training_job_id == TrainingJob.id)
        .options(
            defer(DatasetVersion.statistics),
            defer(DatasetVersion.source_data),
            defer(DatasetVersion.quality),
            defer(DatasetVersion.recipe),
        )
        .order_by(TrainingJob.created_at.desc(), TrainingJob.id.desc())
    )


def models_stmt() -> Select[tuple[ModelRecord, DatasetVersion, FeatureDataset]]:
    """模型與它的資料集版本，最新的在前。"""
    return (
        select(ModelRecord, DatasetVersion, FeatureDataset)
        .join(DatasetVersion, DatasetVersion.id == ModelRecord.dataset_version_id)
        .join(FeatureDataset, FeatureDataset.id == DatasetVersion.dataset_id)
        .options(
            defer(DatasetVersion.statistics),
            defer(DatasetVersion.source_data),
            defer(DatasetVersion.quality),
            defer(DatasetVersion.recipe),
        )
        .order_by(ModelRecord.created_at.desc(), ModelRecord.id.desc())
    )


def model_list_stmt() -> Select[tuple[ModelRecord, DatasetVersion, FeatureDataset, Any]]:
    """清單用：不讀模型的大欄位，另外帶出測試集的指標（比較各模型時用）。"""
    base = models_stmt()
    return (
        base.add_columns(ModelEvaluation.metrics)
        .outerjoin(
            ModelEvaluation,
            (ModelEvaluation.model_id == ModelRecord.id) & (ModelEvaluation.split == TEST_SPLIT),
        )
        .options(*(defer(column) for column in _MODEL_DETAIL_COLUMNS))
    )


def evaluations_stmt(model_id: uuid.UUID) -> Select[tuple[ModelEvaluation]]:
    return (
        select(ModelEvaluation)
        .where(ModelEvaluation.model_id == model_id)
        .order_by(ModelEvaluation.id)
    )


def predictions_stmt(
    model_id: uuid.UUID, split: str | None
) -> Select[tuple[PredictionRecord, DetectedSetupRecord, str, LabelRecord]]:
    """模型的預測，連同那一筆 Setup、商品代號與實際的結果；分數高的在前。"""
    stmt = (
        select(PredictionRecord, DetectedSetupRecord, TradingSymbol.symbol, LabelRecord)
        .join(DetectedSetupRecord, DetectedSetupRecord.id == PredictionRecord.setup_ref)
        .join(TradingSymbol, TradingSymbol.id == DetectedSetupRecord.symbol_id)
        .join(LabelRecord, LabelRecord.setup_ref == DetectedSetupRecord.id)
        .where(PredictionRecord.model_id == model_id)
        .options(
            defer(DetectedSetupRecord.conditions),
            defer(DetectedSetupRecord.evidence),
        )
        .order_by(PredictionRecord.setup_score.desc(), PredictionRecord.id)
    )
    if split is not None:
        stmt = stmt.where(PredictionRecord.split == split)
    return stmt


def models_on_dataset_stmt(dataset_version_id: uuid.UUID, task: str) -> Select[tuple[int]]:
    """同一個資料集版本上訓練過幾個同類的模型——它們都用同一段測試集評估。"""
    return select(func.count()).where(
        ModelRecord.dataset_version_id == dataset_version_id, ModelRecord.task == task
    )
