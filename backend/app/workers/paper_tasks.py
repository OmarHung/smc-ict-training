"""模擬交易的 Celery 工作。

- `paper_trading.tick_all`：排程（Celery beat）每隔一段時間觸發，依序處理每一個進行中的帳戶。
- `paper_trading.tick`：處理一個帳戶；開始與要求停止之後由 API 派送，讓使用者不必等到下一輪。

兩者做的事相同（`services/paper_tick.py`）：只讀取公開的市場資料、在資料庫裡模擬成交。
同一個帳戶同時只有一個執行者：正被處理的帳戶會被略過，留給正在處理它的那一個。
處理到一半被強制結束也沒有關係——每次都是從頭重算，下一輪會算到同樣的狀態。
"""

import logging
import time
import uuid
from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.exchanges.registry import get_provider
from app.core.config import Settings, get_settings
from app.database.session import get_session_factory
from app.repositories.trading import active_account_ids_stmt
from app.services.memory import record_paper_episodes
from app.services.paper_sessions import (
    TICK_ALL_TASK,
    TICK_TASK,
    PaperAlreadyTickingError,
    PaperSessionNotFoundError,
)
from app.services.paper_tick import TickSettings, summarize, tick_account
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# 一輪處理在開始每個帳戶之前檢查時間；卡在其他地方（例如等資料來源回應）時由這兩個上限接手
SOFT_LIMIT_GRACE_SECONDS = 60
HARD_LIMIT_GRACE_SECONDS = 120
BUSY = "busy"
NOT_FOUND = "not_found"
CRASHED = "crashed"
_LIMITS = {
    "soft_time_limit": get_settings().paper_tick_time_limit_seconds + SOFT_LIMIT_GRACE_SECONDS,
    "time_limit": get_settings().paper_tick_time_limit_seconds + HARD_LIMIT_GRACE_SECONDS,
}


def _clock() -> float:
    """量這一輪用了多久的時鐘（測試可以替換）。"""
    return time.monotonic()


def _tick_settings(settings: Settings) -> TickSettings:
    return TickSettings(
        max_bars=settings.backtest_max_bars,
        feed_max_pages=settings.paper_feed_max_pages,
        max_consecutive_failures=settings.paper_max_consecutive_failures,
    )


def _tick(session: Session, account_id: uuid.UUID, settings: Settings) -> dict[str, Any]:
    """處理一個帳戶，回傳結果摘要。帳戶正被處理或不存在時不算錯誤。"""
    try:
        result = tick_account(
            session, account_id, provider_for=get_provider, settings=_tick_settings(settings)
        )
    except PaperAlreadyTickingError:
        return {"account_id": str(account_id), "outcome": BUSY}
    except PaperSessionNotFoundError:
        return {"account_id": str(account_id), "outcome": NOT_FOUND}
    return summarize(result)


@celery_app.task(name=TICK_TASK, **_LIMITS)
def tick_task(account_id: str) -> dict[str, Any]:
    """處理一個模擬帳戶一次。暫時的問題記在帳戶上，不會讓這個工作失敗。"""
    session = get_session_factory()()
    try:
        return _tick(session, uuid.UUID(account_id), get_settings())
    finally:
        session.close()


def _remember(session: Session) -> None:
    """把新出場的部位記進交易記憶。失敗不影響模擬交易：下一輪會再補上。"""
    try:
        added = record_paper_episodes(session)
        session.commit()
    except Exception:
        logger.exception("寫入交易記憶失敗")
        session.rollback()
        return
    if added:
        logger.info("交易記憶新增 %d 個模擬交易的案例", added)


@celery_app.task(name=TICK_ALL_TASK, **_LIMITS)
def tick_all_task() -> dict[str, Any]:
    """依序處理每一個進行中的模擬帳戶。

    一個帳戶出問題不會擋住其他帳戶；這一輪的時間用完時，剩下的帳戶留給下一輪。
    """
    settings = get_settings()
    session = get_session_factory()()
    started = _clock()
    outcomes: Counter[str] = Counter()
    try:
        account_ids = list(session.scalars(active_account_ids_stmt()))
        session.commit()  # 結束讀取用的交易；每個帳戶的處理各自管理交易
        processed = 0
        for account_id in account_ids:
            if _clock() - started > settings.paper_tick_time_limit_seconds:
                break
            processed += 1
            try:
                outcomes[_tick(session, account_id, settings)["outcome"]] += 1
            except Exception:
                # 例外的內容可能帶著連線資訊，只寫進日誌；這個帳戶下一輪再試
                logger.exception("處理模擬交易 %s 時發生非預期的錯誤", account_id)
                session.rollback()
                outcomes[CRASHED] += 1
        _remember(session)
        deferred = len(account_ids) - processed
        if deferred:
            logger.warning("這一輪的時間用完，還有 %d 個模擬交易留給下一輪", deferred)
        return {"accounts": len(account_ids), "outcomes": dict(outcomes), "deferred": deferred}
    finally:
        session.close()
