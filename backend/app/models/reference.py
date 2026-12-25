"""參考資料：交易所與交易標的。

合約規格（面值、Tick Size、最小下單量）必須來自交易所 API，不可自行假設；
尚未同步前這些欄位為 NULL，`spec_synced_at` 也是 NULL。
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

# 價格 / 數量一律以 NUMERIC 精確儲存；讀出時轉成 float 供數值運算使用。
PRICE = Numeric(30, 12, asdecimal=False)


class Exchange(Base, TimestampMixin):
    __tablename__ = "exchanges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # 這個交易所的 adapter 實際支援哪些資料類型（由 adapter 宣告，不可假造）。
    capabilities: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    symbols: Mapped[list["TradingSymbol"]] = relationship(back_populates="exchange")


class TradingSymbol(Base, TimestampMixin):
    __tablename__ = "trading_symbols"
    __table_args__ = (
        UniqueConstraint("exchange_id", "symbol", name="uq_trading_symbols_exchange_symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exchange_id: Mapped[int] = mapped_column(
        ForeignKey("exchanges.id", ondelete="RESTRICT"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    market_type: Mapped[str] = mapped_column(String(16), nullable=False, server_default="swap")
    base_asset: Mapped[str | None] = mapped_column(String(16))
    quote_asset: Mapped[str | None] = mapped_column(String(16))
    settle_asset: Mapped[str | None] = mapped_column(String(16))

    # ---- 合約規格（由交易所同步）----
    contract_value: Mapped[float | None] = mapped_column(PRICE)
    contract_value_currency: Mapped[str | None] = mapped_column(String(16))
    contract_multiplier: Mapped[float | None] = mapped_column(PRICE)
    tick_size: Mapped[float | None] = mapped_column(PRICE)
    lot_size: Mapped[float | None] = mapped_column(PRICE)
    min_order_size: Mapped[float | None] = mapped_column(PRICE)
    max_leverage: Mapped[float | None] = mapped_column(PRICE)
    listed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    spec_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    raw_spec: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))

    exchange: Mapped[Exchange] = relationship(back_populates="symbols")
