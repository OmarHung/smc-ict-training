"""市場資料同步的 Celery 工作。"""

import logging
import uuid
from typing import Any

from sqlalchemy import select

from app.adapters.exchanges.registry import get_provider
from app.database.session import get_session_factory
from app.models import DataSyncJob, Exchange, TradingSymbol
from app.modules.market_data.errors import ProviderUnavailableError
from app.services.market_sync import (
    SyncJobAlreadyRunningError,
    SyncJobNotFoundError,
    run_sync_job,
)
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

RUN_SYNC_JOB_TASK = "market.run_sync_job"
RETRY_BACKOFF_SECONDS = 30
RETRY_BACKOFF_MAX_SECONDS = 600
MAX_RETRIES = 5


@celery_app.task(
    name=RUN_SYNC_JOB_TASK,
    autoretry_for=(ProviderUnavailableError,),
    retry_backoff=RETRY_BACKOFF_SECONDS,
    retry_backoff_max=RETRY_BACKOFF_MAX_SECONDS,
    retry_jitter=True,
    max_retries=MAX_RETRIES,
)
def run_sync_job_task(job_id: str) -> dict[str, Any]:
    """執行同步工作。資料來源暫時無法使用時會自動重試，並從進度游標繼續。"""
    session = get_session_factory()()
    try:
        exchange_code = session.scalar(
            select(Exchange.code)
            .join(TradingSymbol, TradingSymbol.exchange_id == Exchange.id)
            .join(DataSyncJob, DataSyncJob.symbol_id == TradingSymbol.id)
            .where(DataSyncJob.id == uuid.UUID(job_id))
        )
        if exchange_code is None:
            raise SyncJobNotFoundError(f"找不到同步工作 {job_id}")
        try:
            job = run_sync_job(session, get_provider(exchange_code), uuid.UUID(job_id))
        except SyncJobAlreadyRunningError:
            # 訊息被重新投遞，但原本的執行者還在工作：不重複執行
            logger.warning("同步工作 %s 已在執行中，略過這次投遞", job_id)
            return {"job_id": job_id, "status": "skipped"}
        return {
            "job_id": job_id,
            "status": job.status,
            "rows_fetched": job.rows_fetched,
            "rows_inserted": job.rows_inserted,
            "rows_updated": job.rows_updated,
            "rows_rejected": job.rows_rejected,
        }
    finally:
        session.close()
