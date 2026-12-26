"""LLM 評估 API：用固定的題庫測目前設定的 LLM，成績只說明行為是否合格。

評估不會改變任何設定，也不會啟用或停用任何東西；要不要使用某個 LLM 由人決定。
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.v1.params import AppSettings, Db
from app.core.security import require_admin
from app.schemas.common import ApiResponse, ok
from app.schemas.evaluation import EvaluationDetailOut, EvaluationOut, EvaluationRequest
from app.services import evaluation_api
from app.services.job_dispatch import JobDispatcher, get_job_dispatcher

router = APIRouter(prefix="/agents/evaluations", tags=["agents"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
Admin = Annotated[str, Depends(require_admin)]
Dispatch = Annotated[JobDispatcher, Depends(get_job_dispatcher)]


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post(
    "",
    response_model=ApiResponse[EvaluationOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="建立 LLM 評估（背景執行，會呼叫 LLM）",
)
async def create_evaluation(
    payload: EvaluationRequest,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Admin,
    dispatch: Dispatch,
) -> ApiResponse[EvaluationOut]:
    """沒有啟用 LLM 時回 409；已經有一份在進行時回 429。"""
    created = await evaluation_api.request_evaluation(
        db, payload, settings=settings, actor=actor, request_ip=_ip(request), dispatch=dispatch
    )
    return ok(created)


@router.post(
    "/{evaluation_id}/retry",
    response_model=ApiResponse[EvaluationOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="接著做沒有完成的評估",
)
async def retry_evaluation(
    evaluation_id: uuid.UUID, request: Request, db: Db, actor: Admin, dispatch: Dispatch
) -> ApiResponse[EvaluationOut]:
    record = await evaluation_api.retry_evaluation(
        db, evaluation_id, actor=actor, request_ip=_ip(request), dispatch=dispatch
    )
    return ok(record)


@router.get("", response_model=ApiResponse[list[EvaluationOut]], summary="評估清單")
async def list_evaluations(
    db: Db, limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT
) -> ApiResponse[list[EvaluationOut]]:
    return ok(await evaluation_api.list_evaluations(db, limit=limit))


@router.get(
    "/{evaluation_id}",
    response_model=ApiResponse[EvaluationDetailOut],
    summary="一份評估的總結與每一題的紀錄",
)
async def get_evaluation(evaluation_id: uuid.UUID, db: Db) -> ApiResponse[EvaluationDetailOut]:
    return ok(await evaluation_api.get_evaluation(db, evaluation_id))
