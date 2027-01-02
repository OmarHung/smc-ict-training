"""Celery 應用程式：所有耗時工作（資料同步、分析、訓練、回測、模擬交易）都在這裡執行。"""

from typing import Any

from celery import Celery
from celery.signals import worker_process_init

from app.core.config import get_settings
from app.core.startup import refuse_live_trading
from app.database.session import get_engine

BROKER_CONNECT_TIMEOUT_SECONDS = 3
RESULT_EXPIRES_SECONDS = 24 * 60 * 60
# Redis 佇列在這段時間內沒收到 ack 就會把工作重新投遞給其他 worker。
# 預設是 1 小時，比長時間的回補還短；拉長到 12 小時，再由工作本身的鎖擋掉重複執行。
VISIBILITY_TIMEOUT_SECONDS = 12 * 60 * 60
# 與 `services/paper_sessions.py` 的 TICK_ALL_TASK 相同（有測試確認）；寫在這裡是為了不讓
# 建立 Celery 應用程式時就載入服務層
PAPER_TICK_ALL_TASK = "paper_trading.tick_all"
# 與 `services/observations.py` 的 OBSERVE_ALL_TASK 相同（有測試確認）
OBSERVE_ALL_TASK = "agents.observe_all"
# 與 `services/monitoring_run.py` 的 MONITOR_TASK 相同（有測試確認）
MONITOR_TASK = "monitoring.run"
# 與 `services/pattern_health.py` 的 PATTERN_HEALTH_TASK 相同（有測試確認）
PATTERN_HEALTH_TASK = "monitoring.pattern_health"
# 每週只算一次；每小時看一次是為了等行情補齊，已經算過時什麼都不做
PATTERN_HEALTH_INTERVAL_SECONDS = 60 * 60


def create_celery_app() -> Celery:
    settings = get_settings()
    # worker 與排程都從這裡啟動：API 以外的行程也不可以在「啟用實盤」的設定下執行工作。
    # 其他的啟動檢查（資料庫密碼、管理金鑰）不在這裡做——排程的容器本來就沒有那些設定
    refuse_live_trading(settings)
    app = Celery(
        "smc_ict",
        broker=settings.broker_url,
        backend=settings.result_backend_url,
        include=[
            "app.workers.tasks",
            "app.workers.market_tasks",
            "app.workers.analysis_tasks",
            "app.workers.dataset_tasks",
            "app.workers.training_tasks",
            "app.workers.challenge_tasks",
            "app.workers.backtest_tasks",
            "app.workers.paper_tasks",
            "app.workers.review_tasks",
            "app.workers.reflection_tasks",
            "app.workers.evaluation_tasks",
            "app.workers.observation_tasks",
            "app.workers.monitoring_tasks",
            "app.workers.research_tasks",
            "app.workers.research_proposal_tasks",
            "app.workers.pattern_health_tasks",
        ],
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
        # 排程（celery beat，compose 的 scheduler 服務）：定時處理所有進行中的模擬交易。
        # `expires`：排不到的那一輪直接丟掉——worker 停了一陣子再起來時不會一口氣補跑積下來的每一輪
        beat_schedule={
            "paper-trading-tick": {
                "task": PAPER_TICK_ALL_TASK,
                "schedule": settings.paper_tick_interval_seconds,
                "options": {"expires": settings.paper_tick_interval_seconds},
            },
            # 有沒有要請 LLM 旁觀的新 Setup；沒有進行中的旁觀時什麼都不做
            "observe-paper-trading": {
                "task": OBSERVE_ALL_TASK,
                "schedule": settings.observation_interval_seconds,
                "options": {"expires": settings.observation_interval_seconds},
            },
            "monitoring": {
                "task": MONITOR_TASK,
                "schedule": settings.monitoring_interval_seconds,
                "options": {"expires": settings.monitoring_interval_seconds},
            },
            "pattern-health": {
                "task": PATTERN_HEALTH_TASK,
                "schedule": PATTERN_HEALTH_INTERVAL_SECONDS,
                "options": {"expires": PATTERN_HEALTH_INTERVAL_SECONDS},
            },
        },
    )
    return app


celery_app = create_celery_app()


@worker_process_init.connect
def _drop_inherited_connections(**_: Any) -> None:
    """prefork 的子行程啟動時：丟掉從父行程繼承來的資料庫連線池。

    父行程在啟動時會用資料庫（檢查上次中斷的工作），連線留在連線池裡。之後才 fork 出來的
    子行程（例如某個子行程被時間上限強制結束後的替補）會連同連線池一起複製，與父行程共用
    同一個 socket——兩邊同時使用會讓資料錯亂。`close=False`：只丟掉子行程這一份，不關閉
    socket，那條連線還是父行程的。
    """
    get_engine().dispose(close=False)
