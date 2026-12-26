"""不需要外部服務的 API 測試：envelope、錯誤處理、rate limit、系統資訊。"""

from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.core.body_limit import MAX_REQUEST_BODY_BYTES, BodySizeLimitMiddleware
from app.core.config import APP_VERSION, Settings, get_settings
from app.core.errors import NotFoundError
from app.core.modules import PLATFORM_MODULES
from app.core.security import require_admin
from app.database.session import get_db
from app.main import create_app
from app.schemas.system import ComponentHealth
from app.services import health as health_service
from tests.conftest import TEST_ADMIN_KEY

pytestmark = pytest.mark.unit


class BrokenSession:
    async def execute(self, *_: Any, **__: Any) -> Any:
        raise ConnectionError("connection refused")


async def broken_db() -> AsyncIterator[BrokenSession]:
    yield BrokenSession()


def add_probe_routes(app: FastAPI) -> None:
    """加入只在測試中使用的路由，用來觸發各種錯誤路徑。"""

    @app.get("/probe/not-found")
    async def not_found() -> None:
        raise NotFoundError("找不到資源")

    @app.get("/probe/crash")
    async def crash() -> None:
        raise RuntimeError("內部機密訊息")

    @app.get("/probe/items/{item_id}")
    async def item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    @app.post("/probe/admin")
    async def admin_only(actor: str = Depends(require_admin)) -> dict[str, str]:
        return {"actor": actor}

    @app.post("/probe/echo")
    async def echo(payload: dict[str, Any]) -> dict[str, int]:
        return {"keys": len(payload)}


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = create_app()
    add_probe_routes(app)
    app.dependency_overrides[get_db] = broken_db
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
    app.dependency_overrides.clear()


