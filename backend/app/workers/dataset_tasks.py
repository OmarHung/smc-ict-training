"""資料集建置的 Celery 工作。"""

import logging
import uuid
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.services.dataset_build import (
    DatasetAlreadyBuildingError,
    DatasetBuildError,
    build_dataset,
    fail_interrupted_builds,
)
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

BUILD_DATASET_TASK = "datasets.build"
# 建置本身會在設定的時間上限自行停止並留下清楚的訊息；這是它卡住（例如等不到資料庫）時的最後防線。
# 被這個上限強制結束的建置會停在 running，由 `recover_interrupted_builds` 在 worker 下次啟動時處理。
HARD_LIMIT_GRACE_SECONDS = 300
# 軟性上限先到：在工作裡丟出例外，讓它照一般失敗的流程 rollback 並留下訊息。
# 比設定的上限晚一點，正常情況由工作自己的檢查先停下來（訊息比較具體）。
SOFT_LIMIT_GRACE_SECONDS = 60


@celery_app.task(
    name=BUILD_DATASET_TASK,
    soft_time_limit=get_settings().dataset_time_limit_seconds + SOFT_LIMIT_GRACE_SECONDS,
    time_limit=get_settings().dataset_time_limit_seconds + HARD_LIMIT_GRACE_SECONDS,
)
def build_dataset_task(version_id: str) -> dict[str, Any]:
    """建置一個資料集版本。建置是確定性的運算，失敗不會自動重試（重試的結果一樣）。"""
    settings = get_settings()
    session = get_session_factory()()
    try:
        try:
            version = build_dataset(
                session,
                uuid.UUID(version_id),
                max_bars=settings.dataset_max_bars,
                time_limit_seconds=settings.dataset_time_limit_seconds,
                stop_errors=(SoftTimeLimitExceeded,),
            )
        except DatasetAlreadyBuildingError:
            # 訊息被重新投遞，但原本的執行者還在工作：不重複執行
            logger.warning("資料集版本 %s 已在建置中，略過這次投遞", version_id)
            return {"dataset_version_id": version_id, "status": "skipped"}
        except DatasetBuildError as exc:
            # 可預期的失敗（例如範圍內沒有資料）已經寫進版本紀錄，不需要再當成 task 錯誤
            return {"dataset_version_id": version_id, "status": "failed", "error": str(exc)}
        return {
            "dataset_version_id": version_id,
            "status": version.status,
            "setup_count": version.setup_count,
            "sample_count": version.sample_count,
            "quality_status": version.quality_status,
            "content_checksum": version.content_checksum,
        }
    finally:
        session.close()


def recover_interrupted_builds() -> None:
    """worker 啟動時：把上次建置到一半就中斷的資料集版本標成失敗。

    這只是讓狀態如實反映，任何錯誤都只記錄下來，不可以讓 worker 因此起不來。
    """
    try:
        session = get_session_factory()()
    except Exception:
        logger.exception("無法檢查中斷的資料集建置：建立資料庫連線失敗")
        return
    try:
        fail_interrupted_builds(session)
    except Exception:
        logger.exception("檢查中斷的資料集建置時發生錯誤")
    finally:
        session.close()


@worker_ready.connect
def _on_worker_ready(**_: Any) -> None:
    recover_interrupted_builds()
