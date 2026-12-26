"""交易記憶 API 的應用層流程（async）。只建立、派送、審核與查詢；API 行程不呼叫 LLM。"""

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.core.jobs import JobStatus
from app.core.jsonable import json_safe
from app.models import MemoryEpisode, MemoryReflection
from app.repositories.memory import episodes_stmt, reflections_stmt
from app.schemas.memory import (
    MemoryEpisodeDetailOut,
    MemoryEpisodeOut,
    MemoryReflectionDetailOut,
    MemoryReflectionOut,
    MemorySearchOut,
    ReflectionRequest,
)
from app.services.audit import record_audit
from app.services.job_dispatch import JobDispatcher, dispatch_all
from app.services.job_runner import reopen_if_stopped, utc_now
from app.services.memory import APPROVED, REJECTED, REVOKED, load_memory
from app.services.reflection_jobs import (
    RUN_REFLECTION_TASK,
    ReflectionConflictError,
    active_count,
    create_reflection,
    lock_for_retry,
    review_reflection,
)
from app.services.review_jobs import ReviewJobError, provider_identity

JOB_DESCRIPTION = "反思"
ACTIONS = {APPROVED: "approve", REJECTED: "reject", REVOKED: "revoke"}


def _fields(schema: type[Any], record: Any, **extra: Any) -> dict[str, Any]:
    names = [name for name in schema.model_fields if name not in extra]
    return {**{name: getattr(record, name) for name in names}, **extra}


def _reflection_out(record: MemoryReflection) -> MemoryReflectionOut:
    return MemoryReflectionOut(**_fields(MemoryReflectionOut, record))


async def _change(
    db: AsyncSession, change: Callable[[Session], MemoryReflection]
) -> MemoryReflection:
    try:
        return await db.run_sync(change)
    except ReflectionConflictError as exc:
        raise AppError("REFLECTION_CONFLICT", str(exc), status_code=409) from exc
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc


def _audit(
    db: AsyncSession,
    record: MemoryReflection,
    action: str,
    actor: str,
    request_ip: str | None,
    detail: dict[str, Any],
) -> None:
    record_audit(
        db,
        actor=actor,
        action=f"memory.reflection.{action}",
        target_type="memory_reflection",
        target_id=str(record.id),
        request_ip=request_ip,
        detail={"episode_id": str(record.episode_id), **detail},
    )


async def _require_capacity(db: AsyncSession, settings: Settings) -> None:
    active, limit = await db.run_sync(active_count), settings.reflection_max_active_jobs
    if active >= limit:
        raise AppError(
            "TOO_MANY_ACTIVE_REFLECTIONS",
            f"等待中與執行中的反思已經有 {active} 份（上限 {limit} 份）：請等它們完成",
            status_code=429,
        )


# ---- 反思 ----
async def request_reflection(
    db: AsyncSession,
    episode_id: uuid.UUID,
    request: ReflectionRequest,
    *,
    settings: Settings,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> MemoryReflectionOut:
    """驗證 → 建立反思並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    try:
        identity = provider_identity(settings)
    except ReviewJobError as exc:
        raise AppError("LLM_NOT_CONFIGURED", str(exc), status_code=409) from exc
    if request.max_total_tokens > settings.reflection_max_total_tokens:
        raise AppError(
            "VALIDATION_ERROR",
            f"max_total_tokens 不可以超過 {settings.reflection_max_total_tokens}"
            "（由伺服器的設定決定）",
            status_code=422,
        )
    await _require_capacity(db, settings)
    record = await _change(
        db,
        lambda session: create_reflection(
            session,
            episode_id,
            identity=identity,
            max_total_tokens=request.max_total_tokens,
            requested_by=actor,
        ),
    )
    detail = {
        "provider": record.provider,
        "model": record.model,
        "max_total_tokens": record.max_total_tokens,
    }
    _audit(db, record, "request", actor, request_ip, detail)
    await db.commit()
    await dispatch_all(db, [record], RUN_REFLECTION_TASK, dispatch, description=JOB_DESCRIPTION)
    return _reflection_out(record)


async def retry_reflection(
    db: AsyncSession,
    reflection_id: uuid.UUID,
    *,
    settings: Settings,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> MemoryReflectionOut:
    record = await _change(db, lambda session: lock_for_retry(session, reflection_id))
    if record.status == JobStatus.FAILED.value:
        await _require_capacity(db, settings)
    detail = await reopen_if_stopped(db, record)
    _audit(db, record, "retry", actor, request_ip, detail)
    await db.commit()
    await dispatch_all(db, [record], RUN_REFLECTION_TASK, dispatch, description=JOB_DESCRIPTION)
    return _reflection_out(record)


async def change_review_status(
    db: AsyncSession,
    reflection_id: uuid.UUID,
    *,
    to: str,
    note: str | None,
    actor: str,
    request_ip: str | None,
) -> MemoryReflectionOut:
    record = await _change(
        db,
        lambda session: review_reflection(session, reflection_id, to=to, actor=actor, note=note),
    )
    _audit(db, record, ACTIONS[to], actor, request_ip, {"note": note})
    await db.commit()
    return _reflection_out(record)


async def list_reflections(
    db: AsyncSession, *, episode_id: uuid.UUID | None, review_status: str | None, limit: int
) -> list[MemoryReflectionOut]:
    stmt = reflections_stmt(episode_id, review_status).limit(limit)
    return [_reflection_out(record) for record in await db.scalars(stmt)]


async def get_reflection(db: AsyncSession, reflection_id: uuid.UUID) -> MemoryReflectionDetailOut:
    record = await db.get(MemoryReflection, reflection_id)
    if record is None:
        raise NotFoundError(f"找不到反思 {reflection_id}")
    return MemoryReflectionDetailOut(**_fields(MemoryReflectionDetailOut, record))


# ---- 案例 ----
async def list_episodes(
    db: AsyncSession, *, origin: str | None, definition: str | None, limit: int, offset: int
) -> list[MemoryEpisodeOut]:
    stmt = episodes_stmt(origin, definition).limit(limit).offset(offset)
    return [MemoryEpisodeOut(**_fields(MemoryEpisodeOut, x)) for x in await db.scalars(stmt)]


async def get_episode(db: AsyncSession, episode_id: uuid.UUID) -> MemoryEpisodeDetailOut:
    record = await db.get(MemoryEpisode, episode_id)
    if record is None:
        raise NotFoundError(f"找不到記憶案例 {episode_id}")
    found = await db.scalars(reflections_stmt(episode_id, None))
    reflections = [_reflection_out(item) for item in found]
    return MemoryEpisodeDetailOut(
        **_fields(MemoryEpisodeDetailOut, record, reflections=reflections)
    )


async def search(
    db: AsyncSession,
    query: str,
    *,
    as_of: datetime | None,
    setup_type: str | None,
    trend: str | None,
    include_simulated: bool,
    top_k: int,
) -> MemorySearchOut:
    """與 Agent 的 `search_memory` 使用同一個索引，方便檢查它們會看到什麼。"""
    now = utc_now()
    moment = as_of or now
    index = await db.run_sync(
        lambda session: load_memory(session, cutoff=now, include_simulated=include_simulated)
    )
    found = index.search(query, as_of=moment, setup_type=setup_type, trend=trend, top_k=top_k)
    return MemorySearchOut(
        episodes=[json_safe(item.to_dict(moment)) for item in found.episodes],
        summary=json_safe(found.summary),
    )
