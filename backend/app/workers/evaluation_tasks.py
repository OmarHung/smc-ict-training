"""評估的 Celery 工作。"""

import logging
import uuid
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready

from app.adapters.llm.registry import create_llm_provider
from app.core.config import Settings, get_settings
from app.database.session import get_session_factory
from app.models import LlmEvaluation
from app.modules.llm.provider import LLMNotConfiguredError
from app.services.evaluation_jobs import (
    EVALUATION_JOB,
    RUN_EVALUATION_TASK,
    EvaluationAlreadyRunningError,
    EvaluationJobError,
    fail_interrupted_evaluations,
)
from app.services.evaluation_run import EvaluationOptions, run_evaluation
from app.services.job_runner import run_job
from app.workers.celery_app import celery_app
from app.workers.review_tasks import (
    HARD_LIMIT_GRACE_SECONDS,
    SOFT_LIMIT_GRACE_SECONDS,
    token_prices,
)

logger = logging.getLogger(__name__)


def _run(session: Any, evaluation_id: uuid.UUID, settings: Settings) -> LlmEvaluation:
    try:
        provider = create_llm_provider(settings)
    except LLMNotConfiguredError as exc:
        message = str(exc)

        def refuse(record: LlmEvaluation, started: float) -> None:
            raise EvaluationJobError(message)

        return run_job(session, EVALUATION_JOB, evaluation_id, refuse)
    return run_evaluation(
        session,
        evaluation_id,
        provider=provider,
        options=EvaluationOptions(
            time_limit_seconds=settings.review_time_limit_seconds, prices=token_prices(settings)
        ),
        stop_errors=(SoftTimeLimitExceeded,),
    )


@celery_app.task(
    name=RUN_EVALUATION_TASK,
    soft_time_limit=get_settings().review_time_limit_seconds + SOFT_LIMIT_GRACE_SECONDS,
    time_limit=get_settings().review_time_limit_seconds + HARD_LIMIT_GRACE_SECONDS,
)
def run_evaluation_task(evaluation_id: str) -> dict[str, Any]:
    """執行一份評估。失敗不會自動重試：重試會再花錢，由使用者決定。"""
    session = get_session_factory()()
    try:
        record = _run(session, uuid.UUID(evaluation_id), get_settings())
        return {"evaluation_id": evaluation_id, "status": record.status, "summary": record.summary}
    except EvaluationAlreadyRunningError:
        logger.warning("評估 %s 已在執行中，略過這次投遞", evaluation_id)
        return {"evaluation_id": evaluation_id, "status": "skipped"}
    except EvaluationJobError as exc:
        return {"evaluation_id": evaluation_id, "status": "failed", "error": str(exc)}
    finally:
        session.close()


def recover_interrupted_evaluations() -> None:
    """worker 啟動時：把上次跑到一半就中斷的評估標成失敗（做完的題目保留，可以重試）。"""
    try:
        session = get_session_factory()()
    except Exception:
        logger.exception("無法檢查中斷的評估：建立資料庫連線失敗")
        return
    try:
        fail_interrupted_evaluations(session)
    except Exception:
        logger.exception("檢查中斷的評估時發生錯誤")
    finally:
        session.close()


@worker_ready.connect
def _on_worker_ready(**_: Any) -> None:
    recover_interrupted_evaluations()
