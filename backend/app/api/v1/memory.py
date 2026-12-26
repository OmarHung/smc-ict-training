"""交易記憶 API：過去的決策案例、檢索，以及對案例的反思與人工審核。

案例由系統從 LLM 審查與模擬交易的紀錄自動產生，不能由 API 新增或修改。
反思只是文字：核准之後可以被檢索，不會改變任何規則、模型或策略。
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.v1.params import AppSettings, Db
from app.core.security import require_admin
from app.schemas.common import ApiResponse, StorableText, SupportedTime, ok
from app.schemas.memory import (
    MemoryEpisodeDetailOut,
    MemoryEpisodeOut,
    MemoryReflectionDetailOut,
    MemoryReflectionOut,
    MemorySearchOut,
    ReflectionRequest,
    ReflectionReviewRequest,
)
from app.services import memory_api
from app.services.job_dispatch import JobDispatcher, get_job_dispatcher
from app.services.memory import APPROVED, REJECTED, REVOKED

router = APIRouter(prefix="/memory", tags=["memory"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_OFFSET = 1_000_000
Admin = Annotated[str, Depends(require_admin)]
Dispatch = Annotated[JobDispatcher, Depends(get_job_dispatcher)]
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
Definition = Annotated[StorableText | None, Query(min_length=1, max_length=100)]


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ---- 案例 ----
@router.get("/episodes", response_model=ApiResponse[list[MemoryEpisodeOut]], summary="案例清單")
async def list_episodes(
    db: Db,
    origin: Annotated[Literal["review", "paper"] | None, Query()] = None,
    definition: Definition = None,
    limit: Limit = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> ApiResponse[list[MemoryEpisodeOut]]:
    found = await memory_api.list_episodes(
        db, origin=origin, definition=definition, limit=limit, offset=offset
    )
    return ok(found)


@router.get(
    "/episodes/{episode_id}",
    response_model=ApiResponse[MemoryEpisodeDetailOut],
    summary="一個案例：當時的決定、後來的結果與反思",
)
async def get_episode(episode_id: uuid.UUID, db: Db) -> ApiResponse[MemoryEpisodeDetailOut]:
    return ok(await memory_api.get_episode(db, episode_id))


@router.get(
    "/search",
    response_model=ApiResponse[MemorySearchOut],
    summary="檢索（與 Agent 使用的相同）",
)
async def search(
    db: Db,
    q: Annotated[StorableText, Query(min_length=2, max_length=300)],
    as_of: Annotated[SupportedTime | None, Query(description="省略時是現在")] = None,
    setup_type: Definition = None,
    trend: Annotated[Literal["bull_trend", "bear_trend", "sideway"] | None, Query()] = None,
    include_simulated: Annotated[
        bool, Query(description="包含離線 provider 的決定（真正的審查看不到）")
    ] = False,
    top_k: Annotated[int, Query(ge=1, le=20)] = 5,
) -> ApiResponse[MemorySearchOut]:
    found = await memory_api.search(
        db,
        q,
        as_of=as_of,
        setup_type=setup_type,
        trend=trend,
        include_simulated=include_simulated,
        top_k=top_k,
    )
    return ok(found)


# ---- 反思 ----
@router.post(
    "/episodes/{episode_id}/reflections",
    response_model=ApiResponse[MemoryReflectionOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="檢討一個案例（背景執行，會呼叫 LLM）",
)
async def create_reflection(
    episode_id: uuid.UUID,
    payload: ReflectionRequest,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Admin,
    dispatch: Dispatch,
) -> ApiResponse[MemoryReflectionOut]:
    """沒有啟用 LLM，或這個案例已經有進行中的反思時回 409；達到同時執行的上限時回 429。"""
    created = await memory_api.request_reflection(
        db,
        episode_id,
        payload,
        settings=settings,
        actor=actor,
        request_ip=_ip(request),
        dispatch=dispatch,
    )
    return ok(created)


@router.post(
    "/reflections/{reflection_id}/retry",
    response_model=ApiResponse[MemoryReflectionOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="重試失敗的反思（只能用剩下的 token）",
)
async def retry_reflection(
    reflection_id: uuid.UUID,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Admin,
    dispatch: Dispatch,
) -> ApiResponse[MemoryReflectionOut]:
    record = await memory_api.retry_reflection(
        db,
        reflection_id,
        settings=settings,
        actor=actor,
        request_ip=_ip(request),
        dispatch=dispatch,
    )
    return ok(record)


@router.post(
    "/reflections/{reflection_id}/approve",
    response_model=ApiResponse[MemoryReflectionOut],
    summary="核准草稿：之後的分析可以檢索到它",
)
async def approve_reflection(
    reflection_id: uuid.UUID,
    payload: ReflectionReviewRequest,
    request: Request,
    db: Db,
    actor: Admin,
) -> ApiResponse[MemoryReflectionOut]:
    changed = await memory_api.change_review_status(
        db, reflection_id, to=APPROVED, note=payload.note, actor=actor, request_ip=_ip(request)
    )
    return ok(changed)


@router.post(
    "/reflections/{reflection_id}/reject",
    response_model=ApiResponse[MemoryReflectionOut],
    summary="退回草稿：不會被檢索，紀錄保留",
)
async def reject_reflection(
    reflection_id: uuid.UUID,
    payload: ReflectionReviewRequest,
    request: Request,
    db: Db,
    actor: Admin,
) -> ApiResponse[MemoryReflectionOut]:
    changed = await memory_api.change_review_status(
        db, reflection_id, to=REJECTED, note=payload.note, actor=actor, request_ip=_ip(request)
    )
    return ok(changed)


@router.post(
    "/reflections/{reflection_id}/revoke",
    response_model=ApiResponse[MemoryReflectionOut],
    summary="撤回已核准的反思：不再被檢索，紀錄保留",
)
async def revoke_reflection(
    reflection_id: uuid.UUID, request: Request, db: Db, actor: Admin
) -> ApiResponse[MemoryReflectionOut]:
    changed = await memory_api.change_review_status(
        db, reflection_id, to=REVOKED, note=None, actor=actor, request_ip=_ip(request)
    )
    return ok(changed)


@router.get(
    "/reflections", response_model=ApiResponse[list[MemoryReflectionOut]], summary="反思清單"
)
async def list_reflections(
    db: Db,
    episode_id: Annotated[uuid.UUID | None, Query()] = None,
    review_status: Annotated[
        Literal["draft", "approved", "rejected", "revoked"] | None, Query()
    ] = None,
    limit: Limit = DEFAULT_LIMIT,
) -> ApiResponse[list[MemoryReflectionOut]]:
    found = await memory_api.list_reflections(
        db, episode_id=episode_id, review_status=review_status, limit=limit
    )
    return ok(found)


@router.get(
    "/reflections/{reflection_id}",
    response_model=ApiResponse[MemoryReflectionDetailOut],
    summary="一份反思的報告、對話與工具呼叫",
)
async def get_reflection(
    reflection_id: uuid.UUID, db: Db
) -> ApiResponse[MemoryReflectionDetailOut]:
    return ok(await memory_api.get_reflection(db, reflection_id))
