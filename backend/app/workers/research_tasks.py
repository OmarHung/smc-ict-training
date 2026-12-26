"""策略研究的 Celery 工作。只讀取本機的研究資料，不碰模擬交易與正式策略。"""

import logging
import uuid
from collections.abc import Callable
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.services.research_jobs import (
    RUN_EXPERIMENT_TASK,
    RUN_HOLDOUT_TASK,
    ResearchAlreadyRunningError,
    ResearchJobError,
    fail_interrupted_research,
)
from app.services.research_run import run_experiment, run_holdout
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)
SOFT_LIMIT_SECONDS = 900
HARD_LIMIT_SECONDS = 960


def _execute(run: Callable[..., Any], job_id: str) -> dict[str, Any]:
    session = get_session_factory()()
    try:
        record = run(
            session,
            uuid.UUID(job_id),
            data_dir=get_settings().data_dir,
            stop_errors=(SoftTimeLimitExceeded,),
        )
        return {"id": job_id, "status": record.status}
    except ResearchAlreadyRunningError:
        logger.warning("研究工作 %s 已在執行中，略過這次投遞", job_id)
        return {"id": job_id, "status": "skipped"}
    except ResearchJobError as exc:
        return {"id": job_id, "status": "failed", "error": str(exc)}
    finally:
        session.close()


@celery_app.task(
    name=RUN_EXPERIMENT_TASK, soft_time_limit=SOFT_LIMIT_SECONDS, time_limit=HARD_LIMIT_SECONDS
)
def run_experiment_task(experiment_id: str) -> dict[str, Any]:
    return _execute(run_experiment, experiment_id)


@celery_app.task(
    name=RUN_HOLDOUT_TASK, soft_time_limit=SOFT_LIMIT_SECONDS, time_limit=HARD_LIMIT_SECONDS
)
def run_holdout_task(run_id: str) -> dict[str, Any]:
    return _execute(run_holdout, run_id)


def recover_interrupted_research() -> None:
    """worker 啟動時：把上次跑到一半就中斷的工作標成失敗，可以重試。"""
    try:
        session = get_session_factory()()
    except Exception:
        logger.exception("無法檢查中斷的研究工作：建立資料庫連線失敗")
        return
    try:
        fail_interrupted_research(session)
    except Exception:
        logger.exception("檢查中斷的研究工作時發生錯誤")
    finally:
        session.close()


@worker_ready.connect
def _on_worker_ready(**_: Any) -> None:
    recover_interrupted_research()
