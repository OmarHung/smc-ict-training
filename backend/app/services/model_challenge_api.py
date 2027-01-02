"""模型比較 API 的應用層流程（async）：建立、重新執行與查詢。實際的訓練與比較在 worker。"""

import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError
from app.core.jobs import JobStatus
from app.models import DatasetVersion, ModelChallenge, ModelRecord
from app.schemas.training import ChallengeOut, ChallengeRequest, ModelRefOut
from app.services.audit import record_audit
from app.services.job_dispatch import JobDispatcher, dispatch_all
from app.services.job_runner import reopen_if_stopped
from app.services.model_challenges import (
    RUN_CHALLENGE_TASK,
    ChallengeConflictError,
    ModelChallengeNotFoundError,
    create_challenge,
)

JOB_DESCRIPTION = "模型比較"
CONFLICT = 409


async def _model_ref(db: AsyncSession, model_id: uuid.UUID | None) -> ModelRefOut | None:
    model = await db.get(ModelRecord, model_id) if model_id else None
    return ModelRefOut(id=model.id, name=model.name, version=model.version) if model else None


async def _out(db: AsyncSession, record: ModelChallenge) -> ChallengeOut:
    version = (
        await db.get_one(DatasetVersion, record.dataset_version_id)
        if record.dataset_version_id
        else None
    )
    return ChallengeOut(
        id=record.id,
        status=record.status,
        stage=record.stage,
        champion=await _model_ref(db, record.champion_id),
        challenger=await _model_ref(db, record.challenger_id),
        is_retraining=version is not None,
        data_until=version.range_end if version else None,
        policy=record.policy,
        report=record.report,
        passed=record.passed,
        attempts=record.attempts,
        error_message=record.error_message,
        requested_by=record.requested_by,
        created_at=record.created_at,
        started_at=record.started_at,
        finished_at=record.finished_at,
    )


async def request_challenge(
    db: AsyncSession,
    champion_id: uuid.UUID,
    request: ChallengeRequest,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> ChallengeOut:
    """檢查 → 建立比較並寫入稽核紀錄（同一個交易）→ 派送給 worker。"""
    try:
        record = await db.run_sync(
            lambda session: create_challenge(
                session, champion_id, challenger_id=request.challenger_id, requested_by=actor
            )
        )
    except ChallengeConflictError as exc:
        raise AppError("MODEL_CHALLENGE_CONFLICT", str(exc), status_code=CONFLICT) from exc
    except ModelChallengeNotFoundError as exc:
        raise NotFoundError(str(exc)) from exc
    record_audit(
        db,
        actor=actor,
        action="model.challenge.request",
        target_type="model_challenge",
        target_id=str(record.id),
        request_ip=request_ip,
        detail={
            "champion_id": str(champion_id),
            "challenger_id": str(request.challenger_id) if request.challenger_id else None,
            "is_retraining": record.dataset_version_id is not None,
        },
    )
    await db.commit()
    await dispatch_all(db, [record], RUN_CHALLENGE_TASK, dispatch, description=JOB_DESCRIPTION)
    return await _out(db, record)


async def retry_challenge(
    db: AsyncSession,
    challenge_id: uuid.UUID,
    *,
    actor: str,
    request_ip: str | None,
    dispatch: JobDispatcher,
) -> ChallengeOut:
    """重新執行沒有完成的比較；已經完成的步驟（資料集、訓練）不會重做。"""
    record = await db.get(ModelChallenge, challenge_id, with_for_update=True)
    if record is None:
        raise NotFoundError(f"找不到模型比較 {challenge_id}")
    if record.status == JobStatus.SUCCEEDED.value:
        raise AppError(
            "MODEL_CHALLENGE_CONFLICT", "這個比較已經完成，結果不會重算", status_code=CONFLICT
        )
    detail = await reopen_if_stopped(db, record)
    record_audit(
        db,
        actor=actor,
        action="model.challenge.retry",
        target_type="model_challenge",
        target_id=str(record.id),
        request_ip=request_ip,
        detail=detail,
    )
    await db.commit()
    await dispatch_all(db, [record], RUN_CHALLENGE_TASK, dispatch, description=JOB_DESCRIPTION)
    return await _out(db, record)


async def list_challenges(db: AsyncSession, model_id: uuid.UUID) -> list[ChallengeOut]:
    """這個模型參加過的所有比較（當衛冕者或挑戰者），沒有通過的也列出來；新的在前。"""
    if await db.get(ModelRecord, model_id) is None:
        raise NotFoundError(f"找不到模型 {model_id}")
    stmt = (
        select(ModelChallenge)
        .where(
            or_(ModelChallenge.champion_id == model_id, ModelChallenge.challenger_id == model_id)
        )
        .order_by(ModelChallenge.created_at.desc(), ModelChallenge.id.desc())
    )
    return [await _out(db, record) for record in (await db.scalars(stmt)).all()]
