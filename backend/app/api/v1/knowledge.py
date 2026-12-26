"""知識庫 API：匯入、核准、撤回與檢索 Agent 可以引用的內容。"""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.v1.params import Db
from app.core.security import require_admin
from app.schemas.common import ApiResponse, StorableText, SupportedTime, ok
from app.schemas.knowledge import (
    KnowledgeHitOut,
    KnowledgeSourceDetailOut,
    KnowledgeSourceOut,
    KnowledgeSourceRequest,
)
from app.services import knowledge_api

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

MAX_LIMIT = 200
Admin = Annotated[str, Depends(require_admin)]


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post(
    "/sources",
    response_model=ApiResponse[KnowledgeSourceOut],
    status_code=status.HTTP_201_CREATED,
    summary="匯入一份來源（等待審核）",
)
async def create_source(
    payload: KnowledgeSourceRequest, request: Request, db: Db, actor: Admin
) -> ApiResponse[KnowledgeSourceOut]:
    return ok(await knowledge_api.ingest(db, payload, actor=actor, request_ip=_ip(request)))


@router.post(
    "/sources/{source_id}/approve",
    response_model=ApiResponse[KnowledgeSourceOut],
    summary="核准：之後的審查可以檢索到它",
)
async def approve_source(
    source_id: uuid.UUID, request: Request, db: Db, actor: Admin
) -> ApiResponse[KnowledgeSourceOut]:
    return ok(await knowledge_api.approve(db, source_id, actor=actor, request_ip=_ip(request)))


@router.post(
    "/sources/{source_id}/revoke",
    response_model=ApiResponse[KnowledgeSourceOut],
    summary="撤回：不再被檢索，紀錄保留",
)
async def revoke_source(
    source_id: uuid.UUID, request: Request, db: Db, actor: Admin
) -> ApiResponse[KnowledgeSourceOut]:
    return ok(await knowledge_api.revoke(db, source_id, actor=actor, request_ip=_ip(request)))


@router.get("/sources", response_model=ApiResponse[list[KnowledgeSourceOut]], summary="來源清單")
async def list_sources(
    db: Db, limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = MAX_LIMIT
) -> ApiResponse[list[KnowledgeSourceOut]]:
    return ok(await knowledge_api.list_sources(db, limit=limit))


@router.get(
    "/sources/{source_id}",
    response_model=ApiResponse[KnowledgeSourceDetailOut],
    summary="一份來源與它的所有段落",
)
async def get_source(source_id: uuid.UUID, db: Db) -> ApiResponse[KnowledgeSourceDetailOut]:
    return ok(await knowledge_api.get_source(db, source_id))


@router.get(
    "/search",
    response_model=ApiResponse[list[KnowledgeHitOut]],
    summary="檢索（與 Agent 使用的相同）",
)
async def search(
    db: Db,
    q: Annotated[StorableText, Query(min_length=2, max_length=300)],
    as_of: Annotated[SupportedTime | None, Query(description="省略時是現在")] = None,
    top_k: Annotated[int, Query(ge=1, le=20)] = 5,
) -> ApiResponse[list[KnowledgeHitOut]]:
    moment = as_of or datetime.now(UTC)
    return ok(await knowledge_api.search(db, q, as_of=moment, top_k=top_k))
