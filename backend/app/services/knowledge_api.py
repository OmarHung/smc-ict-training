"""知識庫 API 的應用層流程（async）。"""

import uuid
from collections.abc import Callable
from datetime import datetime

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.errors import AppError, NotFoundError
from app.models import KnowledgeSource
from app.repositories.reviews import source_chunks_stmt, sources_stmt
from app.schemas.knowledge import (
    KnowledgeChunkOut,
    KnowledgeHitOut,
    KnowledgeSourceDetailOut,
    KnowledgeSourceOut,
    KnowledgeSourceRequest,
)
from app.services.audit import record_audit
from app.services.knowledge import (
    KnowledgeError,
    SourceDraft,
    approve_source,
    ingest_source,
    load_index,
    revoke_source,
)

_SOURCE_FIELDS = tuple(KnowledgeSourceOut.model_fields)


def _source_out(source: KnowledgeSource) -> KnowledgeSourceOut:
    return KnowledgeSourceOut(**{name: getattr(source, name) for name in _SOURCE_FIELDS})


async def _change(
    db: AsyncSession,
    change: Callable[[Session], KnowledgeSource],
    *,
    action: str,
    actor: str,
    request_ip: str | None,
) -> KnowledgeSourceOut:
    """執行一個改變來源狀態的操作，與稽核紀錄一起 commit。"""
    try:
        source = await db.run_sync(change)
    except KnowledgeError as exc:
        raise AppError(
            "KNOWLEDGE_REJECTED", str(exc), status_code=status.HTTP_409_CONFLICT
        ) from exc
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc
    record_audit(
        db,
        actor=actor,
        action=action,
        target_type="knowledge_source",
        target_id=str(source.id),
        request_ip=request_ip,
        detail={
            "slug": source.slug,
            "version": source.version,
            "content_hash": source.content_hash,
            "findings": source.findings,
        },
    )
    await db.commit()
    await db.refresh(source)
    return _source_out(source)


async def ingest(
    db: AsyncSession, request: KnowledgeSourceRequest, *, actor: str, request_ip: str | None
) -> KnowledgeSourceOut:
    draft = SourceDraft(
        slug=request.slug,
        version=request.version,
        title=request.title,
        author=request.author,
        license=request.license,
        permitted_uses=tuple(request.permitted_uses),
        temporal_policy=request.temporal_policy,
        available_at=request.available_at,
        content=request.content,
    )
    return await _change(
        db,
        lambda session: ingest_source(session, draft, actor=actor),
        action="knowledge.source.ingest",
        actor=actor,
        request_ip=request_ip,
    )


async def approve(
    db: AsyncSession, source_id: uuid.UUID, *, actor: str, request_ip: str | None
) -> KnowledgeSourceOut:
    return await _change(
        db,
        lambda session: approve_source(session, source_id, actor=actor),
        action="knowledge.source.approve",
        actor=actor,
        request_ip=request_ip,
    )


async def revoke(
    db: AsyncSession, source_id: uuid.UUID, *, actor: str, request_ip: str | None
) -> KnowledgeSourceOut:
    return await _change(
        db,
        lambda session: revoke_source(session, source_id, actor=actor),
        action="knowledge.source.revoke",
        actor=actor,
        request_ip=request_ip,
    )


async def list_sources(db: AsyncSession, *, limit: int) -> list[KnowledgeSourceOut]:
    return [_source_out(source) for source in await db.scalars(sources_stmt().limit(limit))]


async def get_source(db: AsyncSession, source_id: uuid.UUID) -> KnowledgeSourceDetailOut:
    source = await db.get(KnowledgeSource, source_id)
    if source is None:
        raise NotFoundError(f"找不到知識來源 {source_id}")
    names = tuple(KnowledgeChunkOut.model_fields)
    chunks = [
        KnowledgeChunkOut(**{name: getattr(chunk, name) for name in names})
        for chunk in await db.scalars(source_chunks_stmt(source_id))
    ]
    return KnowledgeSourceDetailOut(**_source_out(source).model_dump(), chunks=chunks)


async def search(
    db: AsyncSession, query: str, *, as_of: datetime, top_k: int
) -> list[KnowledgeHitOut]:
    """與 Agent 的 `search_knowledge` 使用同一個索引，方便檢查它們會看到什麼。"""
    index = await db.run_sync(load_index)
    return [
        KnowledgeHitOut(
            chunk_id=hit.chunk.chunk_id,
            source_id=hit.chunk.source_id,
            source_title=hit.chunk.source_title,
            source_version=hit.chunk.source_version,
            heading=hit.chunk.heading,
            content=hit.chunk.content,
            score=hit.score,
        )
        for hit in index.search(query, as_of=as_of, top_k=top_k)
    ]
