"""把規則引擎的結果轉成資料列，並分批寫進資料庫。

- 事件型的結果（Swing、結構突破、Displacement、流動性事件、Dealing Range、時段、開盤價）
  在發生時就轉成資料列。
- 有生命週期的結果（價格區域、流動性價位）在分析結束時才寫入，內容是最終狀態；
  過去任一時刻的狀態由各個時間欄位重建（見 `app.models.analysis`）。

寫入都發生在呼叫端的交易裡：這裡不 commit，分析失敗時整批結果會一起 rollback。
"""

import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.database.base import Base
from app.models import (
    DisplacementRecord,
    FairValueGapRecord,
    LiquidityEventRecord,
    LiquidityZoneRecord,
    MarketStructureRecord,
    OpeningPriceRecord,
    OrderBlockRecord,
    PremiumDiscountZoneRecord,
    SwingPointRecord,
    TradingSessionRecord,
)
from app.modules.smc.config import PremiumDiscountConfig, SmcConfig
from app.modules.smc.premium_discount import ote_bounds
from app.modules.smc.types import (
    DealingRange,
    Displacement,
    EngineEvent,
    EventType,
    LiquidityLevel,
    OpenPrice,
    SessionRange,
    StructureBreak,
    SwingPoint,
    Zone,
    ZoneKind,
)

BATCH_SIZE = 2000
GAP_KINDS = frozenset({ZoneKind.FVG, ZoneKind.INVERSE_FVG})
RESULT_MODELS: tuple[type[Base], ...] = (
    SwingPointRecord,
    MarketStructureRecord,
    DisplacementRecord,
    FairValueGapRecord,
    OrderBlockRecord,
    LiquidityZoneRecord,
    LiquidityEventRecord,
    PremiumDiscountZoneRecord,
    TradingSessionRecord,
    OpeningPriceRecord,
)
_LIQUIDITY_EVENT_NAMES = {EventType.LIQUIDITY_RAID: "raid", EventType.LIQUIDITY_SWEEP: "sweep"}

Row = dict[str, Any]


def _value(member: Any) -> Any:
    """列舉轉成它的字串值；None 維持 None。"""
    return None if member is None else member.value


def swing_row(swing: SwingPoint) -> Row:
    return {
        "kind": swing.kind.value,
        "scope": swing.scope.value,
        "price": swing.price,
        "candle_time": swing.time,
        "confirmed_at": swing.confirmed_at,
        "label": _value(swing.label),
    }


def structure_row(found: StructureBreak) -> Row:
    return {
        "kind": found.kind.value,
        "scope": found.scope.value,
        "direction": found.direction.value,
        "level": found.level,
        "level_time": found.level_time,
        "candle_time": found.time,
        "confirmed_at": found.confirmed_at,
        "trend_before": _value(found.trend_before),
        "with_displacement": found.with_displacement,
        "after_sweep": found.after_sweep,
    }


def displacement_row(found: Displacement) -> Row:
    return {
        "direction": found.direction.value,
        "candle_time": found.time,
        "confirmed_at": found.confirmed_at,
        "body_atr": found.body_atr,
        "body_ratio": found.body_ratio,
        "volume_ratio": found.volume_ratio,
        "consecutive": found.consecutive,
        "relative_body": found.relative_body,
    }


def zone_row(zone: Zone) -> Row:
    """FVG / Inverse FVG 與 Order Block / Breaker 共用的欄位；後者另外帶結構資訊。"""
    row: Row = {
        "zone_id": zone.id,
        "kind": zone.kind.value,
        "direction": zone.direction.value,
        "top": zone.top,
        "bottom": zone.bottom,
        "invalidation_price": zone.invalidation_price,
        "candle_time": zone.time,
        "confirmed_at": zone.created_at,
        "status": zone.status.value,
        "fill_ratio": zone.fill_ratio,
        "mitigated_at": zone.mitigated_at,
        "filled_at": zone.filled_at,
        "invalidated_at": zone.invalidated_at,
        "expired_at": zone.expired_at,
        "origin_zone_id": zone.origin_zone_id,
        "with_displacement": zone.with_displacement,
    }
    if zone.kind in GAP_KINDS:
        return row
    return {
        **row,
        "scope": _value(zone.scope),
        "break_kind": _value(zone.break_kind),
        "with_fvg": zone.with_fvg,
    }


def liquidity_zone_row(level: LiquidityLevel) -> Row:
    return {
        "level_id": level.id,
        "side": level.side.value,
        "kind": level.kind.value,
        "price": level.price,
        "upper": level.upper,
        "lower": level.lower,
        "candle_time": level.time,
        "confirmed_at": level.created_at,
        "label": level.label,
        "touches": level.touches,
        "scope": _value(level.scope),
        "status": level.status.value,
        "raided_at": level.raided_at,
        "swept_at": level.swept_at,
    }


