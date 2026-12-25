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


def _envelope(
    status_code: int, code: str, message: str, details: Any | None = None
) -> JSONResponse:
    body = fail(code, message, details).model_dump(mode="json")
    return JSONResponse(status_code=status_code, content=body)


async def _handle_app_error(_: Request, exc: AppError) -> JSONResponse:
    return _envelope(exc.status_code, exc.code, exc.message, exc.details)


async def _handle_http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    return _envelope(exc.status_code, f"HTTP_{exc.status_code}", str(exc.detail))


async def _handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    details = [
        {"loc": list(err.get("loc", ())), "msg": err.get("msg"), "type": err.get("type")}
        for err in exc.errors()
    ]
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
