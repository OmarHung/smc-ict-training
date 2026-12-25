"""SMC / ICT 分析的 Celery 工作。"""

import logging
import uuid
from typing import Any

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.services.analysis_run import AnalysisAlreadyRunningError, AnalysisError, run_analysis
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

RUN_ANALYSIS_TASK = "analysis.run"


@celery_app.task(name=RUN_ANALYSIS_TASK)
def run_analysis_task(run_id: str) -> dict[str, Any]:
    """執行一次分析。分析是確定性的運算，失敗不會自動重試（重試的結果一樣）。"""
    session = get_session_factory()()
    try:
        try:
            run = run_analysis(
                session, uuid.UUID(run_id), max_bars=get_settings().analysis_max_bars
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
