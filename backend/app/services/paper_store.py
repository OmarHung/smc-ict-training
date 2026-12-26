"""把模擬交易的帳本寫進資料庫：只寫上一次處理之後（含那一刻）才出現或有變動的列。

全部寫在呼叫端的交易裡（不 commit）：任何一步失敗，這一次處理就完全不留下內容，
帳戶停在上一次處理完的樣子。
"""

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import (
    TradingEquityPoint,
    TradingOrder,
    TradingPosition,
    TradingSignal,
    TradingTransaction,
)
from app.modules.paper_trading.ledger import Ledger
from app.repositories.trading import replace_rows_since, upsert_by_setup


def store_ledger(
    session: Session, account_id: uuid.UUID, ledger: Ledger, *, since: datetime | None
) -> None:
    """寫入 `ledger` 裡從 `since` 起有變動的列；`since` 是 None 代表帳戶還沒有任何紀錄。

    呼叫之前必須先確認 `since` 之前的歷史沒有變（`Ledger.checksum`）——這裡不會去動那些列。
    訊號、交易明細與權益是「`since` 之後的整段換掉」（剛好在 `since` 的列內容相同，
    停止時則會多出平倉）；進場單與部位依 Setup 更新（從掛著變成成交、從持有變成出場）。
    """
    delta = ledger.changed_since(since)
    replace_rows_since(
        session, TradingSignal, account_id, TradingSignal.detected_at, since, delta.signals
    )
    upsert_by_setup(session, TradingOrder, account_id, delta.orders)
    upsert_by_setup(session, TradingPosition, account_id, delta.positions)
    replace_rows_since(
        session, TradingTransaction, account_id, TradingTransaction.time, since, delta.transactions
    )
    replace_rows_since(
        session, TradingEquityPoint, account_id, TradingEquityPoint.time, since, delta.equity
    )
