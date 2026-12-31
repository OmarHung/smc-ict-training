"""LLM 審查的 Celery 工作。"""

import logging
import uuid
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready

from app.adapters.llm.registry import create_llm_provider
from app.core.config import Settings, get_settings
from app.database.session import get_session_factory
from app.models import ReviewSet
from app.modules.agents.runner import RunLimits
from app.modules.llm.provider import LLMNotConfiguredError
from app.modules.llm.types import TokenPrices
from app.services.job_runner import run_job
from app.services.review_jobs import (
    REVIEW_JOB,
    RUN_REVIEW_TASK,
    ReviewAlreadyRunningError,
    ReviewJobError,
    fail_interrupted_reviews,
)
from app.services.review_run import ReviewOptions, run_review
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# 時間到了先等手上的 Setup 做完（每個 Setup 有自己的時間上限）；真的卡住才由這兩個上限接手
SOFT_LIMIT_GRACE_SECONDS = int(RunLimits().max_seconds_per_run) + 60
HARD_LIMIT_GRACE_SECONDS = SOFT_LIMIT_GRACE_SECONDS + 240


def token_prices(settings: Settings) -> TokenPrices | None:
    if settings.llm_provider == "ollama":
        return None
    values = (
        settings.llm_price_input,
        settings.llm_price_output,
        settings.llm_price_cache_read,
        settings.llm_price_cache_write,
    )
    known = [value for value in values if value is not None]
    return TokenPrices(*known) if len(known) == len(values) else None


def _run(session: Any, review_set_id: uuid.UUID, settings: Settings) -> ReviewSet:
    try:
        provider = create_llm_provider(settings)
    except LLMNotConfiguredError as exc:
        message = str(exc)

        def refuse(record: ReviewSet, started: float) -> None:
            raise ReviewJobError(message)

        return run_job(session, REVIEW_JOB, review_set_id, refuse)
    options = ReviewOptions(
        max_bars=settings.backtest_max_bars,
        time_limit_seconds=settings.review_time_limit_seconds,
        prices=token_prices(settings),
    )
    return run_review(
        session,
        review_set_id,
        provider=provider,
        options=options,
        stop_errors=(SoftTimeLimitExceeded,),
    )


@celery_app.task(
    name=RUN_REVIEW_TASK,
    soft_time_limit=get_settings().review_time_limit_seconds + SOFT_LIMIT_GRACE_SECONDS,
    time_limit=get_settings().review_time_limit_seconds + HARD_LIMIT_GRACE_SECONDS,
)
def run_review_task(review_set_id: str) -> dict[str, Any]:
    """執行一份審查。失敗不會自動重試：重試會再花錢，由使用者決定。"""
    session = get_session_factory()()
    try:
        record = _run(session, uuid.UUID(review_set_id), get_settings())
        return {
            "review_set_id": review_set_id,
            "status": record.status,
            "outcomes": record.outcome_counts,
        }
    except ReviewAlreadyRunningError:
        logger.warning("審查 %s 已在執行中，略過這次投遞", review_set_id)
        return {"review_set_id": review_set_id, "status": "skipped"}
    except ReviewJobError as exc:
        return {"review_set_id": review_set_id, "status": "failed", "error": str(exc)}
    finally:
        session.close()


def recover_interrupted_reviews() -> None:
    """worker 啟動時：把上次跑到一半就中斷的審查標成失敗（已完成的 Setup 保留，可以重試）。"""
    try:
        session = get_session_factory()()
    except Exception:
        logger.exception("無法檢查中斷的審查：建立資料庫連線失敗")
        return
    try:
        fail_interrupted_reviews(session)
    except Exception:
        logger.exception("檢查中斷的審查時發生錯誤")
    finally:
        session.close()


@worker_ready.connect
def _on_worker_ready(**_: Any) -> None:
    recover_interrupted_reviews()
