"""Setup 定義：一個交易模型「在什麼條件下成立、怎麼進場、停損與停利放在哪裡」。

定義全部來自設定檔（`definitions/*.json`）或呼叫端傳入的 JSON，程式裡沒有寫死的門檻。
條件分成三種角色，分開判斷，不合併成一個總分：

- **必要條件**（`required`）：全部成立才是有效的 Setup；有任何一項不成立 → `rejected`。
- **加分條件**（`optional`）：成立與否都會記錄下來（之後可當作特徵），但不影響 Setup 是否有效。
- **排除條件**（`exclusions`）：有任何一項成立 → `excluded`，即使必要條件全部成立。

每個模型還有「核心型態」（例如 Sweep → MSS → FVG 這個順序本身），那是模型的定義，
不在這裡列出；核心型態不完整時，模型根本不會提出候選。
"""

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Literal

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection

# Setup 模型的實作有任何會改變輸出的修改時，必須遞增這個版本號。
SETUP_VERSION = "1.0.0"

TargetMode = Literal["risk_multiple", "liquidity", "structure"]
OppositeBreak = Literal["none", "choch", "mss"]

# 每個模型都可以使用的條件；模型專屬的條件由各模型自己宣告
GENERIC_CONDITIONS = frozenset(
    {
        "htf_bias_aligned",
        "htf_bias_opposed",
        "favourable_price_zone",
        "in_session",
        "risk_reward_ok",
        "stop_too_wide",
        "stop_too_tight",
        "entry_already_passed",
    }
)

MAX_NAME_LENGTH = 64
MAX_CONDITIONS = 32
MAX_SESSION_NAMES = 20
MAX_BIAS_TIMEFRAMES = 4
MAX_SETUP_AGE_BARS = 10_000
MAX_RISK_MULTIPLE = 100.0
MAX_BUFFER_ATR = 100.0
MAX_BUFFER_PCT = 50.0
_NAME = re.compile(rf"[A-Za-z0-9_-]{{1,{MAX_NAME_LENGTH}}}")
_VERSION = re.compile(r"[A-Za-z0-9._-]{1,32}")
_BOTH_DIRECTIONS = (TradeDirection.LONG, TradeDirection.SHORT)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _require_finite(rule: object) -> None:
    for item in fields(rule):  # type: ignore[arg-type]
        value = getattr(rule, item.name)
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{item.name} 必須是有限的數值")


def _require_unique(name: str, values: tuple[Any, ...]) -> None:
    _require(len(values) == len(set(values)), f"{name} 不可重複")


@dataclass(frozen=True, slots=True)
class EntryRule:
    """進場方式：在進場區域內掛限價單。"""

    level: float = 0.5
    """限價單在進場區域內的位置：0 = 價格最先碰到的那一側（近端），0.5 = 中點，
    1 = 另一側（遠端）。"""

    def __post_init__(self) -> None:
        _require_finite(self)
        _require(0 <= self.level <= 1, "entry.level 必須介於 0 與 1")


@dataclass(frozen=True, slots=True)
class StopLossRule:
    """停損：放在模型指定的結構價位之外，再加上緩衝。"""

    buffer_atr: float = 0.1
    """緩衝是 ATR 的幾倍。ATR 還沒有資料時無法計算，那時不會產生 Setup。"""
    buffer_pct: float = 0.0
    """緩衝是結構價位的百分之幾。"""

    def __post_init__(self) -> None:
        _require_finite(self)
        _require(self.buffer_atr >= 0 and self.buffer_pct >= 0, "停損的 buffer 不可為負")
        _require(self.buffer_atr <= MAX_BUFFER_ATR, f"buffer_atr 不可超過 {MAX_BUFFER_ATR:g}")
        _require(self.buffer_pct <= MAX_BUFFER_PCT, f"buffer_pct 不可超過 {MAX_BUFFER_PCT:g}")


