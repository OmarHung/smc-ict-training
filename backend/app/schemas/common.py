"""統一的 API 回應格式（envelope）。"""

from datetime import datetime
from typing import Annotated, Any, Generic, TypeVar

from pydantic import AfterValidator, AwareDatetime, BaseModel

from app.core.timeframes import UNSUPPORTED_TIME_MESSAGE, is_supported_time

T = TypeVar("T")

# 標的與交易所代碼只接受一般的識別字元。這些字串會進入資料庫查詢與日誌，
# 控制字元（例如 NUL）在這裡就要擋下，不可以一路傳到資料庫才出錯。
MAX_SYMBOL_LENGTH = 64
MAX_EXCHANGE_LENGTH = 32
SYMBOL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"
EXCHANGE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]*$"


def _require_supported_time(value: datetime) -> datetime:
    if not is_supported_time(value):
        raise ValueError(UNSUPPORTED_TIME_MESSAGE)
    return value


# 所有時間參數共用：必須帶時區，而且落在系統接受的年份之內
SupportedTime = Annotated[AwareDatetime, AfterValidator(_require_supported_time)]


def _require_storable_text(value: str) -> str:
    if "\x00" in value:
        raise ValueError("不可包含 NUL 字元（\\u0000）")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("不可包含不成對的 Unicode 代理字元（例如 \\ud800）") from None
    return value


# 使用者輸入、會存進資料庫的自由文字：資料庫的文字欄位不接受 NUL 與不成對的代理字元，
# 在驗證階段就拒絕
StorableText = Annotated[str, AfterValidator(_require_storable_text)]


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
