"""初始參考資料：依設定建立預設交易所與交易標的（可重複執行）。

這裡只建立「名稱」；合約規格必須由交易所 API 同步（Phase 2），不可自行填入。
"""

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Exchange, TradingSymbol

logger = logging.getLogger(__name__)

EXCHANGE_DISPLAY_NAMES = {"okx": "OKX", "binance": "Binance", "bybit": "Bybit"}


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    exchange_created: bool
    symbols_created: tuple[str, ...]


def ensure_reference_data(session: Session, settings: Settings) -> BootstrapResult:
    code = settings.default_exchange.lower()
    exchange = session.scalar(select(Exchange).where(Exchange.code == code))
    exchange_created = exchange is None
    if exchange is None:
        exchange = Exchange(code=code, name=EXCHANGE_DISPLAY_NAMES.get(code, code.upper()))
        session.add(exchange)
        session.flush()

    existing = set(
        session.scalars(
            select(TradingSymbol.symbol).where(TradingSymbol.exchange_id == exchange.id)
        )
    )
    missing = tuple(s for s in settings.default_symbols if s not in existing)
    session.add_all(TradingSymbol(exchange_id=exchange.id, symbol=s) for s in missing)
    session.flush()

    logger.info(
        "參考資料檢查完成：exchange=%s（新建=%s），新增標的=%s", code, exchange_created, missing
    )
    return BootstrapResult(exchange_created=exchange_created, symbols_created=missing)
