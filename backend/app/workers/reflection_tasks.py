"""反思的 Celery 工作。"""

import logging
import uuid
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready

from app.adapters.llm.registry import create_llm_provider
from app.core.config import Settings, get_settings
from app.database.session import get_session_factory
from app.models import MemoryReflection
from app.modules.agents.runner import RunLimits
from app.modules.llm.provider import LLMNotConfiguredError
from app.services.job_runner import run_job
from app.services.reflection_jobs import (
    REFLECTION_JOB,
    RUN_REFLECTION_TASK,
    ReflectionAlreadyRunningError,
    ReflectionJobError,
    fail_interrupted_reflections,
)
from app.services.reflection_run import ReflectionOptions, run_reflection
from app.workers.celery_app import celery_app
from app.workers.review_tasks import token_prices

logger = logging.getLogger(__name__)

# 反思自己有時間上限；真的卡住才由這兩個上限接手
SOFT_LIMIT_SECONDS = int(RunLimits().max_seconds_per_run) + 60
HARD_LIMIT_SECONDS = SOFT_LIMIT_SECONDS + 240


def _run(session: Any, reflection_id: uuid.UUID, settings: Settings) -> MemoryReflection:
    try:
        provider = create_llm_provider(settings)
    except LLMNotConfiguredError as exc:
        message = str(exc)

        def refuse(record: MemoryReflection, started: float) -> None:
            raise ReflectionJobError(message)

        return run_job(session, REFLECTION_JOB, reflection_id, refuse)
    return run_reflection(
        session,
        reflection_id,
        provider=provider,
        options=ReflectionOptions(prices=token_prices(settings)),
        stop_errors=(SoftTimeLimitExceeded,),
    )


@celery_app.task(
    name=RUN_REFLECTION_TASK, soft_time_limit=SOFT_LIMIT_SECONDS, time_limit=HARD_LIMIT_SECONDS
)
def run_reflection_task(reflection_id: str) -> dict[str, Any]:
    """執行一份反思。失敗不會自動重試：重試會再花錢，由使用者決定。"""
    session = get_session_factory()()
    try:
        record = _run(session, uuid.UUID(reflection_id), get_settings())
        return {"reflection_id": reflection_id, "status": record.status}
    except ReflectionAlreadyRunningError:
        logger.warning("反思 %s 已在執行中，略過這次投遞", reflection_id)
        return {"reflection_id": reflection_id, "status": "skipped"}
    except ReflectionJobError as exc:
        return {"reflection_id": reflection_id, "status": "failed", "error": str(exc)}
    finally:
        session.close()


def recover_interrupted_reflections() -> None:
    """worker 啟動時：把上次跑到一半就中斷的反思標成失敗（可以重試）。"""
    try:
        session = get_session_factory()()
    except Exception:
        logger.exception("無法檢查中斷的反思：建立資料庫連線失敗")
        return
    try:
        fail_interrupted_reflections(session)
    except Exception:
        logger.exception("檢查中斷的反思時發生錯誤")
    finally:
        session.close()


@worker_ready.connect
def _on_worker_ready(**_: Any) -> None:
    recover_interrupted_reflections()
