"""市場快照：某一個時刻（`as_of`）規則引擎看到的一切，整理成有識別碼、可以引用的事件。

快照由一次逐根處理產生：K 線依收盤時間送入，時間走過 `as_of` 之前就把當下的狀態記下來。
所以快照在結構上不可能包含 `as_of` 之後的資料——不是靠事後過濾。
Agent 只看得到快照，看不到產生快照的引擎。

識別碼（例如 `15m-mss-202601011045-bullish-internal`）由內容決定，同樣的輸入永遠得到同一個。
"""

import hashlib
import json
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core.jsonable import json_safe
from app.core.timeframes import Timeframe
from app.modules.smc.config import SmcConfig
from app.modules.smc.engine import SmcEngine
from app.modules.smc.multi_timeframe import MultiTimeframeEngine, merge_bars
from app.modules.smc.types import (
    Bar,
    Displacement,
    EngineEvent,
    LiquidityLevel,
    LiquidityStatus,
    StructureBreak,
    SwingPoint,
    Zone,
)

SNAPSHOT_VERSION = "1"
SUMMARY_LOOKBACK = 20
BARS_KEPT = 48
STRUCTURE_KEPT = 24
SWINGS_KEPT = 12
LEVELS_PER_SIDE = 6
TAKEN_LEVELS_KEPT = 8
ZONES_KEPT = 12
TICK_EVERY_BARS = 500
SNAPSHOT_ID_LENGTH = 24


@dataclass(frozen=True, slots=True)
class MarketSnapshot:
    symbol: str
    as_of: datetime
    timeframes: Mapping[str, Mapping[str, Any]]
    """時間框架 → 摘要、K 線、結構事件、流動性、價格區域。內容都可以存成 JSON。"""

    @property
    def snapshot_id(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()[:SNAPSHOT_ID_LENGTH]

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": SNAPSHOT_VERSION,
            "symbol": self.symbol,
            "as_of": self.as_of.isoformat(),
            "timeframes": {name: dict(content) for name, content in self.timeframes.items()},
        }


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y%m%d%H%M")


def _structure_record(timeframe: str, item: StructureBreak | Displacement) -> dict[str, Any]:
    common = {
        "direction": item.direction.value,
        "formed_at": item.time.isoformat(),
        "available_at": item.confirmed_at.isoformat(),
    }
    if isinstance(item, Displacement):
        event_id = f"{timeframe}-displacement-{_stamp(item.confirmed_at)}-{item.direction.value}"
        return {"event_id": event_id, "type": "displacement", **common, "body_atr": item.body_atr}
    event_id = (
        f"{timeframe}-{item.kind.value}-{_stamp(item.confirmed_at)}"
        f"-{item.direction.value}-{item.scope.value}"
    )
    return {
        "event_id": event_id,
        "type": item.kind.value,
        **common,
        "scope": item.scope.value,
        "level": item.level,
        "with_displacement": item.with_displacement,
        "after_sweep": item.after_sweep,
    }


def _swing_record(timeframe: str, swing: SwingPoint) -> dict[str, Any]:
    name = f"{_stamp(swing.time)}-{swing.kind.value}-{swing.scope.value}"
    return {
        "event_id": f"{timeframe}-swing-{name}",
        "type": "swing",
        "kind": swing.kind.value,
        "scope": swing.scope.value,
        "price": swing.price,
        "label": swing.label.value if swing.label else None,
        "formed_at": swing.time.isoformat(),
        "available_at": swing.confirmed_at.isoformat(),
    }


def _in_atr(distance: float, atr: float | None) -> float | None:
    return None if not atr else round(distance / atr, 4)


def _level_record(
    timeframe: str, level: LiquidityLevel, price: float, atr: float | None
) -> dict[str, Any]:
    return {
        "event_id": f"{timeframe}-liquidity-{level.id}",
        "side": "BSL" if level.side.value == "buy_side" else "SSL",
        "kind": level.kind.value,
        "label": level.label or None,
        "price": level.price,
        "state": level.status.value,
        "distance_atr": _in_atr(level.price - price, atr),
        "available_at": level.created_at.isoformat(),
        "swept_at": level.swept_at.isoformat() if level.swept_at else None,
        "raided_at": level.raided_at.isoformat() if level.raided_at else None,
    }


def _levels(engine: SmcEngine, timeframe: str, price: float) -> list[dict[str, Any]]:
    """兩側各取最近的幾個還在的價位，加上最近被取走的幾個。"""
    atr = engine.atr
    ordered = sorted(engine.intact_liquidity(), key=lambda item: (abs(item.price - price), item.id))
    chosen: list[LiquidityLevel] = []
    for side in ("buy_side", "sell_side"):
        chosen.extend([item for item in ordered if item.side.value == side][:LEVELS_PER_SIDE])
    taken = [
        item for item in engine.liquidity_levels() if item.status is not LiquidityStatus.INTACT
    ]
    taken.sort(key=lambda item: (item.swept_at or item.raided_at or item.created_at, item.id))
    return [
        _level_record(timeframe, item, price, atr)
        for item in [*chosen, *taken[-TAKEN_LEVELS_KEPT:]]
    ]


