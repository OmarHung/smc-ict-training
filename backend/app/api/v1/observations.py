"""旁觀模擬交易 API：帳戶每出現一個新的 Setup，就請 LLM 判斷一次並存下來，供事後比較。

不會改變模擬交易：帳戶照原本的策略進出場。每一筆判斷用 `/agents/review-sets/{id}/runs`
與 `/agents/runs/{run_id}` 查詢。
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.v1.params import AppSettings, Db
from app.core.security import require_admin
from app.schemas.common import ApiResponse, ok
from app.schemas.observation import ObservationDetailOut, ObservationRequest
from app.schemas.review import ReviewSetOut
from app.services import observation_api

router = APIRouter(prefix="/agents/observations", tags=["agents"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
Admin = Annotated[str, Depends(require_admin)]


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post(
    "",
    response_model=ApiResponse[ReviewSetOut],
    status_code=status.HTTP_201_CREATED,
    summary="開始旁觀一個模擬交易（之後每個新的 Setup 都會呼叫 LLM）",
)
async def create_observation(
    payload: ObservationRequest, request: Request, db: Db, settings: AppSettings, actor: Admin
) -> ApiResponse[ReviewSetOut]:
    """只看開始之後才出現的 Setup。帳戶不在進行中、或已經有旁觀時回 409。"""
    created = await observation_api.request_observation(
        db, payload, settings=settings, actor=actor, request_ip=_ip(request)
    )
    return ok(created)


@router.post("/{observation_id}/stop", response_model=ApiResponse[ReviewSetOut], summary="停止旁觀")
async def stop_observation(
    observation_id: uuid.UUID, request: Request, db: Db, actor: Admin
) -> ApiResponse[ReviewSetOut]:
    """正在進行的那一次判斷會做完；停止之後不能恢復。模擬交易不受影響。"""
    stopped = await observation_api.stop(db, observation_id, actor=actor, request_ip=_ip(request))
    return ok(stopped)


@router.post(
    "/{observation_id}/resume", response_model=ApiResponse[ReviewSetOut], summary="恢復失敗的旁觀"
)
async def resume_observation(
    observation_id: uuid.UUID, request: Request, db: Db, actor: Admin
) -> ApiResponse[ReviewSetOut]:
    """停下來的期間已經到期的 Setup 會記成錯過，不補問。"""
    resumed = await observation_api.resume(db, observation_id, actor=actor, request_ip=_ip(request))
    return ok(resumed)


@router.get("", response_model=ApiResponse[list[ReviewSetOut]], summary="旁觀清單")
async def list_observations(
    db: Db, limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT
) -> ApiResponse[list[ReviewSetOut]]:
    return ok(await observation_api.list_observations(db, limit=limit))


@router.get(
    "/{observation_id}",
    response_model=ApiResponse[ObservationDetailOut],
    summary="一份旁觀的進度與成績",
)
async def get_observation(observation_id: uuid.UUID, db: Db) -> ApiResponse[ObservationDetailOut]:
    return ok(await observation_api.get_observation(db, observation_id))
