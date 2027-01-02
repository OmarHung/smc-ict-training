"""模型比較的 Celery 工作：重新訓練（需要時）並比較新舊模型。"""

import logging
import uuid
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.models import ModelChallenge
from app.services.model_challenge_run import ChallengeLimits, run_challenge
from app.services.model_challenges import (
    RUN_CHALLENGE_TASK,
    ChallengeAlreadyRunningError,
    ModelChallengeError,
    fail_interrupted_challenges,
)
from app.workers.celery_app import celery_app
from app.workers.training_tasks import record_tracking

logger = logging.getLogger(__name__)

# 建資料集與訓練各自有時間上限；兩個加起來再留一點時間給比較
SOFT_LIMIT_SECONDS = (
    get_settings().dataset_time_limit_seconds + get_settings().training_time_limit_seconds + 300
)
HARD_LIMIT_SECONDS = SOFT_LIMIT_SECONDS + 240


@celery_app.task(
    name=RUN_CHALLENGE_TASK, soft_time_limit=SOFT_LIMIT_SECONDS, time_limit=HARD_LIMIT_SECONDS
)
def run_challenge_task(challenge_id: str) -> dict[str, Any]:
    settings = get_settings()
    session = get_session_factory()()
    key = uuid.UUID(challenge_id)
    try:
        try:
            record = run_challenge(
                session,
                key,
                limits=ChallengeLimits.from_settings(settings),
                stop_errors=(SoftTimeLimitExceeded,),
            )
            result = {"id": challenge_id, "status": record.status, "passed": record.passed}
        except ChallengeAlreadyRunningError:
            logger.warning("模型比較 %s 已在執行中，略過這次投遞", challenge_id)
            return {"id": challenge_id, "status": "skipped"}
        except ModelChallengeError as exc:
            result = {"id": challenge_id, "status": "failed", "error": str(exc)}
        # 比較失敗時，重新訓練出來的模型仍然已經登錄
        finished = session.get_one(ModelChallenge, key)
        if finished.training_job_id is not None:
            record_tracking(session, finished.training_job_id, settings)
        return result
    finally:
        session.close()


def recover_interrupted_challenges() -> None:
    """worker 啟動時：把上次做到一半就中斷的比較標成失敗。"""
    try:
        session = get_session_factory()()
    except Exception:
        logger.exception("無法檢查中斷的模型比較：建立資料庫連線失敗")
        return
    try:
        fail_interrupted_challenges(session)
    except Exception:
        logger.exception("檢查中斷的模型比較時發生錯誤")
    finally:
        session.close()


@worker_ready.connect
def _on_worker_ready(**_: Any) -> None:
    recover_interrupted_challenges()
