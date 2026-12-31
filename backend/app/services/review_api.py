"""LLM 審查 API 的應用層流程（async）。只建立、派送與查詢；API 行程不呼叫 LLM。"""

import uuid
from collections.abc import Sequence
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.core.jobs import JobStatus
from app.models import AgentRun, ReviewSet
from app.modules.agents.types import Outcome, Pipeline
from app.modules.backtesting.spec_io import spec_from_dict
from app.repositories.reviews import (
    active_review_count_stmt,
    review_sets_stmt,
    reviewed_count_stmt,
    runs_stmt,
    steps_stmt,
    tool_calls_stmt,
)
from app.schemas.review import (
    AgentRunDetailOut,
    AgentRunOut,
    AgentStepOut,
    ReviewComparisonOut,
    ReviewOptionsOut,
    ReviewSetDetailOut,
    ReviewSetOut,
    ReviewSetRequest,
    ToolCallOut,
)
from app.services.audit import record_audit
from app.services.backtest_api import require_models, require_symbols
from app.services.job_dispatch import JobDispatcher, dispatch_all
from app.services.job_runner import reopen_if_stopped
from app.services.review_compare import ReviewComparisonError, compare_review_sets
from app.services.review_jobs import (
    RUN_REVIEW_TASK,
    ReviewJobError,
    ReviewSetNotFoundError,
    create_review_set,
    provider_identity,
)

UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_CONTENT
JOB_DESCRIPTION = "LLM 審查"


def _fields(schema: type[Any], record: Any, **extra: Any) -> dict[str, Any]:
    names = [name for name in schema.model_fields if name not in extra]
    return {**{name: getattr(record, name) for name in names}, **extra}


def _set_out(record: ReviewSet) -> ReviewSetOut:
    return ReviewSetOut(**_fields(ReviewSetOut, record))


async def _require_capacity(db: AsyncSession, limit: int) -> None:
    active = await db.scalar(active_review_count_stmt()) or 0
    if active >= limit:
        raise AppError(
            "TOO_MANY_ACTIVE_REVIEWS",
            f"等待中與執行中的審查已經有 {active} 份（上限 {limit} 份）：請等它們完成",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )


def _require_limits(request: ReviewSetRequest, settings: Settings) -> None:
    for name, asked, limit in (
        ("max_setups", request.max_setups, settings.review_max_setups),
        ("max_total_tokens", request.max_total_tokens, settings.review_max_total_tokens),
    ):
        if asked > limit:
            raise AppError(
                "VALIDATION_ERROR",
                f"{name} 不可以超過 {limit}（由伺服器的設定決定）",
                status_code=UNPROCESSABLE,
            )


