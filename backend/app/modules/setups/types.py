"""Setup 引擎的型別。全部不可變。

時間的意義與規則引擎一致：`detected_at` 是 Setup「最早可以被知道」的時刻
（完成型態的那根 K 線的收盤時間）。Setup 的每一個欄位都只用到這個時刻以前的資料；
唯一的例外是 `invalidated_at`，它是成立之後才發生的事，只能用在標籤與回測，不可當作特徵。
"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import Bar, Direction, EngineEvent, LiquiditySide

_DIRECTION_OF = {Direction.BULLISH: TradeDirection.LONG, Direction.BEARISH: TradeDirection.SHORT}
_MARKET_OF = {trade: market for market, trade in _DIRECTION_OF.items()}
# 做多之前被掃掉的是下方（賣方）流動性；做空之前是上方（買方）流動性
_SWEPT_BEFORE = {
    TradeDirection.LONG: LiquiditySide.SELL_SIDE,
    TradeDirection.SHORT: LiquiditySide.BUY_SIDE,
}


def trade_direction(direction: Direction) -> TradeDirection:
    """多方型態 → 做多；空方型態 → 做空。"""
    return _DIRECTION_OF[direction]


def market_direction(direction: TradeDirection) -> Direction:
    return _MARKET_OF[direction]


def swept_side(direction: TradeDirection) -> LiquiditySide:
    """這個方向的進場之前，應該被掃掉的是哪一側的流動性。"""
    return _SWEPT_BEFORE[direction]


def target_side(direction: TradeDirection) -> LiquiditySide:
    """這個方向的目標是哪一側的流動性：做多看上方、做空看下方。"""
    return _SWEPT_BEFORE[direction.opposite]


class SetupStatus(StrEnum):
    VALID = "valid"
    """必要條件全部成立，而且沒有任何排除條件成立。"""
    REJECTED = "rejected"
    """核心型態成立，但有必要條件不成立。"""
    EXCLUDED = "excluded"
    """有排除條件成立。"""


@dataclass(frozen=True, slots=True)
class MarketContext:
    """模型在一根 K 線收盤時看到的市場狀態。裡面的一切都是「此刻已經知道」的事。"""

    symbol: str
    timeframe: Timeframe
    bar: Bar
    """剛收盤的那根 K 線。"""
    index: int
    """它是這個時間框架的第幾根 K 線（從 0 起算）。"""
    events: tuple[EngineEvent, ...]
    """因為這根 K 線而確認的結果。"""
    engine: SmcEngine
    """這個時間框架的規則引擎（已處理到這根 K 線）。"""
    engines: Mapping[Timeframe, SmcEngine]
    """所有時間框架的引擎；較大的時間框架裡只有此刻已經收盤的 K 線。"""

    @property
    def now(self) -> datetime:
        return self.bar.close_time


@dataclass(frozen=True, slots=True)
class SetupCandidate:
    """模型提出的候選：核心型態已經完成，還沒有套用進場 / 停損 / 停利規則與條件。"""

    direction: TradeDirection
    anchor: str
    """這個型態的識別（例如是哪一個 FVG）。同一份定義、同一個識別只會產生一次 Setup。"""
    entry_low: float
    entry_high: float
    stop_anchor: float
    """停損所依據的結構價位（尚未加上緩衝）。"""
    conditions: Mapping[str, bool] = field(default_factory=dict)
    """模型專屬條件的結果。"""
    evidence: Mapping[str, Any] = field(default_factory=dict)
    """型態是由哪些分析結果組成的（可追溯）。"""
    target: float | None = None
    """模型提供的結構目標；沒有就是 None。"""
    expires_at: datetime | None = None
    """模型自己的期限（例如時間窗結束）；會與 `max_age_bars` 取較早者。"""


@dataclass(frozen=True, slots=True)
class DetectedSetup:
    setup_id: str
    definition: str
    definition_version: str
    model: str
    symbol: str
    timeframe: Timeframe
    direction: TradeDirection
    status: SetupStatus
    detected_at: datetime
    expires_at: datetime
    """在這個時刻之前沒有成交就失效（`max_age_bars` 與模型期限取較早者）。"""
    entry_low: float
    entry_high: float
    entry_price: float
    stop_loss: float
    take_profit: float
    reference_price: float
    """成立當下的價格：完成這個型態的那根 K 線的收盤價。"""
    risk_reward: float
    htf_bias: str | None
    """`bias_timeframes` 的整體方向：bullish / bearish / neutral；沒有設定或還不知道時為 None。"""
    conditions: Mapping[str, bool]
    """所有評估過的條件（通用 + 模型專屬）與結果。"""
    failed_required: tuple[str, ...]
    hit_exclusions: tuple[str, ...]
    optional_met: tuple[str, ...]
    evidence: Mapping[str, Any]
    invalidated_at: datetime | None = None
    """成立之後、期限之前，因為失效規則而提前失效的時刻。屬於未來資訊，不可當作特徵。"""
    invalidation_reason: str | None = None

    @property
    def risk(self) -> float:
        return abs(self.entry_price - self.stop_loss)

    @property
    def entry_deadline(self) -> datetime:
        """最後可以成交的時刻：到期或提前失效，取較早者。"""
        if self.invalidated_at is None:
            return self.expires_at
        return min(self.expires_at, self.invalidated_at)

    def to_dict(self) -> dict[str, Any]:
        """標準化輸出（可直接序列化成 JSON）。"""
        return {
            "setup_id": self.setup_id,
            "setup_type": self.model,
            "definition": self.definition,
            "definition_version": self.definition_version,
            "symbol": self.symbol,
            "timeframe": self.timeframe.value,
            "direction": self.direction.value,
            "status": self.status.value,
            "detected_at": self.detected_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
            "invalidated_at": self.invalidated_at.isoformat() if self.invalidated_at else None,
            "invalidation_reason": self.invalidation_reason,
            "entry_zone": {"low": self.entry_low, "high": self.entry_high},
            "entry_price": self.entry_price,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,
            "reference_price": self.reference_price,
            "risk_reward": self.risk_reward,
            "htf_bias": self.htf_bias,
            "conditions": dict(self.conditions),
            "failed_required": list(self.failed_required),
            "hit_exclusions": list(self.hit_exclusions),
            "optional_met": list(self.optional_met),
            "evidence": dict(self.evidence),
        }


def make_setup_id(
    *,
    definition: str,
    definition_version: str,
    symbol: str,
    timeframe: Timeframe,
    direction: TradeDirection,
    anchor: str,
) -> str:
    """由「哪份定義、哪個商品、哪個型態」決定的識別碼：同樣的輸入永遠得到同一個。"""
    parts = (definition, definition_version, symbol, timeframe.value, direction.value, anchor)
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]
