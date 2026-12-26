"""背景工作的共用執行流程（分析、資料集建置都用這一套）。

- 同一個工作同時只有一個執行者（以工作 ID 為鍵的 advisory lock）。訊息被重新投遞時，
  還在執行的工作不會被第二個執行者打擾。
- 已經結束的工作（成功或失敗）不會因為又收到一則訊息就重跑。失敗的工作要先由使用者明確
  要求重試（`reopen` 改回 pending）才會再執行——同一個工作的訊息可能不只一則（重複按 retry、
  佇列重新投遞），每多一則就重跑一次的話，一個會跑到時間上限的工作會白白多跑好幾個小時。
- 結果只在整個工作成功後才 commit；中途失敗時 rollback，不會留下任何一筆結果。
- 狀態如實反映：失敗時把狀態與錯誤訊息寫回。可以直接告訴使用者的錯誤照原文記錄，
  非預期的例外只留類別名稱（詳細內容在 worker 日誌），避免內部細節透過 API 流出。
- worker 被強制結束時，執行到一半的工作會停在 running；`fail_interrupted_jobs` 負責把
  「狀態是 running、卻沒有任何執行者」的工作標成失敗。
"""

import logging
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Generic, TypeVar

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.database.locks import LockNotAcquiredError, advisory_lock, uuid_lock_key

logger = logging.getLogger(__name__)

MAX_ERROR_MESSAGE_LENGTH = 1000
_FINISHED = frozenset({JobStatus.SUCCEEDED.value, JobStatus.FAILED.value})
INTERNAL_ERROR_MESSAGE = "內部錯誤，詳細內容請查看 worker 日誌"

JobT = TypeVar("JobT")


@dataclass(frozen=True, slots=True)
class JobKind(Generic[JobT]):
    """一種背景工作：它的紀錄存在哪個資料表，以及各種情況要用哪個例外回報。

    `model` 必須有 `id`、`status`、`attempts`、`started_at`、`finished_at`、`error_message`、
    `created_at` 這些欄位。
    """

    model: type[JobT]
    noun: str
    """工作的名稱，用在訊息與日誌裡（例如「分析」）。"""
    user_error: type[Exception]
    """訊息可以直接告訴使用者的例外。"""
    not_found: type[Exception]
    already_running: type[Exception]
    interrupted_message: str


def utc_now() -> datetime:
    return datetime.now(UTC)


@contextmanager
def _exclusive(session: Session, kind: JobKind[Any], job_id: uuid.UUID) -> Iterator[None]:
    try:
        with advisory_lock(session, uuid_lock_key(job_id)):
            yield
    except LockNotAcquiredError as exc:
        raise kind.already_running(f"{kind.noun} {job_id} 正在執行中") from exc


def run_job(
    session: Session,
    kind: JobKind[JobT],
    job_id: uuid.UUID,
    execute: Callable[[JobT, float], None],
) -> JobT:
    """執行工作。`execute(job, started)` 做實際的事（`started` 是 `time.monotonic()` 的起點）。

    失敗時把狀態與錯誤訊息寫回，再把例外往上拋。已經結束的工作（成功或失敗）不會重跑，
    直接回傳；失敗的工作要先 `reopen` 才會再執行。停在 running、卻沒有執行者的工作
    （原本的 worker 被強制結束）會重新執行。
    """
    job = session.get(kind.model, job_id)
    if job is None:
        raise kind.not_found(f"找不到{kind.noun} {job_id}")
    with _exclusive(session, kind, job_id):
        session.refresh(job)  # 取得鎖之後再確認一次狀態
        record: Any = job
        if record.status in _FINISHED:
            logger.info("%s %s 已經結束（%s），略過這則訊息", kind.noun, job_id, record.status)
            return job
        _run_locked(session, kind, job, execute)
        return job


def _run_locked(
    session: Session, kind: JobKind[JobT], job: JobT, execute: Callable[[JobT, float], None]
) -> None:
    record: Any = job
    started = time.monotonic()
    record.status = JobStatus.RUNNING.value
    record.attempts += 1
    record.started_at = utc_now()
    record.finished_at = None
    record.error_message = None
    session.commit()

    job_id = record.id  # 先記下來：連線被丟棄之後，原本的物件讀不到屬性
    try:
        execute(job, started)
        record.status = JobStatus.SUCCEEDED.value
        record.finished_at = utc_now()
        session.commit()
    except Exception as exc:
        record = _discard_changes(session, kind, job_id, record)
        if record is None:  # 工作紀錄在執行期間被刪除，沒有地方可以寫
            logger.error("%s %s 失敗，但工作紀錄已經不存在", kind.noun, job_id, exc_info=exc)
        else:
            _mark_failed(session, kind, record, exc)
        raise
    logger.info("%s完成 id=%s", kind.noun, job_id)


