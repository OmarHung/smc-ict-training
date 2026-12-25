"""Celery 應用程式：所有耗時工作（資料同步、分析、訓練、回測）都在這裡執行。"""

from celery import Celery

from app.core.config import get_settings

BROKER_CONNECT_TIMEOUT_SECONDS = 3
RESULT_EXPIRES_SECONDS = 24 * 60 * 60
# Redis 佇列在這段時間內沒收到 ack 就會把工作重新投遞給其他 worker。
# 預設是 1 小時，比長時間的回補還短；拉長到 12 小時，再由工作本身的鎖擋掉重複執行。
VISIBILITY_TIMEOUT_SECONDS = 12 * 60 * 60


def create_celery_app() -> Celery:
    settings = get_settings()
    app = Celery(
        "smc_ict",
        broker=settings.broker_url,
        backend=settings.result_backend_url,
        include=["app.workers.tasks", "app.workers.market_tasks", "app.workers.analysis_tasks"],
    )
    app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        # 長時間工作：worker 一次只預取一個，且完成後才 ack，避免 worker 中斷時遺失工作。
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        broker_connection_timeout=BROKER_CONNECT_TIMEOUT_SECONDS,
        broker_transport_options={
            "visibility_timeout": VISIBILITY_TIMEOUT_SECONDS,
            "socket_connect_timeout": BROKER_CONNECT_TIMEOUT_SECONDS,
        },
        redis_socket_connect_timeout=BROKER_CONNECT_TIMEOUT_SECONDS,
        result_expires=RESULT_EXPIRES_SECONDS,
    )
    return app


celery_app = create_celery_app()
