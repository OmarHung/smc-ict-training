"""監控的 Celery 工作：由排程定期觸發。只讀取模擬交易與行情，不會改變它們。"""

from typing import Any

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.services.monitoring_notify import notify
from app.services.monitoring_run import MONITOR_TASK, run_monitoring
from app.workers.celery_app import celery_app

SOFT_LIMIT_SECONDS = 120
HARD_LIMIT_SECONDS = 180


@celery_app.task(
    name=MONITOR_TASK, soft_time_limit=SOFT_LIMIT_SECONDS, time_limit=HARD_LIMIT_SECONDS
)
def monitor_task() -> dict[str, Any]:
    settings = get_settings()
    session = get_session_factory()()
    try:
        checks = run_monitoring(session, settings)
        return {"checks": dict(checks), "notified": notify(session, settings)}
    finally:
        session.close()