@dataclass(frozen=True, slots=True)
class TakeProfitRule:
    mode: TargetMode = "risk_multiple"
    """`risk_multiple`：固定的風險倍數。
    `liquidity`：進場價之外最近的、尚未被取走的對向流動性價位。
    `structure`：模型提供的結構目標（例如 OTE 的區間端點）；不是每個模型都有。
    後兩種找不到目標時，退回 `risk_multiple`，並在 Setup 的依據裡註明。
    """
    risk_multiple: float = 2.0

    def __post_init__(self) -> None:
        _require_finite(self)
        _require(
            0 < self.risk_multiple <= MAX_RISK_MULTIPLE,
            f"risk_multiple 必須 > 0 且不超過 {MAX_RISK_MULTIPLE:g}",
        )


@dataclass(frozen=True, slots=True)
class InvalidationRule:
    """Setup 成立之後、成交之前，什麼情況會讓它失效（超過 `max_age_bars` 一定失效）。"""

    opposite_break: OppositeBreak = "mss"
    """同一個時間框架出現反方向的結構突破就失效：`mss`、`choch`（含 MSS），或 `none` 不檢查。"""


@dataclass(frozen=True, slots=True)
class SetupDefinition:
    name: str
    """這份定義的唯一名稱。同一個模型可以有多份定義（不同時間框架或參數）。"""
    model: str
    version: str
    """這份定義自己的版本，由維護定義的人管理。"""
    timeframe: Timeframe
    """偵測型態、掛單與判斷成交所用的時間框架。"""
    description: str = ""
    bias_timeframes: tuple[Timeframe, ...] = ()
    """HTF Bias：這些時間框架的外部結構趨勢全部一致，才算有方向。"""
    directions: tuple[TradeDirection, ...] = _BOTH_DIRECTIONS
    sessions: tuple[str, ...] = ()
    """`in_session` 條件所指的交易時段：Setup 成立時，其中任何一個正在進行就算成立。"""
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    exclusions: tuple[str, ...] = ()
    entry: EntryRule = field(default_factory=EntryRule)
    stop_loss: StopLossRule = field(default_factory=StopLossRule)
    take_profit: TakeProfitRule = field(default_factory=TakeProfitRule)
    invalidation: InvalidationRule = field(default_factory=InvalidationRule)
    min_risk_reward: float = 1.0
    """`risk_reward_ok` 條件的門檻：報酬風險比至少要多少。"""
    max_risk_atr: float | None = None
    """`stop_too_wide` 條件的門檻：停損距離超過 ATR 的幾倍。"""
    min_risk_atr: float | None = None
    """`stop_too_tight` 條件的門檻：停損距離不到 ATR 的幾倍。"""
    max_age_bars: int = 20
    """Setup 成立之後最多等幾根 K 線成交；超過就失效。"""
    params: dict[str, Any] = field(default_factory=dict)
    """模型專屬的參數（例如回溯幾根 K 線、使用哪些時間窗）。"""

    def __post_init__(self) -> None:
        _require_finite(self)
        self._check_identity()
        self._check_scope()
        self._check_conditions()
        self._check_thresholds()

    @property
    def all_conditions(self) -> tuple[str, ...]:
        return (*self.required, *self.optional, *self.exclusions)

    def _check_identity(self) -> None:
        for label, value in (("name", self.name), ("model", self.model)):
            _require(
                isinstance(value, str) and _NAME.fullmatch(value) is not None,
                f"{label}（名稱）只能使用英數字、底線與連字號，長度 1 到 {MAX_NAME_LENGTH}",
            )
        _require(
            isinstance(self.version, str) and _VERSION.fullmatch(self.version) is not None,
            "version 只能使用英數字、點、底線與連字號，長度 1 到 32",
        )

    def _check_scope(self) -> None:
        _require(len(self.directions) > 0, "directions 不可為空")
        _require_unique("directions", self.directions)
        _require_unique("bias_timeframes", self.bias_timeframes)
        _require_unique("sessions", self.sessions)
        _require(
            len(self.bias_timeframes) <= MAX_BIAS_TIMEFRAMES,
            f"bias_timeframes 最多 {MAX_BIAS_TIMEFRAMES} 個",
        )
        _require(len(self.sessions) <= MAX_SESSION_NAMES, f"sessions 最多 {MAX_SESSION_NAMES} 個")
        for timeframe in self.bias_timeframes:
            _require(
                timeframe.seconds >= self.timeframe.seconds,
                f"bias_timeframes 的 {timeframe.value} 不可小於 timeframe {self.timeframe.value}",
            )

    def _check_conditions(self) -> None:
        names = self.all_conditions
        _require(len(names) <= MAX_CONDITIONS, f"條件最多 {MAX_CONDITIONS} 個")
        for name in names:
            _require(
                isinstance(name, str) and _NAME.fullmatch(name) is not None,
                "條件名稱只能使用英數字、底線與連字號",
            )
        duplicated = sorted({name for name in names if names.count(name) > 1})
        _require(
            not duplicated,
            f"條件 {', '.join(duplicated)} 不可同時出現在必要 / 加分 / 排除條件中",
        )
        self._check_pairing("in_session", "sessions", len(self.sessions) > 0)
        self._check_pairing("stop_too_wide", "max_risk_atr", self.max_risk_atr is not None)
        self._check_pairing("stop_too_tight", "min_risk_atr", self.min_risk_atr is not None)
        uses_bias = any(name.startswith("htf_bias_") for name in names)
        _require(
            not uses_bias or len(self.bias_timeframes) > 0,
            "使用 HTF Bias 條件時必須設定 bias_timeframes",
        )

    def _check_pairing(self, condition: str, setting: str, is_set: bool) -> None:
        """條件與它的參數必須一起出現：缺任何一邊，設定都不會有作用。"""
        is_used = condition in self.all_conditions
        _require(not is_used or is_set, f"使用條件 {condition} 時必須設定 {setting}")
        _require(
            not is_set or is_used,
            f"設定了 {setting}，但沒有任何條件使用它：請把 {condition} 放進必要、加分或排除條件",
        )

    def _check_thresholds(self) -> None:
        _require(
            0 <= self.min_risk_reward <= MAX_RISK_MULTIPLE,
            f"min_risk_reward 必須介於 0 與 {MAX_RISK_MULTIPLE:g}",
        )
        is_fixed_multiple = self.take_profit.mode == "risk_multiple"
        _require(
            not (is_fixed_multiple and "risk_reward_ok" in self.required)
            or self.min_risk_reward <= self.take_profit.risk_multiple,
            "停利是固定的風險倍數時，必要條件 risk_reward_ok 的門檻 min_risk_reward "
            "不可大於 take_profit.risk_multiple：否則永遠不會有有效的 Setup",
        )
        _require(
            1 <= self.max_age_bars <= MAX_SETUP_AGE_BARS,
            f"max_age_bars 必須介於 1 與 {MAX_SETUP_AGE_BARS}",
        )
        for label, value in (
            ("max_risk_atr", self.max_risk_atr),
            ("min_risk_atr", self.min_risk_atr),
        ):
            _require(
                value is None or 0 < value <= MAX_BUFFER_ATR,
                f"{label} 必須 > 0 且不超過 {MAX_BUFFER_ATR:g}",
            )
        if self.max_risk_atr is not None and self.min_risk_atr is not None:
            _require(self.min_risk_atr < self.max_risk_atr, "min_risk_atr 必須小於 max_risk_atr")

    def to_dict(self) -> dict[str, Any]:
        """可序列化成 JSON 的完整定義（含 Setup 模型的程式版本）。"""
        return {"setup_version": SETUP_VERSION, **_jsonable(asdict(self))}

    def fingerprint(self) -> str:
        """程式版本與全部參數的雜湊：標示「這些 Setup 是用哪一份定義找出來的」。"""
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, Timeframe | TradeDirection):
        return value.value
    if isinstance(value, float):
        return value + 0.0  # -0.0 與 0.0 是同一個值
    return value
