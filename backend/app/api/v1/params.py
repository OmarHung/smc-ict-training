"""各個 router 共用的 dependency 與查詢參數。"""

from typing import Annotated

from fastapi import Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.timeframes import Timeframe, parse_timeframe
from app.database.session import get_db

Db = Annotated[AsyncSession, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]
ExchangeQuery = Annotated[str | None, Query(description="交易所代碼；省略時使用預設交易所")]
TIMEFRAME_DESCRIPTION = "1m / 5m / 15m / 1H / 4H / 1D"


def timeframe_param(value: str) -> Timeframe:
    """把查詢參數轉成時間框架；不支援的值回報 422。"""
    try:
        return parse_timeframe(value)
    except ValueError as exc:
        raise AppError(
            "VALIDATION_ERROR", str(exc), status_code=status.HTTP_422_UNPROCESSABLE_CONTENT
        ) from exc
