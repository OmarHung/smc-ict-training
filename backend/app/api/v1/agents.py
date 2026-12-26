"""Agent API：對回測設定裡的 Setup 執行 LLM 審查，並查詢完整的紀錄。

審查在 worker 內進行，只產生「核准 / 不核准」的紀錄，不會下單。要看它有沒有用，建立一個以
`llm_reviews` 引用這份審查的回測，與純規則的基準比較。
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.v1.params import AppSettings, Db
from app.core.jobs import JobStatus
from app.core.security import require_admin
from app.modules.agents.types import Outcome
from app.schemas.common import ApiResponse, ok
from app.schemas.review import (
    AgentRunDetailOut,
    AgentRunOut,
    ReviewComparisonOut,
    ReviewOptionsOut,
    ReviewSetDetailOut,
    ReviewSetOut,
    ReviewSetRequest,
)
from app.services import review_api
from app.services.job_dispatch import JobDispatcher, get_job_dispatcher
from app.services.review_compare import MAX_COMPARED

router = APIRouter(prefix="/agents", tags=["agents"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_OFFSET = 1_000_000
Admin = Annotated[str, Depends(require_admin)]
Dispatch = Annotated[JobDispatcher, Depends(get_job_dispatcher)]


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get(
    "/options",
    response_model=ApiResponse[ReviewOptionsOut],
    summary="目前啟用的 LLM 與審查的上限",
)
async def get_options(settings: AppSettings) -> ApiResponse[ReviewOptionsOut]:
    return ok(review_api.review_options(settings))


@router.post(
    "/review-sets",
    response_model=ApiResponse[ReviewSetOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="建立 LLM 審查（背景執行）",
)
async def create_review_set(
    payload: ReviewSetRequest,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Admin,
    dispatch: Dispatch,
) -> ApiResponse[ReviewSetOut]:
    """沒有啟用 LLM 時回 409；等待中與執行中的審查達到上限時回 429。"""
    created = await review_api.request_review(
        db, payload, settings=settings, actor=actor, request_ip=_ip(request), dispatch=dispatch
    )
    return ok(created)


@router.post(
    "/review-sets/{review_set_id}/retry",
    response_model=ApiResponse[ReviewSetOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="接著做沒有完成的審查",
)
async def retry_review_set(
    review_set_id: uuid.UUID,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Admin,
    dispatch: Dispatch,
) -> ApiResponse[ReviewSetOut]:
    """已經審查過的 Setup 會保留，不會再問一次 LLM。"""
    record = await review_api.retry_review(
        db,
        review_set_id,
        settings=settings,
        actor=actor,
        request_ip=_ip(request),
        dispatch=dispatch,
    )
    return ok(record)


@router.get("/review-sets", response_model=ApiResponse[list[ReviewSetOut]], summary="審查清單")
async def list_review_sets(
    db: Db,
    job_status: Annotated[JobStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> ApiResponse[list[ReviewSetOut]]:
    return ok(await review_api.list_reviews(db, job_status=job_status, limit=limit))


# 要在 `/review-sets/{review_set_id}` 之前宣告，否則 compare 會被當作識別碼
@router.get(
    "/review-sets/compare",
    response_model=ApiResponse[ReviewComparisonOut],
    summary="比較同一組 Setup 的幾份審查，以及「全部照規則做」",
)
async def compare_review_sets(
    db: Db,
    ids: Annotated[
        list[uuid.UUID],
        Query(min_length=2, max_length=MAX_COMPARED, description="第一份是比較的基準"),
    ],
) -> ApiResponse[ReviewComparisonOut]:
    """設定或行情資料不同、還沒完成的審查不能比較（409）。只讀取紀錄，不呼叫 LLM。"""
    return ok(await review_api.compare_reviews(db, ids))


@router.get(
    "/review-sets/{review_set_id}",
    response_model=ApiResponse[ReviewSetDetailOut],
    summary="一份審查的設定、進度與版本",
)
async def get_review_set(review_set_id: uuid.UUID, db: Db) -> ApiResponse[ReviewSetDetailOut]:
    return ok(await review_api.get_review(db, review_set_id))


@router.get(
    "/review-sets/{review_set_id}/runs",
    response_model=ApiResponse[list[AgentRunOut]],
    summary="每一個 Setup 的審查結論",
)
async def list_runs(
    review_set_id: uuid.UUID,
    db: Db,
    outcome: Outcome | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> ApiResponse[list[AgentRunOut]]:
    runs = await review_api.list_runs(
        db, review_set_id, outcome=outcome, limit=limit, offset=offset
    )
    return ok(runs)


@router.get(
    "/runs/{run_id}",
    response_model=ApiResponse[AgentRunDetailOut],
    summary="一個 Setup 的完整審查紀錄：快照、每個 Agent 的報告、每一次工具呼叫",
)
async def get_run(run_id: uuid.UUID, db: Db) -> ApiResponse[AgentRunDetailOut]:
    return ok(await review_api.get_run(db, run_id))
