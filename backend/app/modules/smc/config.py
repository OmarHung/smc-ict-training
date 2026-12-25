"""SMC / ICT 規則的設定。

每個概念都有獨立、明確的參數；不同的定義方式以設定值切換，而不是寫死在程式裡。
`SmcConfig.fingerprint()` 會把「規則版本 + 全部參數」雜湊成識別碼，
任何一個參數改變都會得到不同的識別碼，所以不同定義產生的結果不會被混在一起。
"""

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, field, fields
from datetime import time
from typing import Any, Literal

from app.modules.smc.windows import zone_info

# 規則的實作有任何會改變輸出的修改時，必須遞增這個版本號。
RULE_VERSION = "1.0.0"

BreakConfirmation = Literal["close", "wick"]
ChochReference = Literal["last_swing", "protected"]
FvgMitigation = Literal["touch", "midpoint", "full"]
ZoneBoundary = Literal["wick", "body"]


# 時段與開盤價的名稱會出現在結果的標籤裡（例如 `asia_high`），所以限制字元與長度
MAX_NAME_LENGTH = 32
MAX_SESSIONS = 50
MAX_OPENS = 20
# 數值參數的上限。設定可以由 API 傳入：沒有上限的話，一個極端的值就能讓引擎配置大量記憶體、
# 或讓一次分析變得非常慢。這些上限遠大於任何有意義的用法。
MAX_BAR_COUNT = 10_000
"""以 K 線根數計的參數（左右根數、期間、回溯與等待的根數）。"""
MAX_HISTORY_SIZE = 10_000
MAX_AGE_BARS = 1_000_000
MAX_MULTIPLE = 1_000.0
"""ATR 倍數與比例。"""
MAX_PERCENT = 100.0
MAX_ECHO_LENGTH = 80
"""錯誤訊息裡引用輸入值時最多顯示幾個字元。"""
_NAME_PATTERN = re.compile(rf"[A-Za-z0-9_-]{{1,{MAX_NAME_LENGTH}}}")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def shorten(value: object) -> str:
    """錯誤訊息裡引用輸入值：過長的內容只顯示開頭，避免把大量輸入原樣寫進訊息與日誌。"""
    shown = repr(value) if not isinstance(value, str) else value
    if len(shown) <= MAX_ECHO_LENGTH:
        return shown
    return f"{shown[:MAX_ECHO_LENGTH]}…（共 {len(shown)} 個字元）"


def _require_name(name: str) -> None:
    _require(
        isinstance(name, str) and _NAME_PATTERN.fullmatch(name) is not None,
        f"名稱 {shorten(name)!r} 不合規則：只能使用英數字、底線與連字號，"
        f"長度 1 到 {MAX_NAME_LENGTH}",
    )


def _require_finite(config: object) -> None:
    """NaN 與無限大無法存成 JSON，拿來比較時也不會得到預期的結果。"""
    for item in fields(config):  # type: ignore[arg-type]
        value = getattr(config, item.name)
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{item.name} 必須是有限的數值")


def _require_at_most(maximum: float, **values: float | None) -> None:
    for name, value in values.items():
        _require(value is None or value <= maximum, f"{name} 不可超過 {maximum:g}")


def _require_local_time(name: str, value: object) -> None:
    _require(
        isinstance(value, time) and value.tzinfo is None,
        f"{name} 必須是不帶時區的當地時間（例如 09:30:00）；時區請用 timezone 欄位指定",
    )


@dataclass(frozen=True, slots=True)
class SwingConfig:
    """Swing High / Low 的判定：左邊 `left` 根都比它低（嚴格）、右邊 `right` 根都不比它高。

    右邊需要 `right` 根 K 線收盤後才能確認，所以 Swing 的確認時間一定晚於它發生的時間。
    """

    internal_left: int = 2
    internal_right: int = 2
    external_left: int = 5
    external_right: int = 5

    def __post_init__(self) -> None:
        sizes = (self.internal_left, self.internal_right, self.external_left, self.external_right)
        _require(all(size >= 1 for size in sizes), "Swing 的左右根數必須 >= 1")
        _require(
            all(size <= MAX_BAR_COUNT for size in sizes),
            f"Swing 的左右根數不可超過 {MAX_BAR_COUNT}",
        )