def _discard_changes(session: Session, kind: JobKind[Any], job_id: uuid.UUID, record: Any) -> Any:
    """捨棄這次執行已送出但尚未 commit 的所有結果，回傳可以繼續寫入的工作紀錄。

    工作在等資料庫回應時被執行環境打斷（例如軟性時間上限），那條連線還停在「查詢進行中」，
    rollback 會失敗。這時直接丟棄連線——資料庫會自己捨棄沒有 commit 的內容——再用新的連線
    把工作紀錄讀回來，失敗的狀態才寫得進去。
    """
    try:
        session.rollback()
    except Exception:
        logger.warning("%s %s 的連線無法 rollback，改為丟棄連線", kind.noun, job_id)
        session.invalidate()
        return session.get(kind.model, job_id)
    return record


def _mark_failed(session: Session, kind: JobKind[Any], record: Any, exc: Exception) -> None:
    """寫進工作紀錄的錯誤訊息可以透過 API 讀到，所以非預期的例外只留類別名稱。"""
    if isinstance(exc, kind.user_error):
        logger.warning("%s失敗 id=%s：%s", kind.noun, record.id, exc)
        message = str(exc)[:MAX_ERROR_MESSAGE_LENGTH]
    else:
        logger.error("%s失敗 id=%s（非預期的錯誤）", kind.noun, record.id, exc_info=exc)
        message = f"{type(exc).__name__}：{INTERNAL_ERROR_MESSAGE}"
    record.status = JobStatus.FAILED.value
    record.finished_at = utc_now()
    record.error_message = message
    session.commit()


def reopen(job: Any) -> None:
    """把失敗的工作改回等待執行。

    只有使用者明確要求重試時才呼叫：背景訊息本身不會讓失敗的工作再跑一次。
    """
    job.status = JobStatus.PENDING.value
    job.error_message = None
    job.finished_at = None


async def has_no_executor(db: AsyncSession, job_id: uuid.UUID) -> bool:
    """這個工作現在是不是沒有人在執行。

    執行中的工作持有以工作 ID 為鍵的 advisory lock；拿得到鎖就代表沒有執行者。
    拿到之後立刻放掉，不會把鎖留在 API 的連線上。
    """
    key = {"key": uuid_lock_key(job_id)}
    if not await db.scalar(text("SELECT pg_try_advisory_lock(:key)"), key):
        return False
    await db.execute(text("SELECT pg_advisory_unlock(:key)"), key)
    return True


async def reopen_if_stopped(db: AsyncSession, job: Any) -> dict[str, Any]:
    """使用者要求重試：把已經停下來的工作改回等待執行。回傳要寫進稽核紀錄的內容。

    - failed：改回 pending。
    - running 但沒有執行者（worker 被強制結束、還沒重啟）：同樣改回 pending。不這麼做的話，
      worker 重啟時會先把它標成失敗，接著這次重試的訊息就因為「已經結束」被略過。
    - 其餘（pending，或真的還在執行）：狀態不動，交給 worker 決定。
    """
    previous = job.status
    detail: dict[str, Any] = {"previous_status": previous}
    if previous == JobStatus.FAILED.value:
        reopen(job)
    elif previous == JobStatus.RUNNING.value and await has_no_executor(db, job.id):
        reopen(job)
        detail["abandoned"] = True
    return detail


def fail_interrupted_jobs(session: Session, kind: JobKind[Any]) -> list[uuid.UUID]:
    """把「狀態是 running、卻沒有任何執行者」的工作標成失敗；回傳被標記的工作。

    執行中的工作持有以工作 ID 為鍵的 advisory lock。拿得到鎖，就代表沒有人在執行它——
    原本的執行者已經不在了（worker 被強制結束、容器重啟）。還在執行的工作不會被動到。
    """
    model: Any = kind.model
    stmt = (
        select(model.id)
        .where(model.status == JobStatus.RUNNING.value)
        .order_by(model.created_at, model.id)
    )
    marked: list[uuid.UUID] = []
    for job_id in session.scalars(stmt).all():
        try:
            with advisory_lock(session, uuid_lock_key(job_id)):
                if _mark_interrupted(session, kind, job_id):
                    marked.append(job_id)
        except LockNotAcquiredError:
            continue  # 有人正在執行
    return marked


def _mark_interrupted(session: Session, kind: JobKind[Any], job_id: uuid.UUID) -> bool:
    record: Any = session.get(kind.model, job_id)
    if record is None:
        return False
    session.refresh(record)  # 取得鎖之後再確認一次狀態
    if record.status != JobStatus.RUNNING.value:
        return False
    record.status = JobStatus.FAILED.value
    record.finished_at = utc_now()
    record.error_message = kind.interrupted_message
    session.commit()
    logger.warning("%s %s 在上次執行時中斷，已標記為失敗", kind.noun, job_id)
    return True
