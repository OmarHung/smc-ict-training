"""請求內容的大小上限。

所有請求的內容都是 JSON 設定（最大的是資料集配方，約數十 KB）。FastAPI 在驗證管理金鑰之前
就會把內容整份讀進記憶體並解析，所以沒有上限的話，任何人都可以用很大的請求佔用記憶體與 CPU。

- 有宣告長度（`Content-Length`）而且超過上限：完全不讀內容，直接回 413。
- 沒有宣告長度（分塊傳送）：邊讀邊計算，超過上限時中止讀取並回 413。

回應使用統一的 envelope。FastAPI 內建的 `max_body_size` 也能限制大小，但它的 413 是純文字，
與本專案「所有錯誤都是 envelope」的約定不一致，所以用這個中介層。
"""

from fastapi import HTTPException, status
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.schemas.common import fail

MAX_REQUEST_BODY_BYTES = 1_000_000
TOO_LARGE = status.HTTP_413_CONTENT_TOO_LARGE


def _too_large_message(max_bytes: int) -> str:
    return f"請求內容超過上限 {max_bytes} bytes"


def _declared_length(scope: Scope) -> int | None:
    value = Headers(scope=scope).get("content-length")
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int = MAX_REQUEST_BODY_BYTES) -> None:
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        message = _too_large_message(self._max_bytes)
        declared = _declared_length(scope)
        if declared is not None and declared > self._max_bytes:
            body = fail(f"HTTP_{TOO_LARGE}", message).model_dump(mode="json")
            await JSONResponse(status_code=TOO_LARGE, content=body)(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            incoming = await receive()
            if incoming["type"] == "http.request":
                received += len(incoming.get("body", b""))
                if received > self._max_bytes:
                    # 在路由讀取內容時丟出，由全域的例外處理轉成 envelope。必須是 FastAPI 的
                    # HTTPException：它讀取內容時只放行這個類別，其餘例外一律變成 400
                    raise HTTPException(status_code=TOO_LARGE, detail=message)
            return incoming

        await self._app(scope, limited_receive, send)
