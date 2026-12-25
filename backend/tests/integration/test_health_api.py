"""Health check 整合測試：連到真實的 PostgreSQL 與 Redis。"""

import pytest
from httpx import AsyncClient

from app.services.health import get_migration_head

pytestmark = pytest.mark.integration


async def test_readiness_reports_real_database_and_migration_state(
    api_client: AsyncClient,
) -> None:
    response = await api_client.get("/api/v1/health")

    body = response.json()
    components = body["data"]["components"]
    assert response.status_code == 200
    assert body["success"] is True
    assert components["database"]["status"] == "ok"
    assert components["database"]["detail"].startswith("PostgreSQL")
    assert components["database"]["latency_ms"] >= 0
    assert components["migrations"]["status"] == "ok"
    assert get_migration_head() in components["migrations"]["detail"]


async def test_overall_status_reflects_component_states(api_client: AsyncClient) -> None:
    response = await api_client.get("/api/v1/health")

    data = response.json()["data"]
    down = [name for name, c in data["components"].items() if c["status"] == "down"]
    # 測試環境不一定有 Redis / Celery worker：有元件異常時必須如實回報 degraded。
    assert data["status"] == ("degraded" if down else "ok")
