"""模型訓練的 Celery 工作。"""

import logging
import uuid
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.jobs import JobStatus
from app.database.session import get_session_factory
from app.models import ModelRecord
from app.modules.training.tracking import build_tracker
from app.services.training_jobs import (
    TRAIN_MODEL_TASK,
    TrainingAlreadyRunningError,
    TrainingJobError,
    fail_interrupted_training,
)
from app.services.training_run import train_model
from app.services.training_tracking import log_model
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# 訓練只在各階段之間檢查時間；卡在某個階段裡（例如一個很大的模型）時由這兩個上限接手。
# 被硬性上限強制結束的訓練會停在 running，worker 下次啟動時由 `recover_interrupted_training` 處理。
HARD_LIMIT_GRACE_SECONDS = 300
# 軟性上限先到：在工作裡丟出例外，讓它照一般失敗的流程 rollback 並留下訊息。
SOFT_LIMIT_GRACE_SECONDS = 60


def _record_tracking(session: Session, job_id: uuid.UUID, settings: Settings) -> None:
    """訓練成功之後記到追蹤伺服器。任何錯誤都只記錄下來：模型已經登錄，不能因此變成失敗。"""
    try:
        tracker = build_tracker(settings.mlflow_uri, settings.mlflow_experiment_name)
        log_model(session, job_id, tracker)
    except Exception:
        session.rollback()
        logger.exception("訓練工作 %s 的模型無法記錄到追蹤伺服器", job_id)


def _result(session: Session, job_id: str, status: str) -> dict[str, Any]:
    model = session.scalar(
        select(ModelRecord).where(ModelRecord.training_job_id == uuid.UUID(job_id))
    )
    if model is None:
        return {"training_job_id": job_id, "status": status}
    return {
        "training_job_id": job_id,
        "status": status,
        "model_id": str(model.id),
        "model": f"{model.name} v{model.version}",
        "beats_baseline": model.beats_baseline,
        "gates_passed": bool(model.gates.get("passed")),
        "mlflow_run_id": model.mlflow_run_id,
    }


@celery_app.task(
    name=TRAIN_MODEL_TASK,
    soft_time_limit=get_settings().training_time_limit_seconds + SOFT_LIMIT_GRACE_SECONDS,
    time_limit=get_settings().training_time_limit_seconds + HARD_LIMIT_GRACE_SECONDS,
)
def train_model_task(job_id: str) -> dict[str, Any]:
    """執行一個訓練工作。訓練是確定性的運算，失敗不會自動重試（重試的結果一樣）。"""
    settings = get_settings()
    session = get_session_factory()()
    try:
        try:
            job = train_model(
                session,
                uuid.UUID(job_id),
                max_samples=settings.training_max_samples,
                time_limit_seconds=settings.training_time_limit_seconds,
                stop_errors=(SoftTimeLimitExceeded,),
            )
        except TrainingAlreadyRunningError:
            # 訊息被重新投遞，但原本的執行者還在工作：不重複執行
            logger.warning("訓練工作 %s 已在執行中，略過這次投遞", job_id)
            return {"training_job_id": job_id, "status": "skipped"}
        except TrainingJobError as exc:
            # 可預期的失敗（例如樣本不足）已經寫進工作紀錄，不需要再當成 task 錯誤
            return {"training_job_id": job_id, "status": "failed", "error": str(exc)}
        if job.status == JobStatus.SUCCEEDED.value:
            _record_tracking(session, job.id, settings)
        return _result(session, job_id, job.status)
    finally:
        session.close()


def recover_interrupted_training() -> None:
    """worker 啟動時：把上次訓練到一半就中斷的工作標成失敗。

    這只是讓狀態如實反映，任何錯誤都只記錄下來，不可以讓 worker 因此起不來。
    """
    try:
        session = get_session_factory()()
    except Exception:
        logger.exception("無法檢查中斷的訓練：建立資料庫連線失敗")
        return
    try:
        fail_interrupted_training(session)
    except Exception:
        logger.exception("檢查中斷的訓練時發生錯誤")
    finally:
        session.close()


@worker_ready.connect
def _on_worker_ready(**_: Any) -> None:
    recover_interrupted_training()
