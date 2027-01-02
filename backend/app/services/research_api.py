"""策略研究 API 的應用層流程（async）。只登記、派送與查詢；計算都在 worker。"""

import uuid
from dataclasses import asdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError
from app.core.jobs import JobStatus
from app.models import ResearchExperiment, ResearchHoldoutRun
from app.modules.research.catalog import (
    CATALOG_VERSION,
    DEVELOPMENT,
    FEATURES,
    HOLDOUT,
    PATTERNS,
    POLICY,
    TIMEFRAMES,
    DataWindow,
)
from app.schemas.research import (
    CatalogData,
    CatalogFeature,
    CatalogPattern,
    ExperimentOut,
    ExperimentRequest,
    HoldoutRequest,
    HoldoutRunOut,
    ResearchCatalogOut,
    ResearchJobOut,
)
from app.services.audit import record_audit
from app.services.job_dispatch import JobDispatcher, dispatch_all
from app.services.job_runner import reopen_if_stopped
from app.services.research_jobs import (
    RUN_EXPERIMENT_TASK,
    RUN_HOLDOUT_TASK,
    DuplicateExperimentError,
    HoldoutUsedError,
    ResearchJobError,
    TrialBudgetError,
    open_holdout,
    register_experiment,
    used_trials,
)
from app.services.research_proposals import reserved_trials

EXPERIMENT_DESCRIPTION = "研究實驗"
HOLDOUT_DESCRIPTION = "封存資料驗收"
_CODES: tuple[tuple[type[ResearchJobError], str], ...] = (
    (DuplicateExperimentError, "EXPERIMENT_ALREADY_REGISTERED"),
    (TrialBudgetError, "TRIAL_BUDGET_EXCEEDED"),
    (HoldoutUsedError, "HOLDOUT_ALREADY_USED"),
)


def _out[T: ResearchJobOut](schema: type[T], record: Any) -> T:
    return schema(**{name: getattr(record, name) for name in schema.model_fields})


def _refusal(exc: ResearchJobError) -> AppError:
    code = next((code for kind, code in _CODES if isinstance(exc, kind)), "RESEARCH_NOT_ALLOWED")
    return AppError(code, str(exc), status_code=409)


def _audit(
    db: AsyncSession,
    record: ResearchExperiment | ResearchHoldoutRun,
    action: str,
    actor: str,
    request_ip: str | None,
    detail: dict[str, Any],
) -> None:
    record_audit(
        db,
        actor=actor,
        action=f"research.{action}",
        target_type=record.__tablename__,
        target_id=str(record.id),
        request_ip=request_ip,
        detail=detail,
    )


def _data(window: DataWindow) -> CatalogData:
    return CatalogData(
        key=window.key,
        label=window.label,
        start=window.start,
        end=window.end,
        symbols=[symbol for symbol, _ in window.digests],
    )


async def _holdout_run(db: AsyncSession, *, lock: bool = False) -> ResearchHoldoutRun | None:
    stmt = select(ResearchHoldoutRun).where(ResearchHoldoutRun.data_key == HOLDOUT.key)
    return await db.scalar(stmt.with_for_update() if lock else stmt)


async def get_catalog(db: AsyncSession) -> ResearchCatalogOut:
    return ResearchCatalogOut(
        version=CATALOG_VERSION,
        patterns=[CatalogPattern(key=item.key, label=item.label) for item in PATTERNS.values()],
        timeframes=[item.value for item in TIMEFRAMES],
        features=[
            CatalogFeature(**{**asdict(item), "choices": list(item.choices)})
            for item in FEATURES.values()
        ],
        policy=asdict(POLICY),
        development=_data(DEVELOPMENT),
        holdout=_data(HOLDOUT),
        is_holdout_used=await _holdout_run(db) is not None,
        used_trials=await db.run_sync(used_trials),
        reserved_trials=await db.run_sync(reserved_trials),
    )


