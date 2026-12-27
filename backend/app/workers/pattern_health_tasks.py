"""每週型態準度的 Celery 工作：由排程觸發，只讀取行情。"""

import logging

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.services.pattern_health import PATTERN_HEALTH_TASK, update_pattern_health
from app.services.research_data import ResearchDataError
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)
SOFT_LIMIT_SECONDS = 600
HARD_LIMIT_SECONDS = 660


@celery_app.task(
    name=PATTERN_HEALTH_TASK, soft_time_limit=SOFT_LIMIT_SECONDS, time_limit=HARD_LIMIT_SECONDS
)
def pattern_health_task() -> dict[str, int]:
    session = get_session_factory()()
    try:
        return {"written": update_pattern_health(session, get_settings().data_dir)}
    except ResearchDataError as exc:
        # 沒有研究資料的環境（例如新安裝）不計算；曾經有過結果時，監控會提醒太久沒有更新
        logger.warning("型態準度沒有計算：%s", exc)
        return {"written": 0}
    finally:
        session.close()
