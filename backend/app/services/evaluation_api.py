"""LLM 評估 API 的應用層流程（async）。只建立、派送與查詢；API 行程不呼叫 LLM。"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.core.jobs import JobStatus
from app.models import LlmEvaluation
from app.schemas.evaluation import EvaluationDetailOut, EvaluationOut, EvaluationRequest
from app.services.audit import record_audit
from app.services.evaluation_jobs import (
    RUN_EVALUATION_TASK,
    active_evaluations,
    create_evaluation,
)
from app.services.job_dispatch import JobDispatcher, dispatch_all
from app.services.job_runner import reopen_if_stopped
from app.services.review_jobs import ReviewJobError, provider_identity

JOB_DESCRIPTION = "LLM 評估"


def _out[T: EvaluationOut](schema: type[T], record: LlmEvaluation) -> T:
    return schema(**{name: getattr(record, name) for name in schema.model_fields})


async def _require_idle(db: AsyncSession) -> None:
    if await db.run_sync(active_evaluations):
        raise AppError(
            "EVALUATION_IN_PROGRESS", "已經有一份評估在進行：請等它完成", status_code=429
        )


def _audit(
    db: AsyncSession,
    record: LlmEvaluation,
    action: str,
    actor: str,
    request_ip: str | None,
    detail: dict[str, Any],
) -> None:
    record_audit(
        db,
        actor=actor,
        action=f"agents.evaluation.{action}",
        target_type="llm_evaluation",
        target_id=str(record.id),
        request_ip=request_ip,
        detail=detail,
    )


async def request_evaluation(
    db: AsyncSession,
    request: EvaluationRequest,
    *,
    settings: Settings,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> EvaluationOut:
    """驗證 → 建立評估並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    try:
        identity = provider_identity(settings)
    except ReviewJobError as exc:
        raise AppError("LLM_NOT_CONFIGURED", str(exc), status_code=409) from exc
    if request.max_total_tokens > settings.evaluation_max_total_tokens:
        raise AppError(
            "VALIDATION_ERROR",
            f"max_total_tokens 不可以超過 {settings.evaluation_max_total_tokens}"
            "（由伺服器的設定決定）",
            status_code=422,
        )
    await _require_idle(db)
    record = await db.run_sync(
        lambda session: create_evaluation(
            session,
            name=request.name,
            pipeline=request.pipeline,
            repeats=request.repeats,
            max_total_tokens=request.max_total_tokens,
            identity=identity,
            requested_by=actor,
        )
    )
    detail = {
        "name": record.name,
        "provider": record.provider,
        "model": record.model,
        "pipeline": record.pipeline,
        "repeats": record.repeats,
        "max_total_tokens": record.max_total_tokens,
    }
    _audit(db, record, "request", actor, request_ip, detail)
    await db.commit()
    await dispatch_all(db, [record], RUN_EVALUATION_TASK, dispatch, description=JOB_DESCRIPTION)
    return _out(EvaluationOut, record)


async def retry_evaluation(
    db: AsyncSession,
    evaluation_id: uuid.UUID,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> EvaluationOut:
    """接著做沒有完成的評估：做完的題目不會再問一次 LLM。"""
    stmt = select(LlmEvaluation).where(LlmEvaluation.id == evaluation_id).with_for_update()
    record = await db.scalar(stmt)
    if record is None:
        raise NotFoundError(f"找不到評估 {evaluation_id}")
    if record.status == JobStatus.SUCCEEDED.value:
        raise AppError(
            "EVALUATION_ALREADY_SUCCEEDED", f"評估 {evaluation_id} 已經完成", status_code=409
        )
    if record.status == JobStatus.FAILED.value:
        await _require_idle(db)
    detail = await reopen_if_stopped(db, record)
    _audit(db, record, "retry", actor, request_ip, detail)
    await db.commit()
    await dispatch_all(db, [record], RUN_EVALUATION_TASK, dispatch, description=JOB_DESCRIPTION)
    return _out(EvaluationOut, record)


async def list_evaluations(db: AsyncSession, *, limit: int) -> list[EvaluationOut]:
    """最新的在前。清單不讀每一題的對話。"""
    stmt = (
        select(LlmEvaluation)
        .order_by(LlmEvaluation.created_at.desc(), LlmEvaluation.id.desc())
        .options(defer(LlmEvaluation.results))
        .limit(limit)
    )
    return [_out(EvaluationOut, record) for record in await db.scalars(stmt)]


async def get_evaluation(db: AsyncSession, evaluation_id: uuid.UUID) -> EvaluationDetailOut:
    record = await db.get(LlmEvaluation, evaluation_id)
    if record is None:
        raise NotFoundError(f"找不到評估 {evaluation_id}")
    return _out(EvaluationDetailOut, record)
