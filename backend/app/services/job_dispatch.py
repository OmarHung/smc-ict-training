"""背景工作派送。API 透過這個介面把工作交給 worker，測試時可以替換成假的派送器。"""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.jobs import JobStatus
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

DISPATCH_FAILED_MESSAGE = "無法派送到背景工作佇列"


class JobDispatcher(Protocol):
    def __call__(self, task_name: str, job_id: str) -> str:
        """派送工作並回傳 task id。"""
        ...


class DispatchableJob(Protocol):
    """可以被派送的工作紀錄（同步工作、分析等）。"""

    id: uuid.UUID
    status: str
    task_id: str | None
    error_message: str | None


def celery_dispatch(task_name: str, job_id: str) -> str:
    """把工作送進佇列。

    - `ignore_result`：工作的結果記錄在資料庫的工作紀錄裡，API 不讀 Celery 的結果，
      所以不需要先連上 result backend（它連不上時會重試很久）。
    - `retry=False`：佇列連不上時立刻回報失敗，由呼叫端決定怎麼處理。
    """
    result = celery_app.send_task(task_name, args=[job_id], ignore_result=True, retry=False)
    return str(result.id)


def get_job_dispatcher() -> JobDispatcher:
    """FastAPI dependency。"""
    return celery_dispatch


async def dispatch_all(
    db: AsyncSession,
    jobs: Sequence[DispatchableJob],
    task_name: str,
    dispatch: JobDispatcher,
    *,
    description: str,
) -> None:
    """依序派送。派送失敗的工作會被標記為 failed，並回報 503，而不是假裝已經排入佇列。

    第一次失敗後就不再嘗試其餘的工作：佇列連不上時每次嘗試都要等到逾時，
    逐一嘗試會讓請求卡住很久，期間的工作又都停在 pending。
    """
    failed: Sequence[DispatchableJob] = ()
    for index, job in enumerate(jobs):
        try:
            job.task_id = await asyncio.to_thread(dispatch, task_name, str(job.id))
        except Exception as exc:
            # 例外訊息可能含有佇列的連線字串，只記錄類別名稱
            logger.error("無法派送%s %s：%s", description, job.id, type(exc).__name__)
            failed = jobs[index:]
            break
    for job in failed:
        job.status = JobStatus.FAILED.value
        job.error_message = DISPATCH_FAILED_MESSAGE
    await db.commit()
    if failed:
        raise AppError(
            "DISPATCH_FAILED",
            f"{len(failed)} 個{description}無法派送到背景工作佇列（請確認 Redis 與 worker 狀態）",
            status_code=503,
        )