def liquidity_event_row(level: LiquidityLevel, event: EngineEvent) -> Row:
    return {
        "level_id": level.id,
        "event_type": _LIQUIDITY_EVENT_NAMES[event.type],
        "side": level.side.value,
        "kind": level.kind.value,
        "price": level.price,
        "label": level.label,
        "confirmed_at": event.confirmed_at,
    }


def dealing_range_row(found: DealingRange, config: PremiumDiscountConfig) -> Row:
    ote_top, ote_bottom = ote_bounds(found, config)
    return {
        "low": found.low,
        "low_time": found.low_time,
        "high": found.high,
        "high_time": found.high_time,
        "direction": found.direction.value,
        "equilibrium": found.equilibrium,
        "ote_low": ote_bottom,
        "ote_high": ote_top,
        "confirmed_at": found.confirmed_at,
    }


def session_row(session: SessionRange, category: str) -> Row:
    return {
        "name": session.name,
        "category": category,
        "start_time": session.start,
        "end_time": session.end,
        "high": session.high,
        "low": session.low,
        "confirmed_at": session.confirmed_at,
    }


def opening_price_row(opened: OpenPrice) -> Row:
    return {
        "name": opened.name,
        "candle_time": opened.time,
        "price": opened.price,
        "confirmed_at": opened.confirmed_at,
    }


class ResultWriter:
    """累積一次分析的結果，滿一批就寫入。"""

    def __init__(self, session: Session, run_id: uuid.UUID, config: SmcConfig) -> None:
        self._session = session
        self._run_id = run_id
        self._range_config = config.premium_discount
        self._categories = {item.name: item.category for item in config.session.sessions}
        self._buffers: dict[type[Base], list[Row]] = {model: [] for model in RESULT_MODELS}
        self._counts: Counter[str] = Counter()

    @property
    def counts(self) -> dict[str, int]:
        """每張結果表寫入的筆數（含還在緩衝區、尚未送出的）。"""
        return {model.__tablename__: self._counts[model.__tablename__] for model in RESULT_MODELS}

    def add_events(self, events: Iterable[EngineEvent]) -> None:
        for event in events:
            target = self._row_for(event)
            if target is not None:
                self._add(*target)

    def _row_for(self, event: EngineEvent) -> tuple[type[Base], Row] | None:
        """事件對應的資料表與資料列；不在這裡寫入的事件回傳 None。

        區域與流動性價位的建立 / 狀態變化事件不寫入：它們的最終狀態會在分析結束時寫入。
        """
        subject = event.subject
        if isinstance(subject, SwingPoint):
            return SwingPointRecord, swing_row(subject)
        if isinstance(subject, StructureBreak):
            return MarketStructureRecord, structure_row(subject)
        if isinstance(subject, Displacement):
            return DisplacementRecord, displacement_row(subject)
        if isinstance(subject, DealingRange):
            return PremiumDiscountZoneRecord, dealing_range_row(subject, self._range_config)
        if isinstance(subject, SessionRange):
            return TradingSessionRecord, session_row(subject, self._categories[subject.name])
        if isinstance(subject, OpenPrice):
            return OpeningPriceRecord, opening_price_row(subject)
        if isinstance(subject, LiquidityLevel) and event.type in _LIQUIDITY_EVENT_NAMES:
            return LiquidityEventRecord, liquidity_event_row(subject, event)
        return None

    def add_final_state(self, zones: Sequence[Zone], levels: Sequence[LiquidityLevel]) -> None:
        for zone in zones:
            model = FairValueGapRecord if zone.kind in GAP_KINDS else OrderBlockRecord
            self._add(model, zone_row(zone))
        for level in levels:
            self._add(LiquidityZoneRecord, liquidity_zone_row(level))

    def flush(self) -> None:
        for model in RESULT_MODELS:
            self._send(model)

    def _add(self, model: type[Base], row: Row) -> None:
        buffer = self._buffers[model]
        buffer.append({"run_id": self._run_id, **row})
        self._counts[model.__tablename__] += 1
        if len(buffer) >= BATCH_SIZE:
            self._send(model)

    def _send(self, model: type[Base]) -> None:
        buffer = self._buffers[model]
        if buffer:
            # render_nulls：空值照樣寫成 NULL。少了它，ORM 會依「哪些欄位是空的」把同一批
            # 拆成許多小批，選填時間欄位多的資料表（區域、流動性價位）幾乎變成逐列寫入。
            self._session.execute(insert(model).execution_options(render_nulls=True), buffer)
            self._buffers[model] = []