@dataclass(frozen=True, slots=True)
class StructureConfig:
    break_confirmation: BreakConfirmation = "close"
    """`close`：收盤價越過才算突破；`wick`：影線越過就算。"""
    min_break_atr: float = 0.0
    """越過價位的距離至少是 ATR 的幾倍才算突破；0 表示不檢查。
    ATR 還沒有資料時無法確認，不算突破。"""
    min_break_pct: float = 0.0
    """越過價位的距離至少是該價位的百分之幾；0 表示不檢查。"""
    require_displacement: bool = False
    """突破時必須伴隨同方向的 Displacement（`mss_displacement_lookback` 根之內）才算。"""
    choch_reference: ChochReference = "last_swing"
    """CHoCH 的參考價位。
    `last_swing`：逆勢突破「最近一個」反向 Swing 就算。
    `protected`：必須突破「受保護的」反向 Swing（促成最近一次 BOS 的那個回檔點）。
    """
    mss_scope: Literal["internal", "external"] = "internal"
    """MSS 以哪一層結構的逆勢突破為準。"""
    mss_displacement_lookback: int = 3
    """突破當根或之前幾根內出現同方向的 Displacement 才算 MSS。"""
    mss_requires_sweep: bool = False
    """是否要求突破之前先掃過反方向的流動性。"""
    mss_sweep_lookback: int = 20

    def __post_init__(self) -> None:
        _require_finite(self)
        _require(self.min_break_atr >= 0 and self.min_break_pct >= 0, "最小突破距離不可為負")
        _require_at_most(MAX_MULTIPLE, min_break_atr=self.min_break_atr)
        _require_at_most(MAX_PERCENT, min_break_pct=self.min_break_pct)
        _require_at_most(
            MAX_BAR_COUNT,
            mss_displacement_lookback=self.mss_displacement_lookback,
            mss_sweep_lookback=self.mss_sweep_lookback,
        )
        _require(self.mss_displacement_lookback >= 1, "mss_displacement_lookback 必須 >= 1")
        _require(self.mss_sweep_lookback >= 1, "mss_sweep_lookback 必須 >= 1")


@dataclass(frozen=True, slots=True)
class DisplacementConfig:
    """Displacement（位移）：一根明顯強於近期平均的單向 K 線。所有條件都必須成立。"""

    atr_period: int = 14
    min_body_atr: float = 1.5
    """實體至少是 ATR 的幾倍。ATR 只用「這根之前」的 K 線計算。"""
    min_body_ratio: float = 0.6
    """實體至少占整根 K 線範圍的比例。"""
    min_close_position: float = 0.0
    """收盤價在 K 線範圍內的位置下限（多方從低點算起、空方從高點算起）；0 表示不檢查。"""
    min_volume_ratio: float | None = None
    """成交量至少是近期平均的幾倍；None 表示不檢查。"""
    volume_period: int = 20
    min_consecutive: int = 1
    """到這根為止至少連續幾根同方向的 K 線（含這根）；1 表示不檢查。"""
    min_relative_body: float | None = None
    """實體至少是「之前 `momentum_period` 根平均實體」的幾倍（相對動能）；None 表示不檢查。"""
    momentum_period: int = 20
    require_fvg: bool = False
    """這根 K 線必須留下同方向的 FVG 才算。FVG 要到下一根收盤才知道，
    所以啟用後 Displacement 的確認時間會晚一根。"""

    def __post_init__(self) -> None:
        _require_finite(self)
        periods = (self.atr_period, self.volume_period, self.momentum_period)
        _require(all(period >= 1 for period in periods), "期間必須 >= 1")
        _require_at_most(
            MAX_BAR_COUNT,
            atr_period=self.atr_period,
            volume_period=self.volume_period,
            momentum_period=self.momentum_period,
            min_consecutive=self.min_consecutive,
        )
        _require_at_most(
            MAX_MULTIPLE,
            min_body_atr=self.min_body_atr,
            min_volume_ratio=self.min_volume_ratio,
            min_relative_body=self.min_relative_body,
        )
        _require(
            self.min_volume_ratio is None or self.min_volume_ratio >= 0,
            "min_volume_ratio 不可為負",
        )
        _require(self.min_consecutive >= 1, "min_consecutive 必須 >= 1")
        _require(
            self.min_relative_body is None or self.min_relative_body > 0,
            "min_relative_body 必須 > 0",
        )
        _require(self.min_body_atr > 0, "min_body_atr 必須 > 0")
        _require(0 <= self.min_body_ratio <= 1, "min_body_ratio 必須介於 0 與 1")
        _require(0 <= self.min_close_position <= 1, "min_close_position 必須介於 0 與 1")


