"""回測的設定（spec）：一份設定加上同一批市場資料，就會得到同一份回測結果。

設定記下所有會影響結果的東西：商品與時間範圍、每一份 Setup 定義的完整內容與規則設定、
撮合的方式與交易成本、部位管理、帳戶與部位大小、風險限制、決策規則，以及要比較的模型。

商品、時間範圍、Setup 定義與規則設定的檢查沿用資料集配方的那一套（同樣的輸入，同樣的規則），
所以回測與資料集對「哪些 Setup 會被偵測到」的認定完全一致。設定不可變；建立時就完成所有檢查。
"""

import hashlib
import json
import math
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, get_args

from app.core.timeframes import Timeframe
from app.modules.datasets.recipe import DEFAULT_WARMUP_DAYS, DatasetRecipe
from app.modules.datasets.regime import RegimeConfig
from app.modules.decision.engine import DecisionRules
from app.modules.decision.modes import DecisionMode
from app.modules.features.extractor import FEATURE_VERSION
from app.modules.labels.types import FillRule
from app.modules.risk_management.limits import RiskLimits
from app.modules.risk_management.sizing import SizingConfig
from app.modules.setups.definition import SETUP_VERSION, SetupDefinition
from app.modules.smc.config import RULE_VERSION, SmcConfig

BACKTEST_VERSION = "1.1.0"
"""回測引擎（撮合、成本、部位管理、績效指標）的版本。規則有任何改變都要更新，
舊版本算出來的結果才不會與新版本的混在一起比較。"""

MAX_COST_PCT = 5.0
MAX_HOLDING_BARS = 10_000
MAX_R_MULTIPLE = 100.0
MAX_PARTIAL_TARGETS = 4
MAX_AI_FILTERS = 4
MAX_LLM_REVIEWS = 4
MAX_INITIAL_EQUITY = 1e12
MAX_LEVERAGE = 125.0
FINGERPRINT_LENGTH = 16
MIN_TRADES_FOR_STATISTICS = 30
"""少於這個筆數，勝率、平均 R 這些統計量只能當作參考（績效報告與 API 的摘要共用）。"""
_FRACTION_TOLERANCE = 1e-9


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _in_range(value: float, low: float, high: float) -> bool:
    return math.isfinite(value) and low <= value <= high


class EntryOrderType(StrEnum):
    LIMIT = "limit"
    """在 Setup 的進場價掛限價單，等價格回來（與資料集標籤的假設相同）。"""
    MARKET = "market"
    """Setup 成立之後的下一根 K 線開盤以市價進場。"""
    STOP = "stop"
    """在現價往交易方向 `stop_entry_offset_r` 個 R 的位置掛觸價單，價格繼續走才進場。"""


@dataclass(frozen=True, slots=True)
class ExecutionConfig:
    """撮合與交易成本。"""

    timeframe: Timeframe = Timeframe.M5
    """用哪個時間框架的 K 線撮合（判斷成交、停損、停利）。越小，同一根 K 線內的先後越不需要假設。"""
    entry_order: EntryOrderType = EntryOrderType.LIMIT
    stop_entry_offset_r: float = 0.25
    fill_rule: FillRule = "through"
    """限價單（進場與停利）怎樣才算成交：`through` 要越過，`touch` 碰到就算。
    停損是觸價單，碰到就出場。"""
    maker_fee_pct: float = 0.02
    """掛單成交的手續費（占成交金額的 %）。"""
    taker_fee_pct: float = 0.05
    """吃單成交的手續費：市價單、觸價單、停損、到期出場。"""
    slippage_pct: float = 0.02
    """吃單成交時，成交價比觸發價差多少 %（一律往不利的方向）。"""
    spread_pct: float = 0.01
    """買賣價差占價格的 %。吃單成交再多付一半的價差。"""
    max_participation_pct: float | None = None
    """進場單在一根 K 線裡最多成交那一根成交量的幾 %，超過的部分取消；`None` 代表不限制
    （假設掛多少成交多少）。"""
    max_holding_bars: int = 96
    """成交之後最多持有幾根 K 線（以 Setup 所在的時間框架計算），到期以收盤價出場。"""
    apply_funding: bool = True
    """持倉跨過資金費率的結算時間時，依當時的費率收付。沒有費率資料的期間不會計入。"""

    def __post_init__(self) -> None:
        _require(
            self.fill_rule in get_args(FillRule),
            f"fill_rule 必須是 touch 或 through（收到 {self.fill_rule!r}）",
        )
        for name in ("maker_fee_pct", "taker_fee_pct", "slippage_pct", "spread_pct"):
            _require(
                _in_range(getattr(self, name), 0.0, MAX_COST_PCT),
                f"{name} 必須介於 0 與 {MAX_COST_PCT:g}",
            )
        _require(
            _in_range(self.stop_entry_offset_r, 0.0, MAX_R_MULTIPLE)
            and self.stop_entry_offset_r > 0,
            f"stop_entry_offset_r 必須大於 0 而且不超過 {MAX_R_MULTIPLE:g}",
        )
        share = self.max_participation_pct
        _require(
            share is None or (_in_range(share, 0.0, 100.0) and share > 0),
            "max_participation_pct 必須大於 0 而且不超過 100（或設成 null 不限制）",
        )
        _require(
            1 <= self.max_holding_bars <= MAX_HOLDING_BARS,
            f"max_holding_bars 必須介於 1 與 {MAX_HOLDING_BARS}",
        )

    @property
    def taker_slip(self) -> float:
        """吃單成交的價格比觸發價差多少（比例）：滑價加上一半的價差。"""
        return (self.slippage_pct + self.spread_pct / 2.0) / 100.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "timeframe": self.timeframe.value,
            "entry_order": self.entry_order.value,
            "stop_entry_offset_r": self.stop_entry_offset_r,
            "fill_rule": self.fill_rule,
            "maker_fee_pct": self.maker_fee_pct,
            "taker_fee_pct": self.taker_fee_pct,
            "slippage_pct": self.slippage_pct,
            "spread_pct": self.spread_pct,
            "max_participation_pct": self.max_participation_pct,
            "max_holding_bars": self.max_holding_bars,
            "apply_funding": self.apply_funding,
        }


