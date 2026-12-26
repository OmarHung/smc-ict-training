"""Paper Trading API：開始、停止模擬交易，查詢帳戶、部位、交易、訊號與績效。

模擬交易只讀取公開的市場資料，成交全部是模擬的——**這個系統沒有任何實盤下單的程式碼**。
帳戶的處理（更新行情 → 規則引擎 → 模型 → 決策與風險 → 模擬撮合）在 worker 內進行，
由排程每隔一段時間觸發；撮合方式與交易成本和回測完全相同。

查詢帳本的端點可以用 `session_id` 指定帳戶；省略時是最近建立的那一個。
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, status

from app.api.v1.params import AppSettings, Db
from app.core.security import require_admin
from app.modules.decision.engine import Action
from app.schemas.backtest import EquityPointOut
from app.schemas.common import ApiResponse, ok
from app.schemas.paper_trading import (
    PaperOptionsOut,
    PaperOrderOut,
    PaperPerformanceOut,
    PaperPositionOut,
    PaperSessionDetailOut,
    PaperSessionOut,
    PaperSignalDetailOut,
    PaperSignalOut,
    PaperStartRequest,
    PaperStopRequest,
    PaperTradeDetailOut,
    PaperTradeOut,
    PaperTransactionOut,
)
from app.services import paper_api
from app.services.job_dispatch import JobDispatcher, get_job_dispatcher
from app.services.paper_sessions import PaperStatus

router = APIRouter(prefix="/paper-trading", tags=["paper-trading"])

DEFAULT_SESSION_LIMIT = 50
MAX_SESSION_LIMIT = 200
DEFAULT_ROW_LIMIT = 100
MAX_ROW_LIMIT = 500
MAX_OFFSET = 1_000_000
MAX_SEQUENCE = 10_000_000

SessionId = Annotated[
    uuid.UUID | None, Query(description="哪一個模擬交易；省略時是最近建立的那一個")
]
Limit = Annotated[int, Query(ge=1, le=MAX_ROW_LIMIT)]
Offset = Annotated[int, Query(ge=0, le=MAX_OFFSET)]
Admin = Annotated[str, Depends(require_admin)]
Dispatch = Annotated[JobDispatcher, Depends(get_job_dispatcher)]


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _page(total: int, limit: int, offset: int) -> dict[str, int]:
    return {"total": total, "limit": limit, "offset": offset}


@router.get(
    "/options",
    response_model=ApiResponse[PaperOptionsOut],
    summary="開始模擬交易時可以選的內容、預設值與上限",
)
async def get_options(settings: AppSettings) -> ApiResponse[PaperOptionsOut]:
    return ok(paper_api.paper_options(settings))


@router.post(
    "/start",
    response_model=ApiResponse[PaperSessionOut],
    status_code=status.HTTP_201_CREATED,
    summary="開始一個模擬交易（背景持續執行）",
)
async def start_paper_trading(
    payload: PaperStartRequest,
    request: Request,
    db: Db,
    settings: AppSettings,
    actor: Admin,
    dispatch: Dispatch,
) -> ApiResponse[PaperSessionOut]:
    """立即回傳已建立的帳戶；之後由排程持續處理，進度請查詢 `/paper-trading/sessions/{id}`。

    從啟動之後的第一根撮合 K 線開始交易：啟動之前已經發生的行情不會被交易。
    進行中的模擬交易達到上限時回 429；市場資料還沒準備好（沒有合約規格、某個時間框架沒有
    K 線）時回 409。`meta.dispatched` 是 false 代表沒能馬上通知 worker，會等到下一輪排程才開始。
    """
    session, dispatched = await paper_api.start_session(
        db,
        payload,
        actor=actor,
        request_ip=_client_ip(request),
        dispatch=dispatch,
        settings=settings,
    )
    return ok(session, meta={"dispatched": dispatched})


@router.post(
    "/stop",
    response_model=ApiResponse[PaperSessionOut],
    status_code=status.HTTP_202_ACCEPTED,
    summary="停止模擬交易",
)
async def stop_paper_trading(
    payload: PaperStopRequest,
    request: Request,
    db: Db,
    actor: Admin,
    dispatch: Dispatch,
) -> ApiResponse[PaperSessionOut]:
    """帳戶先變成 `stopping`；worker 下一次處理時把部位以最後一根的收盤價平倉、取消進場單，
    然後變成 `stopped`。省略 `session_id` 時停止唯一進行中的那一個（不只一個時回 409）。
    """
    session, dispatched = await paper_api.stop_session(
        db,
        payload.session_id,
        actor=actor,
        request_ip=_client_ip(request),
        dispatch=dispatch,
    )
    return ok(session, meta={"dispatched": dispatched})


@router.get("/sessions", response_model=ApiResponse[list[PaperSessionOut]], summary="模擬交易清單")
async def list_sessions(
    db: Db,
    session_status: Annotated[PaperStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_SESSION_LIMIT)] = DEFAULT_SESSION_LIMIT,
) -> ApiResponse[list[PaperSessionOut]]:
    return ok(await paper_api.list_sessions(db, session_status=session_status, limit=limit))


@router.get(
    "/sessions/{session_id}",
    response_model=ApiResponse[PaperSessionDetailOut],
    summary="單一模擬交易：狀態、完整的策略設定、使用的模型、帳戶快照與績效",
)
async def get_session(session_id: uuid.UUID, db: Db) -> ApiResponse[PaperSessionDetailOut]:
    return ok(await paper_api.get_session(db, session_id))


@router.get(
    "/positions",
    response_model=ApiResponse[list[PaperPositionOut]],
    summary="還持有的部位（依進場的先後）",
)
async def list_positions(
    db: Db, session_id: SessionId = None
) -> ApiResponse[list[PaperPositionOut]]:
    return ok(await paper_api.list_positions(db, session_id))


@router.get(
    "/trades",
    response_model=ApiResponse[list[PaperTradeOut]],
    summary="已經出場的交易（最後出場的在前）",
)
async def list_trades(
    db: Db,
    session_id: SessionId = None,
    limit: Limit = DEFAULT_ROW_LIMIT,
    offset: Offset = 0,
) -> ApiResponse[list[PaperTradeOut]]:
    trades, total = await paper_api.list_trades(db, session_id, limit=limit, offset=offset)
    return ok(trades, meta=_page(total, limit, offset))


@router.get(
    "/trades/{sequence}",
    response_model=ApiResponse[PaperTradeDetailOut],
    summary="單一筆交易：每一次成交，以及進場當下的 Setup 與決策（為什麼進場）",
)
async def get_trade(
    sequence: Annotated[int, Path(ge=1, le=MAX_SEQUENCE)],
    db: Db,
    session_id: SessionId = None,
) -> ApiResponse[PaperTradeDetailOut]:
    return ok(await paper_api.get_trade(db, session_id, sequence))


@router.get(
    "/performance",
    response_model=ApiResponse[PaperPerformanceOut],
    summary="帳戶快照（餘額、權益、損益、曝險、風險狀態）與績效報告",
)
async def get_performance(db: Db, session_id: SessionId = None) -> ApiResponse[PaperPerformanceOut]:
    """績效已扣除手續費、滑價與資金費率。交易筆數少時（`is_small_sample`）統計量只能當作參考。"""
    return ok(await paper_api.get_performance(db, session_id))


@router.get(
    "/signals",
    response_model=ApiResponse[list[PaperSignalOut]],
    summary="每一個偵測到的 Setup 與當時的決策（最新的在前；沒有進場的也都留著）",
)
async def list_signals(
    db: Db,
    session_id: SessionId = None,
    action: Annotated[Action | None, Query(description="只看這一種決策")] = None,
    limit: Limit = DEFAULT_ROW_LIMIT,
    offset: Offset = 0,
) -> ApiResponse[list[PaperSignalOut]]:
    signals, total = await paper_api.list_signals(
        db, session_id, action=action.value if action else None, limit=limit, offset=offset
    )
    return ok(signals, meta=_page(total, limit, offset))


@router.get(
    "/signals/{setup_id}",
    response_model=ApiResponse[PaperSignalDetailOut],
    summary="單一訊號：每一項檢查的結果、Setup 的條件與當時的特徵",
)
async def get_signal(
    setup_id: Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")],
    db: Db,
    session_id: SessionId = None,
) -> ApiResponse[PaperSignalDetailOut]:
    return ok(await paper_api.get_signal(db, session_id, setup_id))


@router.get(
    "/orders",
    response_model=ApiResponse[list[PaperOrderOut]],
    summary="模擬的進場單（最新的在前）",
)
async def list_orders(
    db: Db,
    session_id: SessionId = None,
    order_status: Annotated[
        str | None,
        Query(alias="status", min_length=1, max_length=24, pattern=r"^[a-z_]+$"),
    ] = None,
    limit: Limit = DEFAULT_ROW_LIMIT,
    offset: Offset = 0,
) -> ApiResponse[list[PaperOrderOut]]:
    orders, total = await paper_api.list_orders(
        db, session_id, order_status=order_status, limit=limit, offset=offset
    )
    return ok(orders, meta=_page(total, limit, offset))


@router.get(
    "/transactions",
    response_model=ApiResponse[list[PaperTransactionOut]],
    summary="帳戶餘額的每一筆變動：模擬成交與資金費率（最新的在前）",
)
async def list_transactions(
    db: Db,
    session_id: SessionId = None,
    limit: Limit = DEFAULT_ROW_LIMIT,
    offset: Offset = 0,
) -> ApiResponse[list[PaperTransactionOut]]:
    rows, total = await paper_api.list_transactions(db, session_id, limit=limit, offset=offset)
    return ok(rows, meta=_page(total, limit, offset))


@router.get(
    "/equity",
    response_model=ApiResponse[list[EquityPointOut]],
    summary="權益曲線與回撤",
)
async def get_equity(db: Db, session_id: SessionId = None) -> ApiResponse[list[EquityPointOut]]:
    """最多約 2,000 個點；每個點是一段時間，保留那一段最低的權益與最深的回撤。"""
    return ok(await paper_api.get_equity(db, session_id))