@dataclass(frozen=True, slots=True)
class FvgConfig:
    min_size_atr: float = 0.0
    """缺口至少是 ATR 的幾倍；0 表示不過濾。"""
    min_size_pct: float = 0.0
    """缺口至少是價格的百分之幾；0 表示不過濾。"""
    mitigation: FvgMitigation = "touch"
    """多深才算被回測：`touch` 碰到就算、`midpoint` 到達中點（CE）、`full` 完全填補。"""
    invalidation: BreakConfirmation = "close"
    """越過區域另一側才算失效：以收盤價或影線為準。"""
    track_inverse: bool = True
    """失效後是否轉為反方向的 Inverse FVG。"""
    require_displacement: bool = False
    """中間那根 K 線必須是同方向的 Displacement，才建立 FVG。"""
    max_age_bars: int | None = None
    """有效期：建立之後經過幾根 K 線仍未失效就視為過期；None 表示不會過期。"""

    def __post_init__(self) -> None:
        _require_finite(self)
        _require(self.min_size_atr >= 0 and self.min_size_pct >= 0, "最小缺口不可為負")
        _require(self.max_age_bars is None or self.max_age_bars >= 1, "max_age_bars 必須 >= 1")
        _require_at_most(MAX_MULTIPLE, min_size_atr=self.min_size_atr)
        _require_at_most(MAX_PERCENT, min_size_pct=self.min_size_pct)
        _require_at_most(MAX_AGE_BARS, max_age_bars=self.max_age_bars)


@dataclass(frozen=True, slots=True)
class OrderBlockConfig:
    boundary: ZoneBoundary = "wick"
    """區域範圍：`wick` 含影線（高到低）、`body` 只取實體。"""
    max_lookback: int = 20
    """從走勢起點往回最多找幾根 K 線。"""
    require_displacement: bool = True
    """造成結構突破的那段走勢中必須有 Displacement，才建立 Order Block。"""
    scopes: tuple[Literal["internal", "external"], ...] = ("internal", "external")
    """哪些層級的結構突破會建立 Order Block。"""
    invalidation: BreakConfirmation = "close"
    track_breaker: bool = True
    """失效後是否轉為反方向的 Breaker Block。"""
    require_fvg: bool = False
    """造成結構突破的那段走勢中必須留下同方向的 FVG，才建立 Order Block。"""
    max_age_bars: int | None = None
    """有效期：建立之後經過幾根 K 線仍未失效就視為過期；None 表示不會過期。"""

    def __post_init__(self) -> None:
        _require(self.max_lookback >= 1, "max_lookback 必須 >= 1")
        _require(self.max_age_bars is None or self.max_age_bars >= 1, "max_age_bars 必須 >= 1")
        _require_at_most(MAX_BAR_COUNT, max_lookback=self.max_lookback)
        _require_at_most(MAX_AGE_BARS, max_age_bars=self.max_age_bars)
        _require(len(self.scopes) > 0, "scopes 不可為空")


