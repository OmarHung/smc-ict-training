"""背景工作派送。API 透過這個介面把工作交給 worker，測試時可以替換成假的派送器。"""

from typing import Protocol

from app.workers.celery_app import celery_app


class JobDispatcher(Protocol):
    def __call__(self, task_name: str, job_id: str) -> str:
        """派送工作並回傳 task id。"""
        ...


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