async def request_review(
    db: AsyncSession,
    request: ReviewSetRequest,
    *,
    settings: Settings,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> ReviewSetOut:
    """驗證 → 建立審查並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    try:
        identity = provider_identity(settings)
    except ReviewJobError as exc:
        raise AppError("LLM_NOT_CONFIGURED", str(exc), status_code=409) from exc
    _require_limits(request, settings)
    try:
        spec = spec_from_dict(request.spec)
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc
    await require_symbols(db, spec)
    await require_models(db, spec)
    await _require_capacity(db, settings.review_max_active_jobs)
    try:
        record = await db.run_sync(
            lambda session: create_review_set(
                session,
                name=request.name,
                spec=spec,
                pipeline=request.pipeline,
                disabled_sources=request.disabled_sources,
                identity=identity,
                max_setups=request.max_setups,
                max_total_tokens=request.max_total_tokens,
                requested_by=actor,
            )
        )
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR", str(exc), status_code=UNPROCESSABLE) from exc
    record_audit(
        db,
        actor=actor,
        action="agents.review.request",
        target_type="llm_review_set",
        target_id=str(record.id),
        request_ip=request_ip,
        detail={
            "name": record.name,
            "provider": record.provider,
            "model": record.model,
            "pipeline": record.pipeline,
            "disabled_sources": record.disabled_sources,
            "max_setups": record.max_setups,
            "max_total_tokens": record.max_total_tokens,
            "spec_fingerprint": record.spec_fingerprint,
        },
    )
    await db.commit()
    await dispatch_all(db, [record], RUN_REVIEW_TASK, dispatch, description=JOB_DESCRIPTION)
    return _set_out(record)


async def retry_review(
    db: AsyncSession,
    review_set_id: uuid.UUID,
    *,
    settings: Settings,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> ReviewSetOut:
    """沒有完成的審查接著做：已經審查過的 Setup 不會再問一次 LLM。"""
    stmt = select(ReviewSet).where(ReviewSet.id == review_set_id).with_for_update()
    record = await db.scalar(stmt)
    if record is None:
        raise NotFoundError(f"找不到審查 {review_set_id}")
    if record.account_id is not None:
        raise AppError(
            "REVIEW_IS_OBSERVATION",
            "這是模擬交易的旁觀，請用 /agents/observations 操作",
            status_code=409,
        )
    if record.status == JobStatus.SUCCEEDED.value:
        raise AppError(
            "REVIEW_ALREADY_SUCCEEDED", f"審查 {review_set_id} 已經完成", status_code=409
        )
    if record.status == JobStatus.FAILED.value:
        await _require_capacity(db, settings.review_max_active_jobs)
    detail = await reopen_if_stopped(db, record)
    record_audit(
        db,
        actor=actor,
        action="agents.review.retry",
        target_type="llm_review_set",
        target_id=str(record.id),
        request_ip=request_ip,
        detail=detail,
    )
    await db.commit()
    await dispatch_all(db, [record], RUN_REVIEW_TASK, dispatch, description=JOB_DESCRIPTION)
    return _set_out(record)


# ---- 查詢 ----
async def list_reviews(
    db: AsyncSession, *, job_status: JobStatus | None, limit: int
) -> list[ReviewSetOut]:
    stmt = review_sets_stmt().limit(limit)
    if job_status:
        stmt = stmt.where(ReviewSet.status == job_status.value)
    return [_set_out(record) for record in await db.scalars(stmt)]


async def get_review(db: AsyncSession, review_set_id: uuid.UUID) -> ReviewSetDetailOut:
    record = await db.get(ReviewSet, review_set_id)
    if record is None:
        raise NotFoundError(f"找不到審查 {review_set_id}")
    reviewed = await db.scalar(reviewed_count_stmt(record.id)) or 0
    return ReviewSetDetailOut(**_fields(ReviewSetDetailOut, record, reviewed_count=reviewed))


async def compare_reviews(
    db: AsyncSession, review_set_ids: Sequence[uuid.UUID]
) -> ReviewComparisonOut:
    try:
        found = await db.run_sync(lambda session: compare_review_sets(session, review_set_ids))
    except ReviewSetNotFoundError as exc:
        raise NotFoundError(str(exc)) from exc
    except ReviewComparisonError as exc:
        raise AppError("REVIEWS_NOT_COMPARABLE", str(exc), status_code=409) from exc
    return ReviewComparisonOut(**found)


async def list_runs(
    db: AsyncSession,
    review_set_id: uuid.UUID,
    *,
    outcome: Outcome | None,
    limit: int,
    offset: int,
) -> list[AgentRunOut]:
    if await db.scalar(select(ReviewSet.id).where(ReviewSet.id == review_set_id)) is None:
        raise NotFoundError(f"找不到審查 {review_set_id}")
    stmt = runs_stmt(review_set_id, outcome.value if outcome else None).limit(limit).offset(offset)
    return [AgentRunOut(**_fields(AgentRunOut, run)) for run in await db.scalars(stmt)]


async def get_run(db: AsyncSession, run_id: uuid.UUID) -> AgentRunDetailOut:
    run = await db.get(AgentRun, run_id)
    if run is None:
        raise NotFoundError(f"找不到分析 {run_id}")
    steps = [AgentStepOut(**_fields(AgentStepOut, x)) for x in await db.scalars(steps_stmt(run_id))]
    calls = [
        ToolCallOut(**_fields(ToolCallOut, x)) for x in await db.scalars(tool_calls_stmt(run_id))
    ]
    return AgentRunDetailOut(**_fields(AgentRunDetailOut, run, steps=steps, tool_calls=calls))


def review_options(settings: Settings) -> ReviewOptionsOut:
    is_enabled = settings.llm_provider != "disabled"
    try:
        identity = provider_identity(settings) if is_enabled else None
    except ReviewJobError as exc:
        raise AppError("LLM_NOT_CONFIGURED", str(exc), status_code=409) from exc
    return ReviewOptionsOut(
        is_enabled=is_enabled,
        provider=settings.llm_provider,
        model=identity.model if identity else None,
        is_simulated=identity.is_simulated if identity else False,
        knowledge_cutoff=identity.knowledge_cutoff if identity else None,
        pipelines=[pipeline.value for pipeline in Pipeline],
        max_setups=settings.review_max_setups,
        max_total_tokens=settings.review_max_total_tokens,
    )