@dataclass(frozen=True, slots=True)
class LiquidityConfig:
    swing_scopes: tuple[Literal["internal", "external"], ...] = ("internal", "external")
    """哪些層級的 Swing 會被視為流動性價位（內部 / 外部流動性）。"""
    equal_tolerance_atr: float = 0.1
    """同一層級的兩個 Swing 價差在 ATR 的這個倍數內，視為 Equal Highs / Lows。"""
    raid_on_touch: bool = False
    """價格剛好碰到價位（沒有越過）是否就算取走流動性。"""
    sweep_requires_reclaim: bool = True
    """Sweep 是否必須收盤回到價位之內。False 時，越過價位就算 Sweep。"""
    reclaim_window: int = 1
    """越過價位後，幾根 K 線內收回才算 Sweep（1 = 只看越過的那一根）。"""
    allow_wick_sweep: bool = True
    """只有影線越過、當根就收回，是否算 Sweep。
    False 時必須先收盤越過價位，之後 `reclaim_window` 根之內再收回才算。"""
    sweep_requires_mss: bool = False
    """收回之後，是否還要出現反方向的 MSS 才算 Sweep（確認時間是 MSS 的時間）。"""
    sweep_mss_window: int = 10
    """從收回的那一根（含）起算，幾根 K 線之內要出現 MSS。"""
    period_timezone: str = "UTC"
    """計算前一日 / 週 / 月高低點時，日界線所用的時區。"""
    track_previous_day: bool = True
    track_previous_week: bool = True
    track_previous_month: bool = True
    track_sessions: bool = True

    def __post_init__(self) -> None:
        _require_finite(self)
        zone_info(self.period_timezone)
        _require(self.equal_tolerance_atr >= 0, "equal_tolerance_atr 不可為負")
        _require_at_most(MAX_MULTIPLE, equal_tolerance_atr=self.equal_tolerance_atr)
        _require_at_most(
            MAX_BAR_COUNT,
            reclaim_window=self.reclaim_window,
            sweep_mss_window=self.sweep_mss_window,
        )
        _require(self.reclaim_window >= 1, "reclaim_window 必須 >= 1")
        _require(self.sweep_mss_window >= 1, "sweep_mss_window 必須 >= 1")
        needs_later_bar = self.sweep_requires_reclaim and not self.allow_wick_sweep
        _require(
            not needs_later_bar or self.reclaim_window >= 2,
            "不接受單純影線的 Sweep 時，reclaim_window 必須 >= 2（需要後面的 K 線來收回）",
        )


@dataclass(frozen=True, slots=True)
class PremiumDiscountConfig:
    source: Literal["swing", "day", "week", "month"] = "swing"
    """Dealing Range 的來源。
    `swing`：最近一個已確認的 Swing High 與 Swing Low（層級由 `scope` 決定）。
    `day` / `week` / `month`：剛結束的那一日 / 週 / 月的高低點。
    """
    scope: Literal["internal", "external"] = "external"
    """來源是 `swing` 時，以哪一層的 Swing 定義交易區間。"""
    timezone: str = "UTC"
    """來源是日 / 週 / 月時，日界線所用的時區。"""
    ote_min: float = 0.62
    ote_max: float = 0.79
    """OTE：從走勢終點往回折返的比例區間。"""

    def __post_init__(self) -> None:
        _require_finite(self)
        zone_info(self.timezone)
        _require(0 < self.ote_min < self.ote_max < 1, "OTE 必須滿足 0 < ote_min < ote_max < 1")


@dataclass(frozen=True, slots=True)
class SessionDefinition:
    """一個交易時段。以當地時間定義，換算成 UTC 時會套用該時區的日光節約規則。"""

    name: str
    timezone: str
    start: time
    end: time
    """結束時間（不含）。小於或等於開始時間代表跨過午夜。"""
    category: Literal["session", "killzone", "macro"] = "session"

    def __post_init__(self) -> None:
        _require_name(self.name)
        zone_info(self.timezone)
        _require_local_time("start", self.start)
        _require_local_time("end", self.end)


