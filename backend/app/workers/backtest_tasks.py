"""回測的 Celery 工作。"""

import logging
import uuid
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.models import BacktestResult
from app.services.backtest_jobs import (
    RUN_BACKTEST_TASK,
    BacktestAlreadyRunningError,
    BacktestJobError,
    fail_interrupted_backtests,
)
from app.services.backtest_run import run_backtest
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# 回測在逐根處理時檢查時間；卡在其他地方（例如等資料庫）時由這兩個上限接手。
# 被硬性上限強制結束的回測會停在 running，worker 下次啟動時由 `recover_interrupted_backtests` 處理。
HARD_LIMIT_GRACE_SECONDS = 300
# 軟性上限先到：在工作裡丟出例外，讓它照一般失敗的流程 rollback 並留下訊息。
SOFT_LIMIT_GRACE_SECONDS = 60


def _result(session: Session, job_id: str, status: str) -> dict[str, Any]:
    rows = session.execute(
        select(BacktestResult.variant, BacktestResult.trade_count, BacktestResult.checksum)
        .where(BacktestResult.job_id == uuid.UUID(job_id))
        .order_by(BacktestResult.position)
    ).all()
    return {
        "backtest_job_id": job_id,
        "status": status,
        "results": [
            {"variant": variant, "trades": trades, "checksum": checksum}
            for variant, trades, checksum in rows
        ],
    }


@celery_app.task(
    name=RUN_BACKTEST_TASK,
    soft_time_limit=get_settings().backtest_time_limit_seconds + SOFT_LIMIT_GRACE_SECONDS,
    time_limit=get_settings().backtest_time_limit_seconds + HARD_LIMIT_GRACE_SECONDS,
)
def run_backtest_task(job_id: str) -> dict[str, Any]:
    """執行一個回測。回測是確定性的運算，失敗不會自動重試（重試的結果一樣）。"""
    settings = get_settings()
    session = get_session_factory()()
    try:
        try:
            job = run_backtest(
                session,
                uuid.UUID(job_id),
                max_bars=settings.backtest_max_bars,
                time_limit_seconds=settings.backtest_time_limit_seconds,
                stop_errors=(SoftTimeLimitExceeded,),
            )
        except BacktestAlreadyRunningError:
            # 訊息被重新投遞，但原本的執行者還在工作：不重複執行
            logger.warning("回測 %s 已在執行中，略過這次投遞", job_id)
            return {"backtest_job_id": job_id, "status": "skipped"}
        except BacktestJobError as exc:
            # 可預期的失敗（例如沒有市場資料）已經寫進工作紀錄，不需要再當成 task 錯誤
            return {"backtest_job_id": job_id, "status": "failed", "error": str(exc)}
        return _result(session, job_id, job.status)
    finally:
        session.close()


def recover_interrupted_backtests() -> None:
    """worker 啟動時：把上次跑到一半就中斷的回測標成失敗。

    這只是讓狀態如實反映，任何錯誤都只記錄下來，不可以讓 worker 因此起不來。
    """
    try:
        session = get_session_factory()()
    except Exception:
        logger.exception("無法檢查中斷的回測：建立資料庫連線失敗")
        return
    try:
        fail_interrupted_backtests(session)
    except Exception:
        logger.exception("檢查中斷的回測時發生錯誤")
    finally:
        session.close()


@worker_ready.connect
def _on_worker_ready(**_: Any) -> None:
    recover_interrupted_backtests()
