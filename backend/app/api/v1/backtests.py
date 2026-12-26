"""Backtest API：建立回測、查詢進度與結果（績效報告、逐筆交易、權益曲線、分組績效）。

回測在 worker 內進行。每個回測一定有純規則的基準策略（`variant=rule`）；設定裡每多一個模型，
就多一個加上那個模型門檻的策略（`variant=ai:<model_id>`）；每引用一份 LLM 審查，就多一個
重播那份審查的策略（`variant=llm:<review_set_id>`，不會呼叫 LLM）。都附上與基準的比較。
所有績效都已扣除交易成本。
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, status

from app.api.v1.params import AppSettings, Db, OptionalSymbolQuery
from app.core.jobs import JobStatus
from app.core.security import require_admin
from app.core.trading import TradeDirection
from app.repositories.backtests import TradeFilter
from app.schemas.backtest import (
    BacktestDetailOut,
    BacktestJobOut,
    BacktestOptionsOut,
    BacktestRequest,
    BacktestTradeDetailOut,
    BacktestTradeOut,
    EquityPointOut,
    GroupMetricOut,
    TradeOutcome,
)
from app.schemas.common import ApiResponse, ok
from app.services import backtest_api
from app.services.backtest_jobs import BASELINE_VARIANT
from app.services.job_dispatch import JobDispatcher, get_job_dispatcher

router = APIRouter(prefix="/backtests", tags=["backtests"])

DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200
DEFAULT_TRADE_LIMIT = 100
MAX_TRADE_LIMIT = 500
MAX_TRADE_OFFSET = 1_000_000
MAX_SEQUENCE = 10_000_000
NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$"

VariantQuery = Annotated[
    str,
    Query(
        min_length=1,
        max_length=64,
        pattern=NAME_PATTERN,
        description="哪一個策略：`rule`（純規則的基準）、`ai:<model_id>` 或 `llm:<review_set_id>`",
    ),
]
OptionalName = Annotated[str | None, Query(min_length=1, max_length=64, pattern=NAME_PATTERN)]


@router.get(
    "/options",
    response_model=ApiResponse[BacktestOptionsOut],
    summary="可以選的 Setup 定義、撮合方式，以及各段設定的預設值",
)
async def get_options() -> ApiResponse[BacktestOptionsOut]:
    return ok(backtest_api.backtest_options())


@router.post(
    "",
    response_model=ApiResponse[BacktestJobOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="建立回測（背景執行）",
)
async def create_backtest(
    payload: BacktestRequest,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Annotated[str, Depends(require_admin)],
    dispatch: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
) -> ApiResponse[BacktestJobOut]:
    """立即回傳已建立的工作；實際回測在 worker 內進行，進度請查詢 `/backtests/{job_id}`。

    等待中與執行中的回測達到上限時回 429。
    """
    job = await backtest_api.request_backtest(
        db,
        payload,
        actor=actor,
        request_ip=request.client.host if request.client else None,
        dispatch=dispatch,
        max_active_jobs=settings.backtest_max_active_jobs,
    )
    return ok(job)


@router.post(
    "/{job_id}/retry",
    response_model=ApiResponse[BacktestJobOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="重新執行沒有完成的回測",
)
async def retry_backtest(
    job_id: uuid.UUID,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Annotated[str, Depends(require_admin)],
    dispatch: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
) -> ApiResponse[BacktestJobOut]:
    """失敗、卡在等待或執行中的回測可以再交給 worker 一次；已完成的不行（409）。"""
    job = await backtest_api.retry_backtest(
        db,
        job_id,
        actor=actor,
        request_ip=request.client.host if request.client else None,
        dispatch=dispatch,
        max_active_jobs=settings.backtest_max_active_jobs,
    )
    return ok(job)


@router.get("", response_model=ApiResponse[list[BacktestJobOut]], summary="回測清單")
async def list_backtests(
    db: Db,
    job_status: Annotated[JobStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> ApiResponse[list[BacktestJobOut]]:
    """每個回測附上各策略的摘要，可以直接比較策略的表現。"""
    return ok(await backtest_api.list_jobs(db, job_status=job_status, limit=limit))


@router.get(
    "/{job_id}",
    response_model=ApiResponse[BacktestDetailOut],
    summary="單一回測：狀態、完整設定、使用的資料，以及每個策略的績效報告與基準比較",
)
async def get_backtest(job_id: uuid.UUID, db: Db) -> ApiResponse[BacktestDetailOut]:
    return ok(await backtest_api.get_job(db, job_id))


@router.get(
    "/{job_id}/trades",
    response_model=ApiResponse[list[BacktestTradeOut]],
    summary="逐筆交易（依出場的先後）",
)
async def list_trades(
    job_id: uuid.UUID,
    db: Db,
    variant: VariantQuery = BASELINE_VARIANT,
    symbol: OptionalSymbolQuery = None,
    direction: TradeDirection | None = None,
    definition: OptionalName = None,
    exit_reason: OptionalName = None,
    outcome: TradeOutcome | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_TRADE_LIMIT)] = DEFAULT_TRADE_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_TRADE_OFFSET)] = 0,
) -> ApiResponse[list[BacktestTradeOut]]:
    filters = TradeFilter(
        symbol=symbol,
        direction=direction.value if direction else None,
        definition=definition,
        exit_reason=exit_reason,
        is_win=None if outcome is None else outcome is TradeOutcome.WIN,
    )
    trades, total = await backtest_api.list_trades(
        db, job_id, variant, filters, limit=limit, offset=offset
    )
    return ok(trades, meta={"total": total, "limit": limit, "offset": offset})


@router.get(
    "/{job_id}/trades/{sequence}",
    response_model=ApiResponse[BacktestTradeDetailOut],
    summary="單一筆交易：每一次成交，以及進場當下的 Setup（為什麼進場）",
)
async def get_trade(
    job_id: uuid.UUID,
    sequence: Annotated[int, Path(ge=1, le=MAX_SEQUENCE)],
    db: Db,
    variant: VariantQuery = BASELINE_VARIANT,
) -> ApiResponse[BacktestTradeDetailOut]:
    return ok(await backtest_api.get_trade(db, job_id, variant, sequence))


@router.get(
    "/{job_id}/equity",
    response_model=ApiResponse[list[EquityPointOut]],
    summary="權益曲線與回撤",
)
async def get_equity(
    job_id: uuid.UUID,
    db: Db,
    variant: VariantQuery = BASELINE_VARIANT,
) -> ApiResponse[list[EquityPointOut]]:
    """最多約 2,000 個點；每個點是一段時間，保留那一段最低的權益與最深的回撤。"""
    return ok(await backtest_api.get_equity(db, job_id, variant))


@router.get(
    "/{job_id}/metrics",
    response_model=ApiResponse[list[GroupMetricOut]],
    summary="分組績效：依方向、商品、定義、時段、市場狀態、月份、出場原因",
)
async def get_metrics(
    job_id: uuid.UUID,
    db: Db,
    variant: VariantQuery = BASELINE_VARIANT,
    dimension: Annotated[
        str | None, Query(min_length=1, max_length=24, pattern=r"^[a-z_]+$")
    ] = None,
) -> ApiResponse[list[GroupMetricOut]]:
    return ok(await backtest_api.get_metrics(db, job_id, variant, dimension))
