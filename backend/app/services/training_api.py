"""Training API 的應用層流程（async）。只做查詢、建立與派送訓練，不在 API 行程內訓練。"""

import uuid
from typing import Any

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError
from app.core.jobs import JobStatus
from app.models import DatasetVersion, FeatureDataset, TrainingJob
from app.modules.training.algorithms import missing_package
from app.modules.training.gates import MAX_CALIBRATION_ERROR, MIN_TEST_SAMPLES
from app.modules.training.samples import MIN_EVALUATION_SAMPLES, MIN_TRAIN_SAMPLES
from app.modules.training.spec import (
    ALGORITHMS_BY_TASK,
    DEFAULT_SEED,
    PARAM_SPECS,
    TRAINING_VERSION,
    Algorithm,
    CalibrationMethod,
    ClassWeight,
    TrainingSpec,
    TrainingTask,
)
from app.modules.training.spec_io import spec_from_dict
from app.repositories.datasets import versions_stmt
from app.repositories.training import jobs_stmt
from app.schemas.training import (
    AlgorithmOptionOut,
    DatasetRefOut,
    ParamOptionOut,
    TrainingJobOut,
    TrainingJobRequest,
    TrainingOptionsOut,
)
from app.services.audit import record_audit
from app.services.job_dispatch import JobDispatcher, dispatch_all
from app.services.job_runner import reopen_if_stopped
from app.services.training_jobs import TRAIN_MODEL_TASK, create_training_job, dataset_problem

TRAIN_AUDIT_ACTION = "training.job.request"
RETRY_AUDIT_ACTION = "training.job.retry"
UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_CONTENT
JOB_DESCRIPTION = "模型訓練"
# 這些狀態的工作才顯示階段：執行中是目前的階段，失敗是失敗當下的階段
_STAGE_SHOWN = frozenset({JobStatus.RUNNING.value, JobStatus.FAILED.value})


def dataset_ref(version: DatasetVersion, dataset: FeatureDataset) -> DatasetRefOut:
    return DatasetRefOut(id=version.id, name=dataset.name, version=version.version)


