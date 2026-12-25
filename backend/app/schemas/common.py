"""統一的 API 回應格式（envelope）。"""

from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")

# 標的與交易所代碼只接受一般的識別字元。這些字串會進入資料庫查詢與日誌，
# 控制字元（例如 NUL）在這裡就要擋下，不可以一路傳到資料庫才出錯。
MAX_SYMBOL_LENGTH = 64
MAX_EXCHANGE_LENGTH = 32
SYMBOL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"
EXCHANGE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]*$"


class ErrorInfo(BaseModel):
    code: str
    message: str
    details: Any | None = None


class ApiResponse(BaseModel, Generic[T]):
    """所有 endpoint 都回傳這個結構，前端只需要一種解析方式。"""

    success: bool = True
    data: T | None = None
    error: ErrorInfo | None = None
    meta: dict[str, Any] | None = None


def ok(data: T, meta: dict[str, Any] | None = None) -> ApiResponse[T]:
    return ApiResponse[T](success=True, data=data, meta=meta)


def fail(code: str, message: str, details: Any | None = None) -> ApiResponse[None]:
    return ApiResponse[None](
        success=False, error=ErrorInfo(code=code, message=message, details=details)
    )