async def test_liveness_does_not_depend_on_external_services(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": APP_VERSION}


async def test_system_info_reports_configuration_and_module_status(client: AsyncClient) -> None:
    response = await client.get("/api/v1/system/info")

    body = response.json()
    assert response.status_code == 200
    assert body["success"] is True and body["error"] is None
    assert body["data"]["live_trading_enabled"] is False
    assert body["data"]["default_exchange"] == get_settings().default_exchange
    assert [m["key"] for m in body["data"]["modules"]] == [m.key for m in PLATFORM_MODULES]


async def test_readiness_returns_503_envelope_when_database_is_down(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def redis_ok(_: str) -> ComponentHealth:
        return ComponentHealth(status="ok", detail="PONG")

    async def worker_ok() -> ComponentHealth:
        return ComponentHealth(status="ok", detail="1 個 worker 回應")

    # 這是單元測試：不連線真實的 Redis / Celery
    monkeypatch.setattr(health_service, "check_redis", redis_ok)
    monkeypatch.setattr(health_service, "check_worker", worker_ok)

    response = await client.get("/api/v1/health")

    body = response.json()
    assert response.status_code == 503
    assert body["data"]["status"] == "down"
    assert body["data"]["components"]["database"]["status"] == "down"


async def test_app_errors_use_the_response_envelope(client: AsyncClient) -> None:
    response = await client.get("/probe/not-found")

    assert response.status_code == 404
    assert response.json() == {
        "success": False,
        "data": None,
        "error": {"code": "NOT_FOUND", "message": "找不到資源", "details": None},
        "meta": None,
    }


async def test_unknown_routes_use_the_response_envelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "HTTP_404"


async def test_validation_errors_use_the_response_envelope(client: AsyncClient) -> None:
    response = await client.get("/probe/items/not-a-number")

    body = response.json()
    assert response.status_code == 422
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"][0]["loc"] == ["path", "item_id"]


async def test_unexpected_errors_do_not_leak_internal_details(client: AsyncClient) -> None:
    response = await client.get("/probe/crash")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "內部機密訊息" not in response.text


async def test_admin_endpoint_rejects_requests_without_key(client: AsyncClient) -> None:
    response = await client.post("/probe/admin")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


async def test_admin_endpoint_accepts_the_configured_key(client: AsyncClient) -> None:
    response = await client.post("/probe/admin", headers={"X-API-Key": TEST_ADMIN_KEY})

    assert response.status_code == 200
    assert response.json() == {"actor": "admin"}


async def test_request_body_over_the_limit_is_refused_with_the_response_envelope(
    client: AsyncClient,
) -> None:
    body = b'{"junk":"' + b"x" * MAX_REQUEST_BODY_BYTES + b'"}'

    response = await client.post(
        "/probe/echo", content=body, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 413
    assert response.json()["success"] is False
    assert response.json()["error"]["code"] == "HTTP_413"


async def test_oversized_body_is_refused_even_without_the_admin_key(client: AsyncClient) -> None:
    body = b'{"junk":"' + b"x" * MAX_REQUEST_BODY_BYTES + b'"}'

    response = await client.post(
        "/api/v1/datasets/build", content=body, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 413  # 在驗證金鑰、解析內容之前就擋下
    assert response.json()["error"]["code"] == "HTTP_413"


async def test_body_sent_in_chunks_without_a_declared_length_is_also_limited(
    client: AsyncClient,
) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"junk":"'
        for _ in range(MAX_REQUEST_BODY_BYTES // 100_000 + 1):
            yield b"x" * 100_000
        yield b'"}'

    response = await client.post(
        "/probe/echo", content=chunks(), headers={"Content-Type": "application/json"}
    )

    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "HTTP_413"


async def test_oversized_body_is_not_read_at_all_when_its_length_is_declared() -> None:
    received: list[str] = []

    async def receive() -> dict[str, Any]:
        received.append("read")
        return {"type": "http.request", "body": b"", "more_body": False}

    sent: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/datasets/build",
        "raw_path": b"/api/v1/datasets/build",
        "query_string": b"",
        "headers": [
            (b"host", b"test"),
            (b"content-length", str(MAX_REQUEST_BODY_BYTES + 1).encode()),
        ],
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
        "scheme": "http",
        "http_version": "1.1",
    }

    await create_app()(scope, receive, send)

    assert sent[0]["status"] == 413
    assert received == []


async def test_length_that_is_not_a_number_does_not_bypass_the_limit() -> None:
    """`Content-Length` 寫錯時不相信它：照實際收到的位元組數計算。"""
    chunks = [b"x" * 6, b"x" * 6]

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": chunks.pop(0), "more_body": bool(chunks)}

    async def read_everything(scope: Any, receive: Any, send: Any) -> None:
        more = True
        while more:
            more = (await receive())["more_body"]

    async def send(message: dict[str, Any]) -> None:
        raise AssertionError("不應該有回應")

    limited = BodySizeLimitMiddleware(read_everything, max_bytes=10)
    scope = {"type": "http", "headers": [(b"content-length", b"not-a-number")]}

    with pytest.raises(HTTPException) as refused:
        await limited(scope, receive, send)

    assert refused.value.status_code == 413


async def test_events_that_are_not_http_requests_pass_through_untouched() -> None:
    seen: list[tuple[Any, Any, Any]] = []

    async def record(scope: Any, receive: Any, send: Any) -> None:
        seen.append((scope, receive, send))

    async def receive() -> dict[str, Any]:
        return {"type": "lifespan.startup"}

    async def send(message: dict[str, Any]) -> None:
        return None

    scope = {"type": "lifespan"}

    await BodySizeLimitMiddleware(record, max_bytes=10)(scope, receive, send)

    assert seen == [(scope, receive, send)]


async def test_request_body_within_the_limit_is_accepted(client: AsyncClient) -> None:
    response = await client.post("/probe/echo", json={"name": "x" * 10_000})

    assert response.status_code == 200
    assert response.json() == {"keys": 1}


async def test_metrics_endpoint_exposes_prometheus_format(client: AsyncClient) -> None:
    await client.get("/api/v1/system/info")

    response = await client.get("/metrics")

    assert response.status_code == 200
    assert "smc_http_requests_total" in response.text


async def test_requests_over_the_rate_limit_get_429_but_liveness_is_exempt() -> None:
    limited = Settings(
        _env_file=None,  # type: ignore[call-arg]
        postgres_password=SecretStr("pw"),
        rate_limit_per_minute=2,
    )
    app = create_app(limited)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        statuses = [(await http.get("/api/v1/system/info")).status_code for _ in range(3)]
        blocked = await http.get("/api/v1/system/info")
        liveness = await http.get("/health")

    assert statuses == [200, 200, 429]
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert liveness.status_code == 200