@dataclass(frozen=True, slots=True)
class PartialTarget:
    """分批停利：價格到「進場價 + `r_multiple` × R」時，出場最初部位的 `fraction`。"""

    r_multiple: float
    fraction: float


@dataclass(frozen=True, slots=True)
class BreakEven:
    """保本：價格曾經到「進場價 + `trigger_r` × R」之後，停損移到「進場價 + `offset_r` × R」。"""

    trigger_r: float
    offset_r: float = 0.0


@dataclass(frozen=True, slots=True)
class TrailingStop:
    """移動停損：價格曾經到「進場價 + `activation_r` × R」之後，
    停損跟在最有利的價格後面 `distance_r` × R。"""

    activation_r: float
    distance_r: float


@dataclass(frozen=True, slots=True)
class ManagementConfig:
    """成交之後的部位管理。停損只會往有利的方向移動，而且新的停損從下一根 K 線才生效。"""

    partial_targets: tuple[PartialTarget, ...] = ()
    """分批停利，由近到遠。比例合計必須小於 1：剩下的在 Setup 的停利全部出場。"""
    break_even: BreakEven | None = None
    trailing_stop: TrailingStop | None = None

    def __post_init__(self) -> None:
        targets = tuple(self.partial_targets)
        _require(
            len(targets) <= MAX_PARTIAL_TARGETS,
            f"partial_targets 最多 {MAX_PARTIAL_TARGETS} 個",
        )
        previous = 0.0
        for target in targets:
            _require(
                _in_range(target.r_multiple, 0.0, MAX_R_MULTIPLE) and target.r_multiple > previous,
                "partial_targets 的 r_multiple 必須大於 0、由小到大排列，"
                f"而且不超過 {MAX_R_MULTIPLE:g}",
            )
            _require(
                _in_range(target.fraction, 0.0, 1.0) and target.fraction > 0,
                "partial_targets 的 fraction 必須大於 0 而且小於 1",
            )
            previous = target.r_multiple
        _require(
            sum(target.fraction for target in targets) < 1.0 - _FRACTION_TOLERANCE,
            "partial_targets 的 fraction 合計必須小於 1（剩下的在 Setup 的停利出場）",
        )
        if self.break_even is not None:
            rule = self.break_even
            _require(
                _in_range(rule.trigger_r, 0.0, MAX_R_MULTIPLE) and rule.trigger_r > 0,
                f"break_even.trigger_r 必須大於 0 而且不超過 {MAX_R_MULTIPLE:g}",
            )
            _require(
                math.isfinite(rule.offset_r) and 0 <= rule.offset_r < rule.trigger_r,
                "break_even.offset_r 必須 >= 0 而且小於 trigger_r",
            )
        if self.trailing_stop is not None:
            trail = self.trailing_stop
            _require(
                _in_range(trail.activation_r, 0.0, MAX_R_MULTIPLE),
                f"trailing_stop.activation_r 必須介於 0 與 {MAX_R_MULTIPLE:g}",
            )
            _require(
                _in_range(trail.distance_r, 0.0, MAX_R_MULTIPLE) and trail.distance_r > 0,
                f"trailing_stop.distance_r 必須大於 0 而且不超過 {MAX_R_MULTIPLE:g}",
            )
        object.__setattr__(self, "partial_targets", targets)

    def to_dict(self) -> dict[str, Any]:
        rule, trail = self.break_even, self.trailing_stop
        return {
            "partial_targets": [
                {"r_multiple": target.r_multiple, "fraction": target.fraction}
                for target in self.partial_targets
            ],
            "break_even": (
                None if rule is None else {"trigger_r": rule.trigger_r, "offset_r": rule.offset_r}
            ),
            "trailing_stop": (
                None
                if trail is None
                else {"activation_r": trail.activation_r, "distance_r": trail.distance_r}
            ),
        }


