"""Analysis API：建立 SMC / ICT 分析、查詢分析紀錄與結果。

查詢結果時，預設讀取該標的 × 時間框架「最新完成」的一次分析；也可以用 `run_id` 指定。
所有結果查詢都支援 `as_of`：只回傳那個時刻已經確認的內容，狀態也是那個時刻的狀態。
"""

import uuid
from dataclasses import dataclass, replace
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.v1.params import (
    TIMEFRAME_DESCRIPTION,
    AppSettings,
    Db,
    ExchangeQuery,
    OptionalSymbolQuery,
    SymbolQuery,
    timeframe_param,
)
from app.core.errors import AppError
from app.core.jobs import JobStatus
from app.core.security import require_admin
from app.core.trading import TradeDirection
from app.modules.setups.types import SetupStatus
from app.repositories.analysis import ResultWindow
from app.repositories.datasets import SetupFilter
from app.schemas.analysis import (
    AnalysisRequest,
    AnalysisRunDetailOut,
    AnalysisRunOut,
    DealingRangeOut,
    LiquidityOut,
    SessionsOut,
    SnapshotOut,
    StructureOut,
    ZoneOut,
)
from app.schemas.common import ApiResponse, SupportedTime, ok
from app.schemas.dataset import SetupDefinitionOut, SetupOut
from app.services import analysis_api, dataset_api
from app.services.analysis_api import RunContext
from app.services.job_dispatch import JobDispatcher, get_job_dispatcher

router = APIRouter(prefix="/analysis", tags=["analysis"])

DEFAULT_RESULT_LIMIT = 500
MAX_RESULT_LIMIT = 5000
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200
DEFINITION_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"

TimeframeQuery = Annotated[str, Query(description=TIMEFRAME_DESCRIPTION)]
OpenOnly = Annotated[
    bool, Query(description="只回傳在 as_of（省略時為分析結束時）仍然有效 / 尚未被取走的項目")
]


@dataclass(frozen=True, slots=True)
class ResultQuery:
    context: RunContext
    window: ResultWindow


async def result_query(
    db: Db,
    settings: AppSettings,
    symbol: SymbolQuery,
    timeframe: TimeframeQuery,
    exchange: ExchangeQuery = None,
    run_id: Annotated[
        uuid.UUID | None, Query(description="指定某一次分析；省略時使用最新完成的一次")
    ] = None,
    start: Annotated[SupportedTime | None, Query(description="視窗起點（含，需含時區）")] = None,
    end: Annotated[SupportedTime | None, Query(description="視窗終點（不含，需含時區）")] = None,
    as_of: Annotated[
        SupportedTime | None, Query(description="只看這個時刻已經確認的結果（需含時區）")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_RESULT_LIMIT)] = DEFAULT_RESULT_LIMIT,
) -> ResultQuery:
    """所有結果查詢共用：決定讀哪一次分析，以及查詢的時間條件。"""
    context = await analysis_api.resolve_run(
        db,
        exchange_code=exchange or settings.default_exchange,
        symbol=symbol,
        timeframe=timeframe_param(timeframe),
        run_id=run_id,
    )
    try:
        window = ResultWindow(start=start, end=end, as_of=as_of, limit=limit)
    except ValueError as exc:
        raise AppError(
            "VALIDATION_ERROR", str(exc), status_code=status.HTTP_422_UNPROCESSABLE_CONTENT
        ) from exc
    return ResultQuery(context, window)


Results = Annotated[ResultQuery, Depends(result_query)]


@router.post(
    "/run",
    response_model=ApiResponse[list[AnalysisRunOut]],
    status_code=status.HTTP_202_ACCEPTED,
    summary="建立分析（背景執行）",
)
async def request_analysis(
    payload: AnalysisRequest,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Annotated[str, Depends(require_admin)],
    dispatch: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
) -> ApiResponse[list[AnalysisRunOut]]:
    """立即回傳已建立的分析；實際運算在 worker 內進行，進度請查詢 `/analysis/runs`。"""
    runs = await analysis_api.request_analysis(
        db,
        payload,
        exchange_code=payload.exchange or settings.default_exchange,
        actor=actor,
        request_ip=request.client.host if request.client else None,
        dispatch=dispatch,
        max_bars=settings.analysis_max_bars,
    )
    return ok(runs)


