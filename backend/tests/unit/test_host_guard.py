"""Host 標頭的允許清單：只有用清單裡的主機名稱連進來的請求才會被處理（防 DNS rebinding）。"""

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.host_guard import HostAllowListMiddleware
from app.main import create_app

pytestmark = pytest.mark.unit

INFO = "/api/v1/system/info"


def app_allowing(*hosts: str) -> Any:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        postgres_password=SecretStr("pw"),
        allowed_hosts=list(hosts),
    )
    return create_app(settings)


async def get(app: Any, host: str | None, path: str = INFO) -> Any:
    headers = {} if host is None else {"Host": host}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as http:
        return await http.get(path, headers=headers)


async def test_request_for_a_host_on_the_list_is_served() -> None:
    response = await get(app_allowing("localhost"), "localhost")

    assert response.status_code == 200


async def test_request_for_an_unknown_host_is_refused_with_the_response_envelope() -> None:
    # 惡意網頁把自己的網域改解析到 127.0.0.1：瀏覽器送來的 Host 是它的網域
    response = await get(app_allowing("localhost", "127.0.0.1"), "rebind.example")

    assert response.status_code == 400
    body = response.json()
    assert body["success"] is False and body["data"] is None
    assert body["error"]["code"] == "INVALID_HOST"
    assert "rebind.example" not in response.text  # 不把送來的內容原樣放回回應


@pytest.mark.parametrize(
    "host",
    [
        "localhost:8000@evil.example",  # userinfo 的寫法：冒號後面不是連接埠
        "localhost:evil.example",
        "localhost:8000, evil.example",  # 兩個值被合併成一個
        "localhost:",
        "localhost:123456",
        "local host",
        "localhost/path",
        "[::1]x:8000",
        "[::1",
    ],
)
async def test_malformed_host_is_refused_even_when_it_starts_with_an_allowed_name(
    host: str,
) -> None:
    response = await get(app_allowing("localhost", "[::1]"), host)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_HOST"


@pytest.mark.parametrize("path", ["/health", "/metrics", "/docs", "/openapi.json"])
async def test_unknown_host_cannot_reach_any_path(path: str) -> None:
    response = await get(app_allowing("localhost"), "rebind.example", path)

    assert response.status_code == 400


@pytest.mark.parametrize(
    "host", ["localhost:8000", "LOCALHOST", "LocalHost:3000", " localhost ", "127.0.0.1:8000"]
)
async def test_port_and_letter_case_do_not_matter(host: str) -> None:
    response = await get(app_allowing("localhost", "127.0.0.1"), host)

    assert response.status_code == 200


@pytest.mark.parametrize("host", ["[::1]:8000", "[::1]"])
async def test_ipv6_literal_is_matched_without_its_port(host: str) -> None:
    assert (await get(app_allowing("[::1]"), host)).status_code == 200
    assert (await get(app_allowing("localhost"), host)).status_code == 400


@pytest.mark.parametrize(
    "host",
    ["localhost.rebind.example", "rebind.example:localhost", "xlocalhost", "localhost@evil", ""],
)
async def test_host_that_only_looks_like_an_allowed_one_is_refused(host: str) -> None:
    response = await get(app_allowing("localhost"), host)

    assert response.status_code == 400


async def test_request_without_a_host_header_is_refused() -> None:
    sent: list[dict[str, Any]] = []

    async def downstream(scope: Any, receive: Any, send: Any) -> None:
        raise AssertionError("沒有 Host 的請求不應該被處理")

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    guard = HostAllowListMiddleware(downstream, ["localhost"])
    await guard({"type": "http", "method": "GET", "path": "/", "headers": []}, receive, send)

    assert sent[0]["status"] == 400


async def test_wildcard_accepts_any_host() -> None:
    response = await get(app_allowing("*"), "anything.example")

    assert response.status_code == 200


async def test_events_that_are_not_http_requests_pass_through_untouched() -> None:
    seen: list[str] = []

    async def downstream(scope: Any, receive: Any, send: Any) -> None:
        seen.append(scope["type"])

    guard = HostAllowListMiddleware(downstream, ["localhost"])
    await guard({"type": "lifespan"}, None, None)  # type: ignore[arg-type]

    assert seen == ["lifespan"]


def test_default_list_covers_local_access_and_the_compose_service_name() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        postgres_password=SecretStr("pw"),
        allowed_hosts="localhost, 127.0.0.1 ,backend",  # type: ignore[arg-type]
    )

    assert settings.allowed_hosts == ["localhost", "127.0.0.1", "backend"]
    assert Settings.model_fields["allowed_hosts"].default == ["localhost", "127.0.0.1", "backend"]
