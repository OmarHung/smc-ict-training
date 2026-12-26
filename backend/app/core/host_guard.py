"""Host 標頭的允許清單（防 DNS rebinding）。

這個服務只綁定在本機，而且讀取端點不需要登入。惡意網頁可以把自己的網域改解析到 127.0.0.1，
讓使用者的瀏覽器把它當成「同一個來源」去讀取本機的服務——這時請求的 `Host` 是攻擊者的網域，
不是 `localhost`。只處理 `Host` 在清單裡的請求，這種請求就進不來。

比對時不看連接埠與大小寫。`Host` 的格式不對（不是「主機名稱」或「主機名稱:連接埠」）一律不接受，
不會從裡面挑出看起來像主機名稱的部分。
清單裡有 `*` 代表不檢查（只應該用在前面另有反向代理把關的部署）。
"""

import re
from collections.abc import Sequence

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.schemas.common import fail

ANY_HOST = "*"
BAD_REQUEST = 400


_HOST_PATTERN = re.compile(r"([a-z0-9.-]+|\[[0-9a-f:.]+\])(?::\d{1,5})?")
"""主機名稱（或方括號裡的 IPv6 位址），後面可以有連接埠。"""


def hostname(value: str) -> str | None:
    """`Host` 標頭裡的主機名稱：去掉連接埠、轉成小寫，IPv6 位址保留方括號。格式不對時是 None。"""
    match = _HOST_PATTERN.fullmatch(value.strip().lower())
    return match.group(1) if match else None


class HostAllowListMiddleware:
    def __init__(self, app: ASGIApp, allowed_hosts: Sequence[str]) -> None:
        self._app = app
        self._allowed = frozenset(host.strip().lower() for host in allowed_hosts)
        self._allows_any = ANY_HOST in self._allowed

    def _is_allowed(self, scope: Scope) -> bool:
        for name, value in scope.get("headers", ()):
            if name == b"host":
                return hostname(value.decode("latin-1")) in self._allowed
        return False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self._allows_any or self._is_allowed(scope):
            await self._app(scope, receive, send)
            return
        body = fail("INVALID_HOST", "不接受這個 Host 的請求").model_dump(mode="json")
        await JSONResponse(status_code=BAD_REQUEST, content=body)(scope, receive, send)
