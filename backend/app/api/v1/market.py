"""Market Data API：標的、K 線、同步工作、資料涵蓋範圍與品質報告。"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import AwareDatetime
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import require_admin
from app.core.timeframes import Timeframe, parse_timeframe
from app.database.session import get_db
from app.schemas.common import ApiResponse, ok
from app.schemas.market import (
    CandleOut,
    CapabilityOut,
    CoverageOut,
    QualityReportOut,
    SymbolOut,
    SyncJobOut,
    SyncRequest,
)
from app.services import market_api
from app.services.job_dispatch import JobDispatcher, get_job_dispatcher

router = APIRouter(prefix="/market", tags=["market"])

DEFAULT_CANDLE_LIMIT = 500
MAX_CANDLE_LIMIT = 5000
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200

Db = Annotated[AsyncSession, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]
ExchangeQuery = Annotated[str | None, Query(description="交易所代碼；省略時使用預設交易所")]


def _timeframe(value: str) -> Timeframe:
    try:
        return parse_timeframe(value)
    except ValueError as exc:
        raise AppError(
            "VALIDATION_ERROR", str(exc), status_code=status.HTTP_422_UNPROCESSABLE_CONTENT
        ) from exc


@router.get("/symbols", response_model=ApiResponse[list[SymbolOut]], summary="交易標的與合約規格")
async def list_symbols(db: Db, exchange: ExchangeQuery = None) -> ApiResponse[list[SymbolOut]]:
    return ok(await market_api.list_symbols(db, exchange))


@router.get("/candles", response_model=ApiResponse[list[CandleOut]], summary="查詢 K 線")
async def get_candles(
    db: Db,
    settings: AppSettings,
    symbol: Annotated[str, Query(min_length=1, max_length=64)],
    timeframe: Annotated[str, Query(description="1m / 5m / 15m / 1H / 4H / 1D")],
    exchange: ExchangeQuery = None,
    start: Annotated[
        AwareDatetime | None, Query(description="開盤時間 >= start（需含時區）")
    ] = None,
    end: Annotated[AwareDatetime | None, Query(description="開盤時間 < end（需含時區）")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_CANDLE_LIMIT)] = DEFAULT_CANDLE_LIMIT,
    include_unclosed: Annotated[
        bool, Query(description="是否包含尚未收盤的 K 線（預設不包含）")
    ] = False,
) -> ApiResponse[list[CandleOut]]:
    """回傳區間內最新的 `limit` 根 K 線，由舊到新排序。預設只回傳已收盤的 K 線。"""
    exchange_code = exchange or settings.default_exchange
    parsed = _timeframe(timeframe)
    candles = await market_api.get_candles(
        db,
        exchange_code=exchange_code,
        symbol=symbol,
        timeframe=parsed,
        start=start,
        end=end,
        limit=limit,
        include_unclosed=include_unclosed,
    )
    meta = {
        "count": len(candles),
        "symbol": symbol,
        "timeframe": parsed.value,
        "exchange": exchange_code,
    }
    return ok(candles, meta=meta)


@router.post(
    "/sync",
    response_model=ApiResponse[list[SyncJobOut]],
    status_code=status.HTTP_202_ACCEPTED,
    summary="建立資料同步工作（背景執行）",
)
async def request_sync(
    payload: SyncRequest,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Annotated[str, Depends(require_admin)],
    dispatch: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
) -> ApiResponse[list[SyncJobOut]]:
    """立即回傳已建立的工作；實際下載在 worker 內進行，進度請查詢 `/market/sync-jobs`。"""
    jobs = await market_api.request_sync(
        db,
        payload,
        exchange_code=payload.exchange or settings.default_exchange,
        actor=actor,
        request_ip=request.client.host if request.client else None,
        dispatch=dispatch,
    )
    return ok(jobs)


@router.get("/sync-jobs", response_model=ApiResponse[list[SyncJobOut]], summary="同步工作清單")
async def list_sync_jobs(
    db: Db,
    job_status: Annotated[str | None, Query(alias="status")] = None,
    symbol: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> ApiResponse[list[SyncJobOut]]:
    return ok(await market_api.list_sync_jobs(db, status=job_status, symbol=symbol, limit=limit))


@router.get(
    "/sync-jobs/{job_id}", response_model=ApiResponse[SyncJobOut], summary="單一同步工作的進度"
)
async def get_sync_job(job_id: uuid.UUID, db: Db) -> ApiResponse[SyncJobOut]:
    return ok(await market_api.get_sync_job(db, job_id))


@router.get(
    "/coverage", response_model=ApiResponse[list[CoverageOut]], summary="已收集的 K 線範圍與數量"
)
async def get_coverage(db: Db) -> ApiResponse[list[CoverageOut]]:
    return ok(await market_api.get_coverage(db))


@router.get(
    "/quality-reports",
    response_model=ApiResponse[list[QualityReportOut]],
    summary="資料品質報告（缺漏、重複、不合理的 K 線）",
)
async def list_quality_reports(
    db: Db,
    symbol: str | None = None,
    timeframe: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> ApiResponse[list[QualityReportOut]]:
    parsed = _timeframe(timeframe) if timeframe else None
    reports = await market_api.list_quality_reports(
        db, symbol=symbol, timeframe=parsed, limit=limit
    )
    return ok(reports)


@router.get(
    "/capabilities",
    response_model=ApiResponse[list[CapabilityOut]],
    summary="交易所 adapter 實際支援的資料類型",
)
async def list_capabilities(
    settings: AppSettings, exchange: ExchangeQuery = None
) -> ApiResponse[list[CapabilityOut]]:
    return ok(market_api.list_capabilities(exchange or settings.default_exchange))
