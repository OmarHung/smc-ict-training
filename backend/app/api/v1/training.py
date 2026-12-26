"""Training API：建立訓練工作、查詢進度，以及建立時可以選的設定。

訓練在 worker 內進行；成功之後會登錄一個模型（見 `/models`）。新模型一律是「未使用」。
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.v1.params import Db
from app.core.jobs import JobStatus
from app.core.security import require_admin
from app.schemas.common import ApiResponse, ok
from app.schemas.training import TrainingJobOut, TrainingJobRequest, TrainingOptionsOut
from app.services import training_api
from app.services.job_dispatch import JobDispatcher, get_job_dispatcher

router = APIRouter(prefix="/training", tags=["training"])

DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200


@router.get(
    "/options",
    response_model=ApiResponse[TrainingOptionsOut],
    summary="可以選的演算法、超參數的範圍與預設值、啟用門檻",
)
async def get_options() -> ApiResponse[TrainingOptionsOut]:
    return ok(training_api.training_options())


@router.post(
    "/jobs",
    response_model=ApiResponse[TrainingJobOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="建立訓練工作（背景執行）",
)
async def create_job(
    payload: TrainingJobRequest,
    request: Request,
    db: Db,
    actor: Annotated[str, Depends(require_admin)],
    dispatch: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
) -> ApiResponse[TrainingJobOut]:
    """立即回傳已建立的工作；實際訓練在 worker 內進行，進度請查詢 `/training/jobs/{job_id}`。"""
    job = await training_api.request_training(
        db,
        payload,
        actor=actor,
        request_ip=request.client.host if request.client else None,
        dispatch=dispatch,
    )
    return ok(job)


@router.post(
    "/jobs/{job_id}/retry",
    response_model=ApiResponse[TrainingJobOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="重新執行沒有完成的訓練",
)
async def retry_job(
    job_id: uuid.UUID,
    request: Request,
    db: Db,
    actor: Annotated[str, Depends(require_admin)],
    dispatch: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
) -> ApiResponse[TrainingJobOut]:
    """失敗、卡在等待或執行中的訓練可以再交給 worker 一次；已完成的不行（409）。"""
    job = await training_api.retry_training(
        db,
        job_id,
        actor=actor,
        request_ip=request.client.host if request.client else None,
        dispatch=dispatch,
    )
    return ok(job)


@router.get("/jobs", response_model=ApiResponse[list[TrainingJobOut]], summary="訓練工作清單")
async def list_jobs(
    db: Db,
    job_status: Annotated[JobStatus | None, Query(alias="status")] = None,
    dataset_version_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> ApiResponse[list[TrainingJobOut]]:
    jobs = await training_api.list_jobs(
        db, job_status=job_status, dataset_version_id=dataset_version_id, limit=limit
    )
    return ok(jobs)


@router.get(
    "/jobs/{job_id}",
    response_model=ApiResponse[TrainingJobOut],
    summary="單一訓練工作的狀態、階段、完整設定與訓練出來的模型",
)
async def get_job(job_id: uuid.UUID, db: Db) -> ApiResponse[TrainingJobOut]:
    return ok(await training_api.get_job(db, job_id))
