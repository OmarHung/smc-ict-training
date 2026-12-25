"""SMC / ICT 規則引擎的領域型別。全部不可變。

每個偵測結果都有兩個時間：
- `time`：型態「發生」在哪一根 K 線（該 K 線的開盤時間）。
- `confirmed_at`：這個結果「最早可以被知道」的時刻，也就是確認它的那根 K 線的收盤時間。

任何使用這些結果的程式（特徵、Setup、回測）只能使用 `confirmed_at <= 當下` 的結果。
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.core.timeframes import Timeframe
from app.modules.market_data.types import Candle


class UnclosedBarError(ValueError):
    """嘗試把尚未收盤的 K 線送進規則引擎。"""


class Direction(StrEnum):
    BULLISH = "bullish"
    BEARISH = "bearish"

    @property
    def opposite(self) -> "Direction":
        return Direction.BEARISH if self is Direction.BULLISH else Direction.BULLISH


class SwingKind(StrEnum):
    HIGH = "high"
    LOW = "low"


class SwingLabel(StrEnum):
    HH = "HH"
    HL = "HL"
    LH = "LH"
    LL = "LL"
    EQH = "EQH"
    EQL = "EQL"


class Scope(StrEnum):
    INTERNAL = "internal"
    EXTERNAL = "external"


class BreakKind(StrEnum):
    BOS = "bos"
    CHOCH = "choch"
    MSS = "mss"


class ZoneKind(StrEnum):
    FVG = "fvg"
    INVERSE_FVG = "inverse_fvg"
    ORDER_BLOCK = "order_block"
    BREAKER = "breaker"


class ZoneStatus(StrEnum):
    ACTIVE = "active"
    MITIGATED = "mitigated"
    INVALIDATED = "invalidated"
    EXPIRED = "expired"
    """超過有效期（`max_age_bars`）仍未失效：不再視為有效區域，也不再更新。"""


class LiquiditySide(StrEnum):
    BUY_SIDE = "buy_side"
    """壓在高點上方的流動性（空單停損、突破買單）。"""
    SELL_SIDE = "sell_side"
    """壓在低點下方的流動性。"""


class LiquidityKind(StrEnum):
    SWING = "swing"
    EQUAL = "equal"
    PREVIOUS_DAY = "previous_day"
    PREVIOUS_WEEK = "previous_week"
    PREVIOUS_MONTH = "previous_month"
    SESSION = "session"


class LiquidityStatus(StrEnum):
    INTACT = "intact"
    RAIDED = "raided"
    """價格曾經越過這個價位（流動性已被取走），但沒有在期限內收回。"""
    SWEPT = "swept"
    """價格越過後又收回到價位之內（掃單後反轉）。"""


class EventType(StrEnum):
    SWING = "swing"
    STRUCTURE_BREAK = "structure_break"
    DISPLACEMENT = "displacement"
    ZONE_CREATED = "zone_created"
    ZONE_MITIGATED = "zone_mitigated"
    ZONE_INVALIDATED = "zone_invalidated"
    ZONE_EXPIRED = "zone_expired"
    LIQUIDITY_CREATED = "liquidity_created"
    LIQUIDITY_RAID = "liquidity_raid"
    LIQUIDITY_SWEEP = "liquidity_sweep"
    DEALING_RANGE = "dealing_range"
    SESSION_CLOSED = "session_closed"
    OPEN_PRICE = "open_price"


@dataclass(frozen=True, slots=True)
class Bar:
    """一根已收盤的 K 線。規則引擎只接受這個型別。"""

    open_time: datetime
    close_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def body(self) -> float:
        return abs(self.close - self.open)

    @property
    def range(self) -> float:
        return self.high - self.low

    @property
    def is_bullish(self) -> bool:
        return self.close > self.open

    @property
    def is_bearish(self) -> bool:
        return self.close < self.open


def bar_from_candle(candle: Candle, timeframe: Timeframe) -> Bar:
    """把市場資料的 K 線轉成引擎用的 Bar。尚未收盤的 K 線一律拒絕。"""
    if not candle.is_closed:
        raise UnclosedBarError(f"K 線 {candle.open_time.isoformat()} 尚未收盤，不可用於分析")
    return Bar(
        open_time=candle.open_time,
        close_time=timeframe.close_time(candle.open_time),
        open=candle.open,
        high=candle.high,
        low=candle.low,
        close=candle.close,
        volume=candle.volume,
    )


def _happened(event_time: datetime | None, moment: datetime) -> bool:
    return event_time is not None and event_time <= moment


def zone_status_at(
    moment: datetime,
    *,
    created_at: datetime,
    mitigated_at: datetime | None,
    invalidated_at: datetime | None,
    expired_at: datetime | None,
) -> ZoneStatus | None:
    """由生命週期的時間重建價格區域在 `moment` 的狀態；那時還不存在則為 None。

    引擎裡的區域與資料庫裡儲存的區域都用這個函式，確保「過去某個時刻的狀態」只有一種算法。
    """
    if created_at > moment:
        return None
    if _happened(invalidated_at, moment):
        return ZoneStatus.INVALIDATED
    if _happened(expired_at, moment):
        return ZoneStatus.EXPIRED
    if _happened(mitigated_at, moment):
        return ZoneStatus.MITIGATED
    return ZoneStatus.ACTIVE


def liquidity_status_at(
    moment: datetime,
    *,
    created_at: datetime,
    raided_at: datetime | None,
    swept_at: datetime | None,
) -> LiquidityStatus | None:
    """由時間欄位重建流動性價位在 `moment` 的狀態；那時還不存在則為 None。"""
    if created_at > moment:
        return None
    if _happened(swept_at, moment):
        return LiquidityStatus.SWEPT
    if _happened(raided_at, moment):
        return LiquidityStatus.RAIDED
    return LiquidityStatus.INTACT


@dataclass(frozen=True, slots=True)
class SwingPoint:
    kind: SwingKind
    scope: Scope
    price: float
    time: datetime
    confirmed_at: datetime
    label: SwingLabel | None
    """與前一個同類 Swing 比較的結果；第一個 Swing 沒有比較對象，為 None。"""


@dataclass(frozen=True, slots=True)
class PendingSwing:
    """尚未確認的 Swing 候選：右側的 K 線還沒有全部收盤，之後可能成立，也可能被取消。

    只供顯示（例如在圖表上標示「可能的高點」）。它不是引擎回報的結果，
    不可以用在分析、特徵或交易決策裡——在它確認之前使用，等於偷看了還沒發生的事。
    """

    kind: SwingKind
    scope: Scope
    price: float
    time: datetime
    bars_remaining: int
    """還要幾根 K 線收盤才能確認。"""


@dataclass(frozen=True, slots=True)
class StructureBreak:
    kind: BreakKind
    scope: Scope
    direction: Direction
    level: float
    """被突破的價位。"""
    level_time: datetime
    """被突破的 Swing 所在的 K 線。"""
    time: datetime
    """完成突破的那根 K 線。"""
    confirmed_at: datetime
    trend_before: Direction | None
    with_displacement: bool
    after_sweep: bool


@dataclass(frozen=True, slots=True)
class Displacement:
    direction: Direction
    time: datetime
    confirmed_at: datetime
    body_atr: float
    """實體大小是 ATR 的幾倍。"""
    body_ratio: float
    """實體占整根 K 線範圍的比例。"""
    volume_ratio: float | None
    consecutive: int = 1
    """到這根為止，連續幾根同方向的 K 線（含這根）。"""
    relative_body: float | None = None
    """實體是「之前幾根 K 線平均實體」的幾倍；平均值還沒有足夠資料時為 None。"""


@dataclass(frozen=True, slots=True)
class Zone:
    """價格區域（FVG、Order Block 及其反轉型態）。

    狀態由時間欄位決定，所以任何時刻 T 的狀態都可以重建：
    `created_at <= T` 才存在；`mitigated_at <= T` 才算已被回測；`invalidated_at <= T` 才算失效；
    `expired_at <= T` 才算過期。
    """

    id: int
    kind: ZoneKind
    direction: Direction
    top: float
    bottom: float
    time: datetime
    """形成這個區域的 K 線（FVG 為中間那根；Order Block 為該根 K 線）。"""
    created_at: datetime
    status: ZoneStatus = ZoneStatus.ACTIVE
    fill_ratio: float = 0.0
    """價格深入區域的最大比例（0 = 未觸及，1 = 完全穿越）。"""
    mitigated_at: datetime | None = None
    """第一次回測到設定的深度（`mitigation`）的時間。"""
    filled_at: datetime | None = None
    """第一次被完全填補（價格到達區域另一側）的時間。"""
    invalidated_at: datetime | None = None
    expired_at: datetime | None = None
    origin_zone_id: int | None = None
    """反轉型態（Inverse FVG、Breaker）的來源區域。"""
    scope: Scope | None = None
    """Order Block / Breaker：由哪一層結構的突破建立（內部 / 外部）。"""
    break_kind: BreakKind | None = None
    """Order Block：造成它的是 BOS 還是 CHoCH。"""
    with_displacement: bool | None = None
    """Order Block：造成突破的走勢中有 Displacement。FVG：中間那根 K 線是 Displacement。"""
    with_fvg: bool | None = None
    """Order Block：造成突破的走勢中留下了同方向的 FVG（以突破當根收盤時已成立的為準）。"""

    @property
    def midpoint(self) -> float:
        return (self.top + self.bottom) / 2

    @property
    def size(self) -> float:
        return self.top - self.bottom

    @property
    def invalidation_price(self) -> float:
        """價格越過這裡，區域就失效：多方區域是下緣，空方區域是上緣。"""
        return self.bottom if self.direction is Direction.BULLISH else self.top

    def status_at(self, moment: datetime) -> ZoneStatus | None:
        """`moment` 當下的狀態；那時還不存在則為 None。

        `fill_ratio` 沒有對應的時間欄位：它是「到最後一根 K 線為止」的最大值，
        不能當成過去某個時刻的值使用。
        """
        return zone_status_at(
            moment,
            created_at=self.created_at,
            mitigated_at=self.mitigated_at,
            invalidated_at=self.invalidated_at,
            expired_at=self.expired_at,
        )


@dataclass(frozen=True, slots=True)
class LiquidityLevel:
    id: int
    side: LiquiditySide
    kind: LiquidityKind
    price: float
    time: datetime
    """形成這個價位的 K 線（或期間的起點）。"""
    created_at: datetime
    label: str = ""
    """補充說明，例如 PDH、asia_high、EQH×3。"""
    touches: int = 1
    scope: Scope | None = None
    """由哪一層結構的 Swing 形成（內部 / 外部流動性）；期間與時段的價位沒有層級。"""
    band: float = 0.0
    """價位的寬度：Equal Highs / Lows 由多個相近的 Swing 組成，寬度是它們之間的最大價差。"""
    status: LiquidityStatus = LiquidityStatus.INTACT
    raided_at: datetime | None = None
    swept_at: datetime | None = None

    @property
    def upper(self) -> float:
        """價位的上緣。`price` 是「越過它才算取走」的那一側：買方在上緣、賣方在下緣。"""
        return self.price if self.side is LiquiditySide.BUY_SIDE else self.price + self.band

    @property
    def lower(self) -> float:
        return self.price - self.band if self.side is LiquiditySide.BUY_SIDE else self.price

    def status_at(self, moment: datetime) -> LiquidityStatus | None:
        """`moment` 當下的狀態；那時還不存在則為 None。"""
        return liquidity_status_at(
            moment, created_at=self.created_at, raided_at=self.raided_at, swept_at=self.swept_at
        )


@dataclass(frozen=True, slots=True)
class DealingRange:
    """目前的交易區間：用來判斷 Premium / Discount 與 OTE。"""

    low: float
    low_time: datetime
    high: float
    high_time: datetime
    direction: Direction
    """最近一段走勢的方向：低點在前為多方走勢，高點在前為空方走勢。"""
    confirmed_at: datetime

    @property
    def equilibrium(self) -> float:
        return (self.high + self.low) / 2

    @property
    def size(self) -> float:
        return self.high - self.low


@dataclass(frozen=True, slots=True)
class SessionRange:
    name: str
    start: datetime
    end: datetime
    high: float
    low: float
    confirmed_at: datetime


@dataclass(frozen=True, slots=True)
class OpenPrice:
    """某個固定時刻的開盤價（例如紐約午夜的 Midnight Open、每日的 Daily Open）。"""

    name: str
    time: datetime
    """這個開盤價所屬 K 線的開盤時間。"""
    price: float
    confirmed_at: datetime
    """那根 K 線的收盤時間：引擎只處理已收盤的 K 線，所以到這時才回報。"""


EventSubject = (
    SwingPoint
    | StructureBreak
    | Displacement
    | Zone
    | LiquidityLevel
    | DealingRange
    | SessionRange
    | OpenPrice
)


@dataclass(frozen=True, slots=True)
class EngineEvent:
    type: EventType
    confirmed_at: datetime
    subject: EventSubject