@dataclass(frozen=True, slots=True)
class AccountConfig:
    initial_equity: float = 10_000.0
    """起始資金（報價幣）。"""
    leverage: float = 3.0
    """每一筆使用的槓桿：部位占用的保證金是名目價值 ÷ 槓桿。"""
    sizing: SizingConfig = field(default_factory=SizingConfig)

    def __post_init__(self) -> None:
        _require(
            _in_range(self.initial_equity, 0.0, MAX_INITIAL_EQUITY) and self.initial_equity > 0,
            f"initial_equity 必須大於 0 而且不超過 {MAX_INITIAL_EQUITY:g}",
        )
        _require(
            _in_range(self.leverage, 0.0, MAX_LEVERAGE) and self.leverage > 0,
            f"leverage 必須大於 0 而且不超過 {MAX_LEVERAGE:g}",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "initial_equity": self.initial_equity,
            "leverage": self.leverage,
            "sizing": self.sizing.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class AiFilter:
    """用一個已登錄的模型過濾 Setup：分數低於門檻的不交易。
    每一個過濾都與「不過濾」的同一個策略比較。"""

    model_id: str
    threshold: float
    """分類模型：校準後的停利機率下限（0 到 1）；迴歸模型：預測的淨損益（R）下限。"""

    def __post_init__(self) -> None:
        parsed = _uuid(self.model_id)
        _require(parsed is not None, "ai_filters 的 model_id 必須是模型的 UUID")
        _require(
            isinstance(self.threshold, int | float)
            and not isinstance(self.threshold, bool)
            and _in_range(self.threshold, -MAX_R_MULTIPLE, MAX_R_MULTIPLE),
            f"ai_filters 的 threshold 必須介於 {-MAX_R_MULTIPLE:g} 與 {MAX_R_MULTIPLE:g}",
        )
        object.__setattr__(self, "model_id", str(parsed))

    def to_dict(self) -> dict[str, Any]:
        return {"model_id": self.model_id, "threshold": self.threshold}


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(value) if isinstance(value, str) else None
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class LlmReview:
    """用一份預先錄好的 Agent 審查過濾 Setup：沒有審查通過的不交易。

    每一份都與「不過濾」的同一個策略比較。"""

    review_set_id: str

    def __post_init__(self) -> None:
        parsed = _uuid(self.review_set_id)
        _require(parsed is not None, "llm_reviews 的 review_set_id 必須是審查的 UUID")
        object.__setattr__(self, "review_set_id", str(parsed))

    def to_dict(self) -> dict[str, Any]:
        return {"review_set_id": self.review_set_id}


def current_versions() -> dict[str, str]:
    """所有會影響回測結果的版本。"""
    return {
        "rule": RULE_VERSION,
        "setup": SETUP_VERSION,
        "feature": FEATURE_VERSION,
        "backtest": BACKTEST_VERSION,
    }


@dataclass(frozen=True, slots=True)
class BacktestSpec:
    exchange: str
    symbols: tuple[str, ...]
    start: datetime
    """只交易成立時間落在 [start, end) 的 Setup；`end` 時還沒出場的部位以當時的價格強制平倉。"""
    end: datetime
    definitions: tuple[SetupDefinition, ...]
    smc_configs: Mapping[Timeframe, SmcConfig] = field(default_factory=dict)
    warmup_days: int = DEFAULT_WARMUP_DAYS
    """`start` 之前多讀幾天的 K 線，讓結構、區域、流動性在 `start` 時已經就緒。這段期間不交易。"""
    regime: RegimeConfig = field(default_factory=RegimeConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    management: ManagementConfig = field(default_factory=ManagementConfig)
    account: AccountConfig = field(default_factory=AccountConfig)
    risk: RiskLimits = field(default_factory=RiskLimits)
    decision: DecisionRules = field(default_factory=DecisionRules)
    ai_filters: tuple[AiFilter, ...] = ()
    llm_reviews: tuple[LlmReview, ...] = ()

    def __post_init__(self) -> None:
        # 商品、範圍、定義、規則設定與時段篩選的檢查與正規化，沿用資料集配方的那一套
        scope = DatasetRecipe(
            exchange=self.exchange,
            symbols=self.symbols,
            start=self.start,
            end=self.end,
            definitions=self.definitions,
            smc_configs=self.smc_configs,
            warmup_days=self.warmup_days,
            regime=self.regime,
            filters=self.decision.filters,
        )
        for name in ("symbols", "start", "end", "definitions", "smc_configs"):
            object.__setattr__(self, name, getattr(scope, name))
        smallest = min(scope.trigger_timeframes, key=lambda timeframe: timeframe.seconds)
        _require(
            self.execution.timeframe.seconds <= smallest.seconds,
            f"execution.timeframe（{self.execution.timeframe.value}）不可以大於 Setup 所在的"
            f"最小時間框架（{smallest.value}）：撮合用的 K 線必須至少與 Setup 一樣細",
        )
        _require(
            self.account.leverage <= self.risk.max_leverage,
            f"account.leverage（{self.account.leverage:g}）超過 risk.max_leverage"
            f"（{self.risk.max_leverage:g}）",
        )
        filters = tuple(self.ai_filters)
        _require(len(filters) <= MAX_AI_FILTERS, f"ai_filters 最多 {MAX_AI_FILTERS} 個")
        models = [item.model_id for item in filters]
        _require(len(models) == len(set(models)), "ai_filters 的 model_id 不可重複")
        object.__setattr__(self, "ai_filters", filters)
        reviews = tuple(self.llm_reviews)
        _require(len(reviews) <= MAX_LLM_REVIEWS, f"llm_reviews 最多 {MAX_LLM_REVIEWS} 個")
        _require(len(reviews) == len(set(reviews)), "llm_reviews 的 review_set_id 不可重複")
        object.__setattr__(self, "llm_reviews", reviews)

    @property
    def compared_modes(self) -> tuple[DecisionMode, ...]:
        """除了純規則的基準之外，這份設定還會比較哪些決策模式。"""
        found = (
            (DecisionMode.ML_ASSISTED, self.ai_filters),
            (DecisionMode.LLM_HYBRID, self.llm_reviews),
        )
        return tuple(mode for mode, items in found if items)

    @property
    def trigger_timeframes(self) -> tuple[Timeframe, ...]:
        """Setup 成立所在的時間框架。"""
        return tuple(
            sorted({item.timeframe for item in self.definitions}, key=lambda item: item.seconds)
        )

    @property
    def engine_timeframes(self) -> tuple[Timeframe, ...]:
        """規則引擎會處理的時間框架：偵測用的加上 HTF Bias 用的。"""
        return tuple(self.smc_configs)

    @property
    def data_timeframes(self) -> tuple[Timeframe, ...]:
        """回測需要讀取 K 線的時間框架：規則引擎、市場狀態，以及撮合。"""
        needed = {*self.engine_timeframes, self.regime.timeframe, self.execution.timeframe}
        return tuple(sorted(needed, key=lambda timeframe: timeframe.seconds))

    @property
    def warmup_start(self) -> datetime:
        return self.start - timedelta(days=self.warmup_days)

    def to_dict(self) -> dict[str, Any]:
        """可以存成 JSON 的完整設定；`spec_from_dict` 可以把它還原成同一份設定。

        `llm_reviews` 只有用到時才輸出：沒有用到 LLM 的設定，內容與識別碼必須與加入這個功能
        之前完全相同，既有的回測與模擬帳戶才能繼續使用。
        """
        reviews = [item.to_dict() for item in self.llm_reviews]
        return {
            "versions": current_versions(),
            "exchange": self.exchange,
            "symbols": list(self.symbols),
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "warmup_days": self.warmup_days,
            "definitions": [definition.to_dict() for definition in self.definitions],
            "smc_configs": {
                timeframe.value: config.to_dict() for timeframe, config in self.smc_configs.items()
            },
            "regime": self.regime.to_dict(),
            "execution": self.execution.to_dict(),
            "management": self.management.to_dict(),
            "account": self.account.to_dict(),
            "risk": self.risk.to_dict(),
            "decision": self.decision.to_dict(),
            "ai_filters": [item.to_dict() for item in self.ai_filters],
            **({"llm_reviews": reviews} if reviews else {}),
        }

    def fingerprint(self) -> str:
        """設定（含各模組版本）的雜湊：兩次回測的識別碼相同，代表設定完全相同。"""
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()[:FINGERPRINT_LENGTH]
