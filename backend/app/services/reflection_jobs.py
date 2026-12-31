"""反思工作：建立、人工審核，以及它的各種錯誤。API 與 worker 共用，不載入 LLM 的 SDK。"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.models import MemoryEpisode, MemoryReflection
from app.services.job_runner import JobKind, fail_interrupted_jobs, utc_now
from app.services.memory import APPROVED, DRAFT, REJECTED, REVOKED
from app.services.review_jobs import ProviderIdentity

RUN_REFLECTION_TASK = "memory.reflect"
_ACTIVE = (JobStatus.PENDING.value, JobStatus.RUNNING.value)
# 每一種審核動作：原本必須是什麼狀態
_REQUIRED = {APPROVED: DRAFT, REJECTED: DRAFT, REVOKED: APPROVED}


class ReflectionJobError(Exception):
    """可以直接告訴使用者的反思錯誤（訊息不含內部細節）。"""


class ReflectionNotFoundError(LookupError):
    pass


class ReflectionAlreadyRunningError(RuntimeError):
    """同一份反思正由另一個執行者執行中。"""


class ReflectionConflictError(Exception):
    """目前的狀態不能做這個動作。"""


REFLECTION_JOB = JobKind(
    model=MemoryReflection,
    noun="反思",
    user_error=ReflectionJobError,
    not_found=ReflectionNotFoundError,
    already_running=ReflectionAlreadyRunningError,
    interrupted_message="執行中斷：worker 在反思完成前停止，沒有產生草稿。請重試",
)


def active_count(session: Session, episode_id: uuid.UUID | None = None) -> int:
    stmt = (
        select(func.count())
        .select_from(MemoryReflection)
        .where(MemoryReflection.status.in_(_ACTIVE))
    )
    if episode_id is not None:
        stmt = stmt.where(MemoryReflection.episode_id == episode_id)
    return session.scalar(stmt) or 0


def _require_idle(session: Session, episode_id: uuid.UUID) -> None:
    """鎖住案例再檢查：同時送來的兩個請求不會各建立一份、各花一次錢。"""
    stmt = select(MemoryEpisode.id).where(MemoryEpisode.id == episode_id).with_for_update()
    if session.scalar(stmt) is None:
        raise LookupError(f"找不到記憶案例 {episode_id}")
    if active_count(session, episode_id):
        raise ReflectionConflictError("這個案例已經有進行中的反思，請等它完成")


def create_reflection(
    session: Session,
    episode_id: uuid.UUID,
    *,
    identity: ProviderIdentity,
    max_total_tokens: int,
    requested_by: str,
) -> MemoryReflection:
    _require_idle(session, episode_id)
    record = MemoryReflection(
        id=uuid.uuid4(),
        episode_id=episode_id,
        provider=identity.provider,
        model=identity.model,
        effort=identity.effort,
        provider_profile=identity.profile,
        is_simulated=identity.is_simulated,
        max_total_tokens=max_total_tokens,
        status=JobStatus.PENDING.value,
        attempts=0,
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_tokens=0,
        requested_by=requested_by,
        created_at=utc_now(),
    )
    session.add(record)
    session.flush()
    return record


def lock_reflection(session: Session, reflection_id: uuid.UUID) -> MemoryReflection:
    stmt = select(MemoryReflection).where(MemoryReflection.id == reflection_id).with_for_update()
    record = session.scalar(stmt)
    if record is None:
        raise LookupError(f"找不到反思 {reflection_id}")
    return record


def lock_for_retry(session: Session, reflection_id: uuid.UUID) -> MemoryReflection:
    """要重試的反思。已經完成的不能重試；同一個案例不能同時有兩份在執行。"""
    record = lock_reflection(session, reflection_id)
    if record.status == JobStatus.SUCCEEDED.value:
        raise ReflectionConflictError(f"反思 {reflection_id} 已經完成")
    if record.status == JobStatus.FAILED.value:
        _require_idle(session, record.episode_id)
    return record


def review_reflection(
    session: Session, reflection_id: uuid.UUID, *, to: str, actor: str, note: str | None
) -> MemoryReflection:
    """人工審核：核准、退回草稿，或撤回已核准的。撤回保留核准的時刻，過去的分析才查得到依據。"""
    record = lock_reflection(session, reflection_id)
    if record.review_status != _REQUIRED[to]:
        current = record.review_status or "尚未完成"
        raise ReflectionConflictError(
            f"只有 {_REQUIRED[to]} 的反思可以改成 {to}（目前是 {current}）"
        )
    record.review_status = to
    if to == REVOKED:
        record.revoked_at = utc_now()
        return record
    record.reviewed_by = actor
    record.reviewed_at = utc_now()
    record.review_note = note
    return record


def fail_interrupted_reflections(session: Session) -> list[uuid.UUID]:
    return fail_interrupted_jobs(session, REFLECTION_JOB)
