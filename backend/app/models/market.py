"""市場資料：K 線、資金費率、未平倉量、委託簿快照、同步工作、資料品質報告。"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.reference import PRICE

# 費率的小數位數比價格多（例如 -0.0000221069988272）
RATE = Numeric(24, 18, asdecimal=False)
SYMBOL_FK = "trading_symbols.id"


class MarketCandle(Base):
    """K 線。主鍵 (symbol_id, timeframe, open_time) 同時提供唯一性與時間範圍查詢的索引。

    已收盤（is_closed=true）的資料列不會再被覆寫；未收盤的資料列會在之後同步時被更新。
    """

    __tablename__ = "market_candles"
    __table_args__ = (
        CheckConstraint("high >= low", name="high_gte_low"),
        CheckConstraint(
            "high >= open AND high >= close AND low <= open AND low <= close",
            name="ohlc_consistent",
        ),
        CheckConstraint("low > 0", name="positive_price"),
        CheckConstraint("volume >= 0", name="non_negative_volume"),
        CheckConstraint("close_time > open_time", name="close_after_open"),
    )

    symbol_id: Mapped[int] = mapped_column(
        ForeignKey(SYMBOL_FK, ondelete="RESTRICT"), primary_key=True
    )
    timeframe: Mapped[str] = mapped_column(String(8), primary_key=True)
    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    close_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[float] = mapped_column(PRICE, nullable=False)
    high: Mapped[float] = mapped_column(PRICE, nullable=False)
    low: Mapped[float] = mapped_column(PRICE, nullable=False)
    close: Mapped[float] = mapped_column(PRICE, nullable=False)
    volume: Mapped[float] = mapped_column(PRICE, nullable=False)
    volume_contracts: Mapped[float | None] = mapped_column(PRICE)
    quote_volume: Mapped[float | None] = mapped_column(PRICE)
    trade_count: Mapped[int | None] = mapped_column(BigInteger)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FundingRateRecord(Base):
    __tablename__ = "funding_rates"

    symbol_id: Mapped[int] = mapped_column(
        ForeignKey(SYMBOL_FK, ondelete="RESTRICT"), primary_key=True
    )
    funding_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    funding_rate: Mapped[float] = mapped_column(RATE, nullable=False)
    realized_rate: Mapped[float | None] = mapped_column(RATE)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class OpenInterestRecord(Base):
    __tablename__ = "open_interest"

    symbol_id: Mapped[int] = mapped_column(
        ForeignKey(SYMBOL_FK, ondelete="RESTRICT"), primary_key=True
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    open_interest: Mapped[float] = mapped_column(PRICE, nullable=False)
    open_interest_base: Mapped[float | None] = mapped_column(PRICE)
    open_interest_usd: Mapped[float | None] = mapped_column(PRICE)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class OrderBookSnapshotRecord(Base):
    """委託簿快照。最佳買賣價與價差正規化成欄位；各檔位明細放 JSONB。"""

    __tablename__ = "order_book_snapshots"
    __table_args__ = (Index("ix_order_book_snapshots_symbol_time", "symbol_id", "captured_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    symbol_id: Mapped[int] = mapped_column(
        ForeignKey(SYMBOL_FK, ondelete="RESTRICT"), nullable=False
    )
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    depth: Mapped[int] = mapped_column(Integer, nullable=False)
    best_bid: Mapped[float | None] = mapped_column(PRICE)
    best_ask: Mapped[float | None] = mapped_column(PRICE)
    spread: Mapped[float | None] = mapped_column(PRICE)
    bids: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    asks: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)


class DataSyncJob(Base):
    """資料同步工作：記錄範圍、狀態與進度游標，中斷後可以從游標繼續。"""

    __tablename__ = "data_sync_jobs"
    __table_args__ = (
        Index("ix_data_sync_jobs_status_created", "status", "created_at"),
        Index("ix_data_sync_jobs_target", "symbol_id", "data_type", "timeframe"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    symbol_id: Mapped[int] = mapped_column(
        ForeignKey(SYMBOL_FK, ondelete="RESTRICT"), nullable=False
    )
    data_type: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str | None] = mapped_column(String(8))
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    range_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    range_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    # 回補是由新到舊進行：游標之後（較新）的資料已經完成。
    progress_cursor: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rows_fetched: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    rows_inserted: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    rows_updated: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    rows_rejected: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    task_id: Mapped[str | None] = mapped_column(String(64))
    requested_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DataQualityReport(Base):
    __tablename__ = "data_quality_reports"
    __table_args__ = (
        Index("ix_data_quality_reports_target", "symbol_id", "timeframe", "checked_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    symbol_id: Mapped[int] = mapped_column(
        ForeignKey(SYMBOL_FK, ondelete="RESTRICT"), nullable=False
    )
    sync_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("data_sync_jobs.id", ondelete="SET NULL")
    )
    data_type: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str | None] = mapped_column(String(8))
    range_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    range_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    expected_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    missing_count: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    invalid_count: Mapped[int] = mapped_column(Integer, nullable=False)
    unclosed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    gaps: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    issues: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
