"""SMC / ICT 分析結果：一次分析（run）與它產生的所有偵測結果。

每筆結果都屬於某一次分析。分析本身記錄了標的、時間框架、資料範圍、規則版本與完整設定，
所以任何一筆結果都可以追溯到「用哪些資料、哪一套定義算出來的」。

共用的時間欄位：
- `candle_time`：型態發生在哪一根 K 線（該 K 線的開盤時間）。
- `confirmed_at`：這筆結果最早可以被知道的時刻（確認它的那根 K 線的收盤時間）。
  查詢「某個時刻 T 已知的結果」時，條件一律是 `confirmed_at <= T`。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.reference import PRICE

RUN_FK = "analysis_runs.id"
NAME_LENGTH = 64


class AnalysisRun(Base):
    """一次分析：對某個標的 × 時間框架的一段已收盤 K 線，用一份固定的設定執行規則引擎。"""

    __tablename__ = "analysis_runs"
    __table_args__ = (
        Index("ix_analysis_runs_target", "symbol_id", "timeframe", "status", "finished_at"),
        Index("ix_analysis_runs_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    symbol_id: Mapped[int] = mapped_column(
        ForeignKey("trading_symbols.id", ondelete="RESTRICT"), nullable=False
    )
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    # 請求的範圍：開盤時間落在 [range_start, range_end) 的 K 線；NULL 表示不限制
    range_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    range_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")

    # ---- 用哪一套定義 ----
    rule_version: Mapped[str] = mapped_column(String(16), nullable=False)
    config_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    # ---- 實際用了哪些資料（執行完成後填入）----
    bars_processed: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    first_bar_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_bar_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 最後一根 K 線的收盤時間：這次分析的結果「截至」這個時刻
    analysed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    missing_bars: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    input_checksum: Mapped[str | None] = mapped_column(String(64))
    result_counts: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    task_id: Mapped[str | None] = mapped_column(String(64))
    requested_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunResultMixin:
    """所有偵測結果共用的欄位。分析被刪除時，它的結果一併刪除。"""

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(RUN_FK, ondelete="CASCADE"), nullable=False
    )
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SwingPointRecord(RunResultMixin, Base):
    """已確認的 Swing High / Low。尚未確認的候選不會寫入。"""

    __tablename__ = "swing_points"
    __table_args__ = (
        Index("ix_swing_points_run_confirmed", "run_id", "confirmed_at"),
        CheckConstraint("confirmed_at > candle_time", name="confirmed_after_candle"),
    )

    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    scope: Mapped[str] = mapped_column(String(8), nullable=False)
    price: Mapped[float] = mapped_column(PRICE, nullable=False)
    candle_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    label: Mapped[str | None] = mapped_column(String(4))


class MarketStructureRecord(RunResultMixin, Base):
    """結構突破：BOS、CHoCH、MSS（三者分開記錄，不互相取代）。"""

    __tablename__ = "market_structures"
    __table_args__ = (
        Index("ix_market_structures_run_confirmed", "run_id", "confirmed_at"),
        CheckConstraint("confirmed_at > candle_time", name="confirmed_after_candle"),
    )

    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    scope: Mapped[str] = mapped_column(String(8), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    # 被突破的價位，以及形成它的 Swing 所在的 K 線
    level: Mapped[float] = mapped_column(PRICE, nullable=False)
    level_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    candle_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    trend_before: Mapped[str | None] = mapped_column(String(8))
    with_displacement: Mapped[bool] = mapped_column(Boolean, nullable=False)
    after_sweep: Mapped[bool] = mapped_column(Boolean, nullable=False)


class DisplacementRecord(RunResultMixin, Base):
    __tablename__ = "displacements"
    __table_args__ = (
        Index("ix_displacements_run_confirmed", "run_id", "confirmed_at"),
        CheckConstraint("confirmed_at > candle_time", name="confirmed_after_candle"),
    )

    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    candle_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    body_atr: Mapped[float] = mapped_column(Float, nullable=False)
    body_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    volume_ratio: Mapped[float | None] = mapped_column(Float)
    consecutive: Mapped[int] = mapped_column(Integer, nullable=False)
    relative_body: Mapped[float | None] = mapped_column(Float)


class ZoneMixin(RunResultMixin):
    """價格區域共用的欄位。`confirmed_at` 是區域建立（可以被知道）的時間。

    狀態欄位記錄的是「分析結束時」的狀態；過去某個時刻的狀態要用各個時間欄位重建：
    `invalidated_at`、`expired_at`、`mitigated_at` 依序判斷是否早於或等於該時刻。
    `fill_ratio` 沒有對應的時間欄位，只代表分析結束時的最大深入比例。
    """

    # 引擎在這次分析內給的編號；`origin_zone_id` 指向同一次分析內的來源區域
    zone_id: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    top: Mapped[float] = mapped_column(PRICE, nullable=False)
    bottom: Mapped[float] = mapped_column(PRICE, nullable=False)
    # 價格越過這裡，區域就失效：多方區域是下緣，空方區域是上緣
    invalidation_price: Mapped[float] = mapped_column(PRICE, nullable=False)
    candle_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    fill_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    mitigated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    origin_zone_id: Mapped[int | None] = mapped_column(Integer)
    with_displacement: Mapped[bool | None] = mapped_column(Boolean)


class FairValueGapRecord(ZoneMixin, Base):
    """FVG 與 Inverse FVG（`kind` 區分）。"""

    __tablename__ = "fair_value_gaps"
    __table_args__ = (
        UniqueConstraint("run_id", "zone_id", name="uq_fair_value_gaps_run_zone"),
        Index("ix_fair_value_gaps_run_confirmed", "run_id", "confirmed_at"),
        CheckConstraint("top > bottom", name="top_above_bottom"),
        CheckConstraint("confirmed_at > candle_time", name="confirmed_after_candle"),
    )


class OrderBlockRecord(ZoneMixin, Base):
    """Order Block 與 Breaker Block（`kind` 區分）。"""

    __tablename__ = "order_blocks"
    __table_args__ = (
        UniqueConstraint("run_id", "zone_id", name="uq_order_blocks_run_zone"),
        Index("ix_order_blocks_run_confirmed", "run_id", "confirmed_at"),
        CheckConstraint("top > bottom", name="top_above_bottom"),
        CheckConstraint("confirmed_at > candle_time", name="confirmed_after_candle"),
    )

    scope: Mapped[str | None] = mapped_column(String(8))
    break_kind: Mapped[str | None] = mapped_column(String(8))
    with_fvg: Mapped[bool | None] = mapped_column(Boolean)


class LiquidityZoneRecord(RunResultMixin, Base):
    """流動性價位。`confirmed_at` 是價位成立（可以被知道）的時間。

    狀態是「分析結束時」的狀態；過去某個時刻的狀態用 `raided_at`、`swept_at` 重建。
    """

    __tablename__ = "liquidity_zones"
    __table_args__ = (
        UniqueConstraint("run_id", "level_id", name="uq_liquidity_zones_run_level"),
        Index("ix_liquidity_zones_run_confirmed", "run_id", "confirmed_at"),
        CheckConstraint("upper >= lower", name="upper_gte_lower"),
    )

    level_id: Mapped[int] = mapped_column(Integer, nullable=False)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # 越過這個價位才算取走流動性；upper / lower 是價位的範圍（Equal Highs / Lows 有寬度）
    price: Mapped[float] = mapped_column(PRICE, nullable=False)
    upper: Mapped[float] = mapped_column(PRICE, nullable=False)
    lower: Mapped[float] = mapped_column(PRICE, nullable=False)
    candle_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    label: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    touches: Mapped[int] = mapped_column(Integer, nullable=False)
    scope: Mapped[str | None] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    raided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    swept_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LiquidityEventRecord(RunResultMixin, Base):
    """流動性被取走的事件：Raid（價格越過價位）與 Sweep（越過後收回）。"""

    __tablename__ = "liquidity_events"
    __table_args__ = (Index("ix_liquidity_events_run_confirmed", "run_id", "confirmed_at"),)

    level_id: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(8), nullable=False)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    price: Mapped[float] = mapped_column(PRICE, nullable=False)
    label: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)


class PremiumDiscountZoneRecord(RunResultMixin, Base):
    """Dealing Range。每一筆從 `confirmed_at` 起生效，直到下一筆出現為止。"""

    __tablename__ = "premium_discount_zones"
    __table_args__ = (
        Index("ix_premium_discount_zones_run_confirmed", "run_id", "confirmed_at"),
        CheckConstraint("high > low", name="high_above_low"),
    )

    low: Mapped[float] = mapped_column(PRICE, nullable=False)
    low_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    high: Mapped[float] = mapped_column(PRICE, nullable=False)
    high_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    equilibrium: Mapped[float] = mapped_column(PRICE, nullable=False)
    ote_low: Mapped[float] = mapped_column(PRICE, nullable=False)
    ote_high: Mapped[float] = mapped_column(PRICE, nullable=False)


class TradingSessionRecord(RunResultMixin, Base):
    """已結束的交易時段與它的高低點。`confirmed_at` 是時段結束的時間。"""

    __tablename__ = "trading_sessions"
    __table_args__ = (
        Index("ix_trading_sessions_run_confirmed", "run_id", "confirmed_at"),
        CheckConstraint("end_time > start_time", name="end_after_start"),
        CheckConstraint("high >= low", name="high_gte_low"),
    )

    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    high: Mapped[float] = mapped_column(PRICE, nullable=False)
    low: Mapped[float] = mapped_column(PRICE, nullable=False)


class OpeningPriceRecord(RunResultMixin, Base):
    """固定時刻的開盤價（Midnight Open、Daily Open 等）。"""

    __tablename__ = "opening_prices"
    __table_args__ = (Index("ix_opening_prices_run_confirmed", "run_id", "confirmed_at"),)

    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    candle_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    price: Mapped[float] = mapped_column(PRICE, nullable=False)
