"""應用程式例外與全域例外處理：所有錯誤都以統一 envelope 回應。"""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas.common import fail

logger = logging.getLogger(__name__)


class AppError(Exception):
    """可預期的業務錯誤，會轉成對應的 HTTP 狀態碼與錯誤代碼。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


class NotFoundError(AppError):
    def __init__(self, message: str, *, details: Any | None = None) -> None:
        super().__init__(
            "NOT_FOUND", message, status_code=status.HTTP_404_NOT_FOUND, details=details
        )


MAX_MESSAGE_LENGTH = 2000
MAX_DETAIL_TEXT_LENGTH = 200
MAX_VALIDATION_DETAILS = 50
"""驗證錯誤最多列出這麼多個；輸入的每個欄位都可能各產生一個，不設上限的話回應會和請求一樣大。"""


def safe_text(value: str, limit: int) -> str:
    """要放進錯誤回應的文字：過長的只留開頭，無法編碼的字元（不成對的代理字元）換成 `?`。

    錯誤訊息常常引用呼叫端送來的內容。原樣放回去的話，很長的輸入會換來一樣長的回應，
    不合法的文字則會讓回應送不出去（變成 500）。
    """
    shown = value if len(value) <= limit else f"{value[:limit]}…（共 {len(value)} 個字元）"
    return shown.encode("utf-8", "replace").decode("utf-8")


def _safe_part(value: Any) -> Any:
    return safe_text(value, MAX_DETAIL_TEXT_LENGTH) if isinstance(value, str) else value


def _envelope(
    status_code: int, code: str, message: str, details: Any | None = None
) -> JSONResponse:
    body = fail(code, safe_text(message, MAX_MESSAGE_LENGTH), details).model_dump(mode="json")
    return JSONResponse(status_code=status_code, content=body)


async def _handle_app_error(_: Request, exc: AppError) -> JSONResponse:
    return _envelope(exc.status_code, exc.code, exc.message, exc.details)


async def _handle_http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    return _envelope(exc.status_code, f"HTTP_{exc.status_code}", str(exc.detail))


async def _handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    details: list[dict[str, Any]] = [
        {
            "loc": [_safe_part(part) for part in err.get("loc", ())],
            "msg": _safe_part(err.get("msg")),
            "type": err.get("type"),
        }
        for err in errors[:MAX_VALIDATION_DETAILS]
    ]
    if len(errors) > MAX_VALIDATION_DETAILS:
        hidden = len(errors) - MAX_VALIDATION_DETAILS
        details.append({"loc": [], "msg": f"另有 {hidden} 個問題沒有列出", "type": "truncated"})
    return _envelope(
        status.HTTP_422_UNPROCESSABLE_CONTENT, "VALIDATION_ERROR", "請求參數驗證失敗", details
    )


async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    # 詳細內容只寫進伺服器日誌，不回傳給呼叫端，避免洩漏內部資訊。
    logger.exception("未預期的錯誤：%s %s", request.method, request.url.path, exc_info=exc)
    return _envelope(
        status.HTTP_500_INTERNAL_SERVER_ERROR, "INTERNAL_ERROR", "伺服器發生未預期的錯誤"
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, _handle_http_error)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _handle_validation_error)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _handle_unexpected_error)
