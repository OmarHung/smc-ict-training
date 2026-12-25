"""Health check：實際連線檢查各個外部依賴，不回傳假的「正常」狀態。"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import lru_cache

from alembic.config import Config
from alembic.script import ScriptDirectory
from redis import asyncio as aioredis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import APP_VERSION, BACKEND_DIR, Settings
from app.schemas.system import ComponentHealth, HealthReport, OverallState

logger = logging.getLogger(__name__)

CHECK_TIMEOUT_SECONDS = 3.0
WORKER_PING_TIMEOUT_SECONDS = 1.0
CRITICAL_COMPONENTS = frozenset({"database"})


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


async def _guarded(name: str, check: Callable[[], Awaitable[ComponentHealth]]) -> ComponentHealth:
    """執行單一檢查；逾時或例外都視為 down，並把原因寫入日誌。"""
    try:
        return await asyncio.wait_for(check(), timeout=CHECK_TIMEOUT_SECONDS)
    except TimeoutError:
        logger.warning("health check 逾時：%s", name)
        return ComponentHealth(status="down", detail=f"檢查逾時（>{CHECK_TIMEOUT_SECONDS:.0f}s）")
    except Exception as exc:
        logger.warning("health check 失敗：%s — %s", name, exc)
        return ComponentHealth(status="down", detail=f"{type(exc).__name__}：無法連線或查詢失敗")


@lru_cache
def get_migration_head() -> str | None:
    """程式碼中最新的 Alembic revision。"""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return ScriptDirectory.from_config(config).get_current_head()


async def check_database(session: AsyncSession) -> ComponentHealth:
    started = time.perf_counter()
    version = (await session.execute(text("SHOW server_version"))).scalar_one()
    return ComponentHealth(
        status="ok", detail=f"PostgreSQL {version}", latency_ms=_elapsed_ms(started)
    )


async def check_migrations(session: AsyncSession) -> ComponentHealth:
    head = get_migration_head()
    exists = (await session.execute(text("SELECT to_regclass('alembic_version')"))).scalar_one()
    if exists is None:
        return ComponentHealth(status="down", detail="尚未執行 migration（找不到 alembic_version）")
    current = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar()
    if current != head:
        return ComponentHealth(
            status="down", detail=f"資料庫 revision {current}，程式碼 head {head}"
        )
    return ComponentHealth(status="ok", detail=f"revision {current} (head)")


async def check_redis(redis_url: str) -> ComponentHealth:
    started = time.perf_counter()
    client = aioredis.from_url(
        redis_url,
        socket_connect_timeout=CHECK_TIMEOUT_SECONDS,
        socket_timeout=CHECK_TIMEOUT_SECONDS,
    )
    try:
        await client.ping()
    finally:
        await client.aclose()
    return ComponentHealth(status="ok", detail="PONG", latency_ms=_elapsed_ms(started))


def _ping_workers() -> int:
    from app.workers.celery_app import celery_app

    # limit=1：收到第一個 worker 的回應就返回，不必等滿 timeout。
    replies = celery_app.control.ping(timeout=WORKER_PING_TIMEOUT_SECONDS, limit=1)
    return len(replies or [])


async def check_worker() -> ComponentHealth:
    started = time.perf_counter()
    count = await asyncio.to_thread(_ping_workers)
    if count == 0:
        return ComponentHealth(status="down", detail="沒有 Celery worker 回應")
    return ComponentHealth(
        status="ok", detail="Celery worker 有回應", latency_ms=_elapsed_ms(started)
    )


def summarize(components: dict[str, ComponentHealth]) -> OverallState:
    """關鍵元件（資料庫）異常 → down；其他元件異常 → degraded。"""
    down = {name for name, health in components.items() if health.status == "down"}
    if down & CRITICAL_COMPONENTS:
        return "down"
    return "degraded" if down else "ok"


async def build_health_report(session: AsyncSession, settings: Settings) -> HealthReport:
    database = await _guarded("database", lambda: check_database(session))
    if database.status == "ok":
        migrations = await _guarded("migrations", lambda: check_migrations(session))
    else:
        migrations = ComponentHealth(status="down", detail="資料庫無法連線，無法檢查 migration")

    redis = await _guarded("redis", lambda: check_redis(settings.redis_url))
    if redis.status == "ok":
        worker = await _guarded("worker", check_worker)
    else:
        worker = ComponentHealth(status="down", detail="Redis（broker）無法連線，無法檢查 worker")

    components = {
        "database": database,
        "migrations": migrations,
        "redis": redis,
        "worker": worker,
    }
    return HealthReport(
        status=summarize(components),
        version=APP_VERSION,
        environment=settings.environment,
        timestamp=datetime.now(UTC),
        components=components,
    )