@router.post(
    "/runs/{run_id}/retry",
    response_model=ApiResponse[AnalysisRunOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="重新執行沒有完成的分析",
)
async def retry_analysis(
    run_id: uuid.UUID,
    request: Request,
    db: Db,
    actor: Annotated[str, Depends(require_admin)],
    dispatch: Annotated[JobDispatcher, Depends(get_job_dispatcher)],
) -> ApiResponse[AnalysisRunOut]:
    """失敗、卡在等待或執行中的分析可以再交給 worker 一次；已完成的分析不行（409）。"""
    run = await analysis_api.retry_analysis(
        db,
        run_id,
        actor=actor,
        request_ip=request.client.host if request.client else None,
        dispatch=dispatch,
    )
    return ok(run)


@router.get("/runs", response_model=ApiResponse[list[AnalysisRunOut]], summary="分析紀錄清單")
async def list_runs(
    db: Db,
    symbol: OptionalSymbolQuery = None,
    timeframe: Annotated[str | None, Query(description=TIMEFRAME_DESCRIPTION)] = None,
    run_status: Annotated[JobStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> ApiResponse[list[AnalysisRunOut]]:
    runs = await analysis_api.list_runs(
        db,
        symbol=symbol,
        timeframe=timeframe_param(timeframe) if timeframe else None,
        run_status=run_status,
        limit=limit,
    )
    return ok(runs)


@router.get(
    "/runs/{run_id}",
    response_model=ApiResponse[AnalysisRunDetailOut],
    summary="單一分析的狀態、資料範圍與完整設定",
)
async def get_run(run_id: uuid.UUID, db: Db) -> ApiResponse[AnalysisRunDetailOut]:
    return ok(await analysis_api.get_run(db, run_id))


@router.get(
    "/structure",
    response_model=ApiResponse[StructureOut],
    summary="市場結構：Swing、BOS / CHoCH / MSS、Displacement",
)
async def get_structure(db: Db, query: Results) -> ApiResponse[StructureOut]:
    page = await analysis_api.get_structure(db, query.context.run, query.window)
    meta = analysis_api.result_meta(query.context, query.window, truncated=page.truncated)
    return ok(page.data, meta=meta)


@router.get(
    "/liquidity",
    response_model=ApiResponse[LiquidityOut],
    summary="流動性價位與 Raid / Sweep 事件",
)
async def get_liquidity(
    db: Db, query: Results, open_only: OpenOnly = False
) -> ApiResponse[LiquidityOut]:
    window = replace(query.window, open_only=open_only)
    page = await analysis_api.get_liquidity(db, query.context.run, window)
    meta = analysis_api.result_meta(query.context, window, truncated=page.truncated)
    return ok(page.data, meta=meta)


@router.get(
    "/order-blocks",
    response_model=ApiResponse[list[ZoneOut]],
    summary="Order Block 與 Breaker Block",
)
async def get_order_blocks(
    db: Db, query: Results, open_only: OpenOnly = False
) -> ApiResponse[list[ZoneOut]]:
    window = replace(query.window, open_only=open_only)
    page = await analysis_api.get_order_blocks(db, query.context.run, window)
    meta = analysis_api.result_meta(query.context, window, truncated=page.truncated)
    return ok(page.data, meta=meta)


@router.get(
    "/fvg", response_model=ApiResponse[list[ZoneOut]], summary="Fair Value Gap 與 Inverse FVG"
)
async def get_fair_value_gaps(
    db: Db, query: Results, open_only: OpenOnly = False
) -> ApiResponse[list[ZoneOut]]:
    window = replace(query.window, open_only=open_only)
    page = await analysis_api.get_fair_value_gaps(db, query.context.run, window)
    meta = analysis_api.result_meta(query.context, window, truncated=page.truncated)
    return ok(page.data, meta=meta)


@router.get(
    "/premium-discount",
    response_model=ApiResponse[list[DealingRangeOut]],
    summary="Dealing Range、Equilibrium 與 OTE",
)
async def get_dealing_ranges(db: Db, query: Results) -> ApiResponse[list[DealingRangeOut]]:
    page = await analysis_api.get_dealing_ranges(db, query.context.run, query.window)
    meta = analysis_api.result_meta(query.context, query.window, truncated=page.truncated)
    return ok(page.data, meta=meta)


@router.get(
    "/sessions",
    response_model=ApiResponse[SessionsOut],
    summary="已結束的交易時段（含高低點）與固定時刻的開盤價",
)
async def get_sessions(db: Db, query: Results) -> ApiResponse[SessionsOut]:
    page = await analysis_api.get_sessions(db, query.context.run, query.window)
    meta = analysis_api.result_meta(query.context, query.window, truncated=page.truncated)
    return ok(page.data, meta=meta)


@router.get(
    "/snapshot",
    response_model=ApiResponse[SnapshotOut],
    summary="多時間框架的標準化輸出（各時間框架最新一次完成的分析）",
)
async def get_snapshot(
    db: Db,
    settings: AppSettings,
    symbol: SymbolQuery,
    exchange: ExchangeQuery = None,
    bias_timeframes: Annotated[
        list[str] | None,
        Query(
            max_length=6,
            description="決定 market_bias 的時間框架；省略時使用有分析結果的最大時間框架",
        ),
    ] = None,
) -> ApiResponse[SnapshotOut]:
    chosen = [timeframe_param(value) for value in bias_timeframes] if bias_timeframes else None
    snapshot = await analysis_api.get_snapshot(
        db,
        exchange_code=exchange or settings.default_exchange,
        symbol=symbol,
        bias_timeframes=chosen,
    )
    return ok(snapshot)


@router.get(
    "/setups",
    response_model=ApiResponse[list[SetupOut]],
    summary="交易 Setup：進場區域、停損、停利、條件與事後的結果",
)
async def get_setups(
    db: Db,
    settings: AppSettings,
    symbol: SymbolQuery,
    exchange: ExchangeQuery = None,
    timeframe: Annotated[str | None, Query(description=TIMEFRAME_DESCRIPTION)] = None,
    dataset_version_id: Annotated[
        uuid.UUID | None,
        Query(description="指定資料集版本；省略時使用最新建好、而且包含這個標的的版本"),
    ] = None,
    definition: Annotated[
        str | None, Query(pattern=DEFINITION_PATTERN, description="Setup 定義的名稱")
    ] = None,
    direction: TradeDirection | None = None,
    setup_status: Annotated[
        SetupStatus | None,
        Query(alias="status", description="valid / rejected / excluded；省略時全部回傳"),
    ] = None,
    start: Annotated[
        SupportedTime | None, Query(description="成立時間不早於這個時刻（需含時區）")
    ] = None,
    end: Annotated[
        SupportedTime | None, Query(description="成立時間早於這個時刻（需含時區）")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_RESULT_LIMIT)] = DEFAULT_RESULT_LIMIT,
) -> ApiResponse[list[SetupOut]]:
    """Setup 來自資料集的建置（`POST /datasets/build`），不是即時偵測。

    每個 Setup 的內容是成立當下已經知道的事；`label` 與 `invalidated_at` 是之後才發生的。
    """
    context = await dataset_api.resolve_version(
        db,
        exchange_code=exchange or settings.default_exchange,
        symbol=symbol,
        version_id=dataset_version_id,
    )
    filters = SetupFilter(
        symbol=symbol,
        timeframe=timeframe_param(timeframe).value if timeframe else None,
        definition=definition,
        direction=direction.value if direction else None,
        status=setup_status.value if setup_status else None,
        start=start,
        end=end,
    )
    setups, truncated = await dataset_api.list_setups(db, context, filters, limit=limit)
    return ok(setups, meta=dataset_api.setups_meta(context, truncated=truncated))


@router.get(
    "/setup-definitions",
    response_model=ApiResponse[list[SetupDefinitionOut]],
    summary="隨程式提供的 Setup 定義（可以用名稱放進資料集配方）",
)
async def get_setup_definitions() -> ApiResponse[list[SetupDefinitionOut]]:
    return ok(dataset_api.list_setup_definitions())
