"""旁觀模擬交易 API 的應用層流程（async）。判斷由排程觸發的 worker 進行；API 不呼叫 LLM。"""

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.models import ReviewSet
from app.schemas.observation import ObservationDetailOut, ObservationRequest
from app.schemas.review import ReviewSetOut
from app.services.audit import record_audit
from app.services.observation_score import observation_score
from app.services.observations import (
    ObservationConflictError,
    ObservationNotFoundError,
    create_observation,
    resume_observation,
    stop_observation,
)
from app.services.review_jobs import ProviderIdentity, ReviewJobError, provider_identity


def _out(record: ReviewSet) -> ReviewSetOut:
    return ReviewSetOut(**{name: getattr(record, name) for name in ReviewSetOut.model_fields})


def _require_llm(settings: Settings) -> ProviderIdentity:
    try:
        return provider_identity(settings)
    except ReviewJobError as exc:
        raise AppError("LLM_NOT_CONFIGURED", str(exc), status_code=409) from exc


def _require_limits(request: ObservationRequest, settings: Settings) -> None:
    for name, asked, limit in (
        ("max_setups", request.max_setups, settings.review_max_setups),
        ("max_total_tokens", request.max_total_tokens, settings.review_max_total_tokens),
    ):
        if asked > limit:
            raise AppError(
                "VALIDATION_ERROR",
                f"{name} 不可以超過 {limit}（由伺服器的設定決定）",
                status_code=422,
            )


async def _change(
    db: AsyncSession,
    change: Callable[[Session], ReviewSet],
    *,
    action: str,
    actor: str,
    request_ip: str | None,
) -> ReviewSetOut:
    """執行一個改變並寫入稽核紀錄（同一個交易）。"""
    try:
        record = await db.run_sync(change)
    except ObservationNotFoundError as exc:
        raise NotFoundError(str(exc)) from exc
    except ObservationConflictError as exc:
        raise AppError("OBSERVATION_CONFLICT", str(exc), status_code=409) from exc
    detail: dict[str, Any] = {
        "account_id": str(record.account_id),
        "name": record.name,
        "provider": record.provider,
        "model": record.model,
        "pipeline": record.pipeline,
        "disabled_sources": record.disabled_sources,
        "max_setups": record.max_setups,
        "max_total_tokens": record.max_total_tokens,
    }
    record_audit(
        db,
        actor=actor,
        action=f"agents.observation.{action}",
        target_type="llm_review_set",
        target_id=str(record.id),
        request_ip=request_ip,
        detail=detail,
    )
    await db.commit()
    return _out(record)


async def request_observation(
    db: AsyncSession,
    request: ObservationRequest,
    *,
    settings: Settings,
    actor: str,
    request_ip: str | None,
) -> ReviewSetOut:
    identity = _require_llm(settings)
    _require_limits(request, settings)

    def create(session: Session) -> ReviewSet:
        return create_observation(
            session,
            request.account_id,
            name=request.name,
            pipeline=request.pipeline,
            disabled_sources=request.disabled_sources,
            identity=identity,
            max_setups=request.max_setups,
            max_total_tokens=request.max_total_tokens,
            requested_by=actor,
        )

    return await _change(db, create, action="request", actor=actor, request_ip=request_ip)


async def stop(
    db: AsyncSession, observation_id: uuid.UUID, *, actor: str, request_ip: str | None
) -> ReviewSetOut:
    return await _change(
        db,
        lambda session: stop_observation(session, observation_id),
        action="stop",
        actor=actor,
        request_ip=request_ip,
    )


async def resume(
    db: AsyncSession, observation_id: uuid.UUID, *, actor: str, request_ip: str | None
) -> ReviewSetOut:
    return await _change(
        db,
        lambda session: resume_observation(session, observation_id),
        action="resume",
        actor=actor,
        request_ip=request_ip,
    )


async def list_observations(db: AsyncSession, *, limit: int) -> list[ReviewSetOut]:
    stmt = (
        select(ReviewSet)
        .where(ReviewSet.account_id.is_not(None))
        .order_by(ReviewSet.created_at.desc(), ReviewSet.id.desc())
        .limit(limit)
    )
    return [_out(record) for record in await db.scalars(stmt)]


async def get_observation(db: AsyncSession, observation_id: uuid.UUID) -> ObservationDetailOut:
    record = await db.get(ReviewSet, observation_id)
    if record is None or record.account_id is None:
        raise NotFoundError(f"找不到旁觀 {observation_id}")
    score = await db.run_sync(lambda session: observation_score(session, record))
    names = [name for name in ObservationDetailOut.model_fields if name not in score]
    return ObservationDetailOut(**{name: getattr(record, name) for name in names}, **score)