async def create_experiment(
    db: AsyncSession,
    request: ExperimentRequest,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> ExperimentOut:
    """登記並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    try:
        record = await db.run_sync(
            lambda session: register_experiment(
                session,
                name=request.name,
                hypothesis=request.hypothesis,
                pattern=request.pattern,
                timeframe=request.timeframe,
                variants=request.parsed_variants(),
                requested_by=actor,
            )
        )
    except ResearchJobError as exc:
        raise _refusal(exc) from exc
    detail = {"name": record.name, "digest": record.digest, "trial_count": record.trial_count}
    _audit(db, record, "experiment.register", actor, request_ip, detail)
    await db.commit()
    await dispatch_all(
        db, [record], RUN_EXPERIMENT_TASK, dispatch, description=EXPERIMENT_DESCRIPTION
    )
    return _out(ExperimentOut, record)


async def list_experiments(db: AsyncSession, *, limit: int) -> list[ExperimentOut]:
    """最新的在前；沒有通過的也列出來。"""
    stmt = (
        select(ResearchExperiment)
        .order_by(ResearchExperiment.created_at.desc(), ResearchExperiment.id.desc())
        .limit(limit)
    )
    return [_out(ExperimentOut, record) for record in await db.scalars(stmt)]


async def get_experiment(db: AsyncSession, experiment_id: uuid.UUID) -> ExperimentOut:
    record = await db.get(ResearchExperiment, experiment_id)
    if record is None:
        raise NotFoundError(f"找不到研究實驗 {experiment_id}")
    return _out(ExperimentOut, record)


async def _reopen(
    db: AsyncSession,
    record: ResearchExperiment | ResearchHoldoutRun,
    action: str,
    actor: str,
    request_ip: str | None,
) -> None:
    if record.status == JobStatus.SUCCEEDED.value:
        raise AppError("RESEARCH_ALREADY_SUCCEEDED", "已經完成，不需要重試", status_code=409)
    _audit(db, record, action, actor, request_ip, await reopen_if_stopped(db, record))
    await db.commit()


async def retry_experiment(
    db: AsyncSession,
    experiment_id: uuid.UUID,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> ExperimentOut:
    """重跑沒有完成的實驗；登記的內容不變，不算新的嘗試。"""
    stmt = (
        select(ResearchExperiment).where(ResearchExperiment.id == experiment_id).with_for_update()
    )
    record = await db.scalar(stmt)
    if record is None:
        raise NotFoundError(f"找不到研究實驗 {experiment_id}")
    await _reopen(db, record, "experiment.retry", actor, request_ip)
    await dispatch_all(
        db, [record], RUN_EXPERIMENT_TASK, dispatch, description=EXPERIMENT_DESCRIPTION
    )
    return _out(ExperimentOut, record)


async def request_holdout(
    db: AsyncSession,
    request: HoldoutRequest,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> HoldoutRunOut:
    try:
        record = await db.run_sync(
            lambda session: open_holdout(session, request.experiment_ids, requested_by=actor)
        )
    except ResearchJobError as exc:
        raise _refusal(exc) from exc
    detail = {"data_key": record.data_key, "candidates": record.candidates}
    _audit(db, record, "holdout.open", actor, request_ip, detail)
    await db.commit()
    await dispatch_all(db, [record], RUN_HOLDOUT_TASK, dispatch, description=HOLDOUT_DESCRIPTION)
    return _out(HoldoutRunOut, record)


async def get_holdout(db: AsyncSession) -> HoldoutRunOut | None:
    record = await _holdout_run(db)
    return None if record is None else _out(HoldoutRunOut, record)


async def retry_holdout(
    db: AsyncSession, *, actor: str, request_ip: str | None, dispatch: JobDispatcher
) -> HoldoutRunOut:
    """驗收沒有跑完時重跑；送驗的條件在開封時就凍結了，不能換。"""
    record = await _holdout_run(db, lock=True)
    if record is None:
        raise NotFoundError("封存資料還沒有打開過")
    await _reopen(db, record, "holdout.retry", actor, request_ip)
    await dispatch_all(db, [record], RUN_HOLDOUT_TASK, dispatch, description=HOLDOUT_DESCRIPTION)
    return _out(HoldoutRunOut, record)