def _job_out(
    job: TrainingJob, version: DatasetVersion, dataset: FeatureDataset, model_id: uuid.UUID | None
) -> TrainingJobOut:
    return TrainingJobOut(
        id=job.id,
        status=job.status,
        stage=job.stage if job.status in _STAGE_SHOWN else None,
        name=job.name,
        task=job.task,
        algorithm=job.algorithm,
        dataset=dataset_ref(version, dataset),
        spec=job.spec,
        spec_fingerprint=job.spec_fingerprint,
        training_version=job.training_version,
        model_id=model_id,
        attempts=job.attempts or 0,
        error_message=job.error_message,
        requested_by=job.requested_by,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


# ---- 建立 ----
def _parse_spec(request: TrainingJobRequest) -> TrainingSpec:
    try:
        spec = spec_from_dict(request.spec)
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc
    package = missing_package(spec.algorithm)
    if package:
        raise AppError(
            "ALGORITHM_UNAVAILABLE",
            f"這個環境沒有安裝 {package}，不能使用 {spec.algorithm.value}",
            status_code=UNPROCESSABLE,
        )
    return spec


async def _require_dataset(
    db: AsyncSession, version_id: uuid.UUID
) -> tuple[DatasetVersion, FeatureDataset]:
    """要用來訓練的資料集版本：必須存在、已經建好，而且內容可以用。"""
    row = (await db.execute(versions_stmt().where(DatasetVersion.id == version_id))).first()
    if row is None:
        raise NotFoundError(f"找不到資料集版本 {version_id}")
    version, dataset = row
    problem = dataset_problem(version)
    if problem is None:
        return version, dataset
    if version.status != JobStatus.SUCCEEDED.value:
        raise AppError("DATASET_NOT_READY", problem, status_code=status.HTTP_409_CONFLICT)
    raise AppError("DATASET_NOT_USABLE", problem, status_code=UNPROCESSABLE)


async def request_training(
    db: AsyncSession,
    request: TrainingJobRequest,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> TrainingJobOut:
    """驗證 → 建立訓練工作並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    spec = _parse_spec(request)
    version, dataset = await _require_dataset(db, request.dataset_version_id)
    try:
        job = await db.run_sync(
            lambda session: create_training_job(
                session, name=request.name, version=version, spec=spec, requested_by=actor
            )
        )
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc
    record_audit(
        db,
        actor=actor,
        action=TRAIN_AUDIT_ACTION,
        target_type="training_job",
        target_id=str(job.id),
        request_ip=request_ip,
        detail={
            "name": job.name,
            "task": job.task,
            "algorithm": job.algorithm,
            "dataset_version_id": str(version.id),
            "dataset": f"{dataset.name} v{version.version}",
            "spec_fingerprint": job.spec_fingerprint,
        },
    )
    await db.commit()  # worker 必須看得到工作紀錄才能派送

    await dispatch_all(db, [job], TRAIN_MODEL_TASK, dispatch, description=JOB_DESCRIPTION)
    return _job_out(job, version, dataset, None)


async def retry_training(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> TrainingJobOut:
    """把沒有完成的訓練再交給 worker 一次。

    - failed：改回 pending、清掉錯誤訊息，再派送。
    - running 但沒有執行者（worker 在中途停止、還沒重啟）：同樣改回 pending 再派送。
    - pending，或真的還在訓練中：只重新派送，狀態交給 worker 決定（同一個工作同時只會有
      一個執行者；多送的訊息不會造成重複執行）。
    - succeeded：模型已經登錄，不會重新訓練；要換設定或資料，請建立新的工作。
    """
    row = (
        await db.execute(
            jobs_stmt().where(TrainingJob.id == job_id).with_for_update(of=TrainingJob)
        )
    ).first()
    if row is None:
        raise NotFoundError(f"找不到訓練工作 {job_id}")
    job, version, dataset, model_id = row
    if job.status == JobStatus.SUCCEEDED.value:
        raise AppError(
            "TRAINING_ALREADY_SUCCEEDED",
            f"訓練工作 {job_id} 已經完成，模型已登錄；要換設定或資料，請建立新的訓練工作",
            status_code=status.HTTP_409_CONFLICT,
        )
    audit_detail = await reopen_if_stopped(db, job)
    record_audit(
        db,
        actor=actor,
        action=RETRY_AUDIT_ACTION,
        target_type="training_job",
        target_id=str(job.id),
        request_ip=request_ip,
        detail=audit_detail,
    )
    await db.commit()

    await dispatch_all(db, [job], TRAIN_MODEL_TASK, dispatch, description=JOB_DESCRIPTION)
    return _job_out(job, version, dataset, model_id)


# ---- 查詢 ----
async def list_jobs(
    db: AsyncSession,
    *,
    job_status: JobStatus | None,
    dataset_version_id: uuid.UUID | None,
    limit: int,
) -> list[TrainingJobOut]:
    stmt = jobs_stmt().limit(limit)
    if job_status:
        stmt = stmt.where(TrainingJob.status == job_status.value)
    if dataset_version_id:
        stmt = stmt.where(TrainingJob.dataset_version_id == dataset_version_id)
    return [_job_out(*row) for row in await db.execute(stmt)]


async def get_job(db: AsyncSession, job_id: uuid.UUID) -> TrainingJobOut:
    row = (await db.execute(jobs_stmt().where(TrainingJob.id == job_id))).first()
    if row is None:
        raise NotFoundError(f"找不到訓練工作 {job_id}")
    return _job_out(*row)


# ---- 可以選的設定 ----
def _algorithm_option(algorithm: Algorithm) -> AlgorithmOptionOut:
    package = missing_package(algorithm)
    params: list[Any] = [
        ParamOptionOut(
            name=name,
            kind="integer" if spec.is_integer else "number",
            minimum=spec.minimum,
            maximum=spec.maximum,
            default=spec.default,
        )
        for name, spec in PARAM_SPECS[algorithm].items()
    ]
    return AlgorithmOptionOut(
        name=algorithm.value,
        tasks=[task.value for task, allowed in ALGORITHMS_BY_TASK.items() if algorithm in allowed],
        is_available=package is None,
        unavailable_reason=f"這個環境沒有安裝 {package}" if package else None,
        params=params,
    )


def training_options() -> TrainingOptionsOut:
    """建立訓練工作時可以選的內容（演算法、超參數的範圍與預設值），以及門檻與樣本數下限。"""
    return TrainingOptionsOut(
        training_version=TRAINING_VERSION,
        tasks=[task.value for task in TrainingTask],
        algorithms=[_algorithm_option(algorithm) for algorithm in Algorithm],
        calibration_methods=[method.value for method in CalibrationMethod],
        class_weights=[weight.value for weight in ClassWeight],
        default_calibration={
            TrainingTask.CLASSIFICATION.value: CalibrationMethod.SIGMOID.value,
            TrainingTask.REGRESSION.value: CalibrationMethod.NONE.value,
        },
        default_seed=DEFAULT_SEED,
        minimum_samples={
            "train": MIN_TRAIN_SAMPLES,
            "validation": MIN_EVALUATION_SAMPLES,
            "test": MIN_EVALUATION_SAMPLES,
        },
        gates={
            "min_test_samples": MIN_TEST_SAMPLES,
            "max_calibration_error": MAX_CALIBRATION_ERROR,
        },
    )