@dataclass(frozen=True, slots=True)
class OpenDefinition:
    """一個固定時刻的開盤價，例如紐約午夜（Midnight Open）。以當地時間定義。"""

    name: str
    timezone: str
    time: time

    def __post_init__(self) -> None:
        _require_name(self.name)
        zone_info(self.timezone)
        _require_local_time("time", self.time)


_NEW_YORK = "America/New_York"

DEFAULT_SESSIONS: tuple[SessionDefinition, ...] = (
    SessionDefinition("asia", _NEW_YORK, time(20, 0), time(0, 0)),
    SessionDefinition("london", _NEW_YORK, time(2, 0), time(5, 0)),
    SessionDefinition("new_york_am", _NEW_YORK, time(8, 30), time(11, 0)),
    SessionDefinition("new_york_pm", _NEW_YORK, time(13, 30), time(16, 0)),
    SessionDefinition("london_killzone", _NEW_YORK, time(2, 0), time(5, 0), "killzone"),
    SessionDefinition("new_york_killzone", _NEW_YORK, time(7, 0), time(10, 0), "killzone"),
    SessionDefinition("silver_bullet_london", _NEW_YORK, time(3, 0), time(4, 0), "macro"),
    SessionDefinition("silver_bullet_am", _NEW_YORK, time(10, 0), time(11, 0), "macro"),
    SessionDefinition("silver_bullet_pm", _NEW_YORK, time(14, 0), time(15, 0), "macro"),
)


DEFAULT_OPENS: tuple[OpenDefinition, ...] = (
    OpenDefinition("midnight_open", _NEW_YORK, time(0, 0)),
    OpenDefinition("daily_open", "UTC", time(0, 0)),
)


@dataclass(frozen=True, slots=True)
class SessionConfig:
    sessions: tuple[SessionDefinition, ...] = DEFAULT_SESSIONS
    opens: tuple[OpenDefinition, ...] = DEFAULT_OPENS

    def __post_init__(self) -> None:
        _require(len(self.sessions) <= MAX_SESSIONS, f"時段最多 {MAX_SESSIONS} 個")
        _require(len(self.opens) <= MAX_OPENS, f"開盤價最多 {MAX_OPENS} 個")
        names = [session.name for session in self.sessions]
        _require(len(names) == len(set(names)), "時段名稱不可重複")
        open_names = [definition.name for definition in self.opens]
        _require(len(open_names) == len(set(open_names)), "開盤價名稱不可重複")


@dataclass(frozen=True, slots=True)
class SmcConfig:
    swing: SwingConfig = field(default_factory=SwingConfig)
    structure: StructureConfig = field(default_factory=StructureConfig)
    displacement: DisplacementConfig = field(default_factory=DisplacementConfig)
    fvg: FvgConfig = field(default_factory=FvgConfig)
    order_block: OrderBlockConfig = field(default_factory=OrderBlockConfig)
    liquidity: LiquidityConfig = field(default_factory=LiquidityConfig)
    premium_discount: PremiumDiscountConfig = field(default_factory=PremiumDiscountConfig)
    session: SessionConfig = field(default_factory=SessionConfig)
    history_size: int = 500
    """引擎保留最近幾根 K 線供回溯（例如尋找 Order Block）。"""

    def __post_init__(self) -> None:
        _require(self.history_size >= 50, "history_size 必須 >= 50")
        _require_at_most(MAX_HISTORY_SIZE, history_size=self.history_size)

    def to_dict(self) -> dict[str, Any]:
        """可序列化成 JSON 的完整設定（含規則版本）。"""
        return {"rule_version": RULE_VERSION, **_jsonable(asdict(self))}

    def fingerprint(self) -> str:
        """規則版本與全部參數的雜湊；用來標示「這份結果是用哪一套定義算出來的」。"""
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, float):
        return value + 0.0  # -0.0 與 0.0 是同一個值，存進 JSONB 再讀回來也會變成 0.0
    return value