def _zone_record(timeframe: str, zone: Zone, price: float, atr: float | None) -> dict[str, Any]:
    return {
        "event_id": f"{timeframe}-zone-{zone.id}",
        "type": zone.kind.value,
        "direction": zone.direction.value,
        "lower": zone.bottom,
        "upper": zone.top,
        "status": zone.status.value,
        "fill_ratio": round(zone.fill_ratio, 4),
        "distance_atr": _in_atr(zone.midpoint - price, atr),
        "available_at": zone.created_at.isoformat(),
    }


def _zones(engine: SmcEngine, timeframe: str, price: float) -> list[dict[str, Any]]:
    nearest = sorted(engine.open_zones(), key=lambda item: (abs(item.midpoint - price), item.id))
    return [_zone_record(timeframe, item, price, engine.atr) for item in nearest[:ZONES_KEPT]]


def _bar_record(bar: Bar) -> dict[str, Any]:
    return {
        "open_time": bar.open_time.isoformat(),
        "close_time": bar.close_time.isoformat(),
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "close": bar.close,
        "volume": bar.volume,
    }


class _EventLog:
    """各時間框架最近的結構事件與 Swing（引擎本身只保留狀態，不保留事件的歷史）。"""

    def __init__(self, timeframes: Iterable[Timeframe]) -> None:
        names = tuple(timeframes)
        self.structure = {name: deque[dict[str, Any]](maxlen=STRUCTURE_KEPT) for name in names}
        self.swings = {name: deque[dict[str, Any]](maxlen=SWINGS_KEPT) for name in names}

    def observe(self, timeframe: Timeframe, events: Iterable[EngineEvent]) -> None:
        for event in events:
            subject = event.subject
            if isinstance(subject, StructureBreak | Displacement):
                self.structure[timeframe].append(_structure_record(timeframe.value, subject))
            elif isinstance(subject, SwingPoint):
                self.swings[timeframe].append(_swing_record(timeframe.value, subject))


def _timeframe_content(engine: SmcEngine, timeframe: Timeframe, log: _EventLog) -> dict[str, Any]:
    last = engine.last_bar
    if last is None:
        return {"status": "missing"}
    name, dealing = timeframe.value, engine.dealing_range
    return {
        "status": "ok",
        "last_close": last.close,
        "last_close_time": last.close_time.isoformat(),
        "atr": engine.atr,
        "summary": engine.summary(SUMMARY_LOOKBACK).to_dict(),
        "dealing_range": (
            None
            if dealing is None
            else {
                "event_id": f"{name}-range-{_stamp(dealing.confirmed_at)}",
                "low": dealing.low,
                "high": dealing.high,
                "equilibrium": dealing.equilibrium,
                "direction": dealing.direction.value,
                "available_at": dealing.confirmed_at.isoformat(),
            }
        ),
        "bars": [_bar_record(bar) for bar in engine.recent_bars(BARS_KEPT)],
        "structure": list(log.structure[timeframe]),
        "swings": list(log.swings[timeframe]),
        "liquidity": _levels(engine, name, last.close),
        "zones": _zones(engine, name, last.close),
    }


def record_snapshots(
    symbol: str,
    series: Mapping[Timeframe, Sequence[Bar]],
    configs: Mapping[Timeframe, SmcConfig],
    moments: Iterable[datetime],
    *,
    tick: Callable[[], None] | None = None,
) -> dict[datetime, MarketSnapshot]:
    """一次處理完，記下 `moments` 每一個時刻的快照（包含剛好在那一刻收盤的 K 線）。"""
    engine = MultiTimeframeEngine(configs)
    log = _EventLog(configs)
    waiting = deque(sorted(set(moments)))
    found: dict[datetime, MarketSnapshot] = {}

    def capture(moment: datetime) -> None:
        content = {
            timeframe.value: json_safe(_timeframe_content(engine.engine(timeframe), timeframe, log))
            for timeframe in engine.timeframes
        }
        found[moment] = MarketSnapshot(symbol, moment, content)

    for count, (timeframe, bar) in enumerate(merge_bars({name: series[name] for name in configs})):
        if tick is not None and count % TICK_EVERY_BARS == 0:
            tick()
        while waiting and bar.close_time > waiting[0]:
            capture(waiting.popleft())
        if not waiting:
            break
        log.observe(timeframe, engine.on_bar(timeframe, bar))
    for moment in waiting:
        capture(moment)
    return found
