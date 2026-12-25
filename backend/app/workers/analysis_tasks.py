"""SMC / ICT 分析的 Celery 工作。"""

import logging
import uuid
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.services.analysis_run import (
    AnalysisAlreadyRunningError,
    AnalysisError,
    fail_interrupted_runs,
    run_analysis,
)
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

RUN_ANALYSIS_TASK = "analysis.run"
# 分析本身會在設定的時間上限自行停止並留下清楚的訊息；這是它卡住（例如等不到資料庫）時的最後防線。
# 被這個上限強制結束的分析會停在 running，由 `recover_interrupted_runs` 在 worker 下次啟動時處理。
HARD_LIMIT_GRACE_SECONDS = 300
# 軟性上限先到：在工作裡丟出例外，讓它照一般失敗的流程 rollback 並留下訊息。
# 比設定的上限晚一點，正常情況由工作自己的檢查先停下來（訊息比較具體）。
SOFT_LIMIT_GRACE_SECONDS = 60


@celery_app.task(
    name=RUN_ANALYSIS_TASK,
    soft_time_limit=get_settings().analysis_time_limit_seconds + SOFT_LIMIT_GRACE_SECONDS,
    time_limit=get_settings().analysis_time_limit_seconds + HARD_LIMIT_GRACE_SECONDS,
)
def run_analysis_task(run_id: str) -> dict[str, Any]:
    """執行一次分析。分析是確定性的運算，失敗不會自動重試（重試的結果一樣）。"""
    settings = get_settings()
    session = get_session_factory()()
    try:
        try:
            run = run_analysis(
                session,
                uuid.UUID(run_id),
                max_bars=settings.analysis_max_bars,
                time_limit_seconds=settings.analysis_time_limit_seconds,
                stop_errors=(SoftTimeLimitExceeded,),
            )
        except AnalysisAlreadyRunningError:
            # 訊息被重新投遞，但原本的執行者還在工作：不重複執行
            logger.warning("分析 %s 已在執行中，略過這次投遞", run_id)
            return {"run_id": run_id, "status": "skipped"}
        except AnalysisError as exc:
            # 可預期的失敗（例如範圍內沒有資料）已經寫進分析紀錄，不需要再當成 task 錯誤
            return {"run_id": run_id, "status": "failed", "error": str(exc)}
        return {
            "run_id": run_id,
            "status": run.status,
            "bars_processed": run.bars_processed,
            "result_counts": run.result_counts,
        }
    finally:
        session.close()


def recover_interrupted_runs() -> None:
    """worker 啟動時：把上次執行到一半就中斷的分析標成失敗。

    這只是讓狀態如實反映，任何錯誤都只記錄下來，不可以讓 worker 因此起不來。
    """
    try:
        session = get_session_factory()()
    except Exception:
        logger.exception("無法檢查中斷的分析：建立資料庫連線失敗")
        return
    try:
        fail_interrupted_runs(session)
    except Exception:
        logger.exception("檢查中斷的分析時發生錯誤")
    finally:
        session.close()


@worker_ready.connect
def _on_worker_ready(**_: Any) -> None:
    recover_interrupted_runs()
