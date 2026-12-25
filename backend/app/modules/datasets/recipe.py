"""資料集的建置配方（recipe）：一份配方加上同一批市場資料，就會得到同一個資料集。

配方記下所有會影響結果的東西：商品與時間範圍、每一份 Setup 定義的完整內容、每個時間框架的
規則設定、標籤與切分的參數、市場狀態的分類方式、樣本的篩選條件，以及當時各個模組的版本。
內建的 Setup 定義在這裡展開成完整內容再儲存，之後內建設定檔改了，舊資料集的配方也不會跟著變。

配方不可變；建立時就完成所有檢查，所以拿得到配方就代表它可以拿來建置。
"""

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Any

from app.core.timeframes import (
    UNSUPPORTED_TIME_MESSAGE,
    Timeframe,
    ensure_utc,
    is_supported_time,
)
from app.core.trading import TradeDirection
from app.modules.datasets.builder import LabelSettings
from app.modules.datasets.regime import Regime, RegimeConfig, TrendRegime, VolatilityRegime
from app.modules.datasets.splits import WalkForwardMode
from app.modules.features.extractor import FEATURE_VERSION
from app.modules.labels.types import LABEL_VERSION
from app.modules.setups.definition import SETUP_VERSION, SetupDefinition
from app.modules.setups.engine import SetupEngine, required_timeframes
from app.modules.smc.config import RULE_VERSION, SmcConfig

DATASET_VERSION = "1.0.0"
"""資料集組裝方式（篩選、切分、權重、品質檢查）的版本。"""

MAX_SYMBOLS = 10
MAX_DEFINITIONS = 12
MAX_WARMUP_DAYS = 730
MAX_RANGE_DAYS = 3660
MAX_EMBARGO_HOURS = 24 * 30
MAX_FOLDS = 20
DEFAULT_WARMUP_DAYS = 90
FINGERPRINT_LENGTH = 16
_SHARE_TOLERANCE = 1e-9
# 每一段至少要佔這麼多：再小的比例切出來的那一段沒有統計意義，多半是打錯
MIN_SPLIT_SHARE = 0.01
_EXCHANGE = re.compile(r"[a-z0-9_-]{1,32}")
_SYMBOL = re.compile(r"[A-Za-z0-9._-]{1,64}")
_SESSION = re.compile(r"[A-Za-z0-9_-]{1,64}")


def current_versions() -> dict[str, str]:
    """所有會影響資料集內容的版本。任何一個改變，同一份配方就可能得到不同的結果。"""
    return {
        "rule": RULE_VERSION,
        "setup": SETUP_VERSION,
        "feature": FEATURE_VERSION,
        "label": LABEL_VERSION,
        "dataset": DATASET_VERSION,
    }


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _by_size(timeframes: set[Timeframe]) -> tuple[Timeframe, ...]:
    return tuple(sorted(timeframes, key=lambda timeframe: timeframe.seconds))


@dataclass(frozen=True, slots=True)
class SplitSettings:
    """訓練 / 驗證 / 測試依時間先後切開（絕不隨機洗牌），見 `splits.py`。"""

    train: float = 0.7
    validation: float = 0.15
    test: float = 0.15
    embargo_hours: float = 24.0
    """相鄰兩段之間至少隔開多久：較早那一段的標籤結果必須比下一段的起點早這麼多。"""
    walk_forward_folds: int = 0
    """Walk-forward 的折數；0 代表不做。每一折的測試區塊大小相同、互不重疊。"""
    walk_forward_min_train: float = 0.5
    """Walk-forward 第一折之前，至少保留多少比例的樣本當訓練集。"""
    walk_forward_mode: WalkForwardMode = "expanding"

    def __post_init__(self) -> None:
        shares = (self.train, self.validation, self.test)
        _require(all(math.isfinite(share) for share in shares), "切分比例必須是有限的數值")
        _require(
            self.train >= MIN_SPLIT_SHARE and self.test >= MIN_SPLIT_SHARE,
            f"train 與 test 的比例至少要 {MIN_SPLIT_SHARE:g}",
        )
        _require(
            self.validation == 0 or self.validation >= MIN_SPLIT_SHARE,
            f"validation 的比例必須是 0（不切驗證集）或至少 {MIN_SPLIT_SHARE:g}",
        )
        _require(
            abs(sum(shares) - 1.0) <= _SHARE_TOLERANCE, "train、validation、test 的總和必須是 1"
        )
        _require(
            math.isfinite(self.embargo_hours) and 0 <= self.embargo_hours <= MAX_EMBARGO_HOURS,
            f"embargo_hours 必須介於 0 與 {MAX_EMBARGO_HOURS}",
        )
        _require(
            0 <= self.walk_forward_folds <= MAX_FOLDS,
            f"walk_forward_folds 必須介於 0 與 {MAX_FOLDS}",
        )
        _require(
            math.isfinite(self.walk_forward_min_train) and 0 < self.walk_forward_min_train < 1,
            "walk_forward_min_train 必須介於 0 與 1（不含）",
        )

    @property
    def embargo(self) -> timedelta:
        return timedelta(hours=self.embargo_hours)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class SampleFilters:
    """哪些 Setup 要收進資料集。每一項留空代表不限制；全部都是 Setup 成立當下就知道的事。"""

    directions: tuple[TradeDirection, ...] = ()
    sessions: tuple[str, ...] = ()
    """成立時正在進行的時段，符合其中一個就算。"""
    trends: tuple[TrendRegime, ...] = ()
    volatilities: tuple[VolatilityRegime, ...] = ()

    def __post_init__(self) -> None:
        names = ("directions", "sessions", "trends", "volatilities")
        for name in names:
            values = getattr(self, name)
            _require(len(values) == len(set(values)), f"{name} 不可重複")
        for session in self.sessions:
            _require(
                isinstance(session, str) and _SESSION.fullmatch(session) is not None,
                "sessions 必須是時段名稱（英數字、底線、連字號）",
            )
        for name in names:
            # 篩選條件是集合：固定順序，同樣的條件才會得到同一個配方識別碼
            object.__setattr__(self, name, tuple(sorted(getattr(self, name))))

    def accepts(self, direction: TradeDirection, sessions: tuple[str, ...], regime: Regime) -> bool:
        """市場狀態未知的 Setup 不會通過該項篩選（不知道就不能說它符合）。"""
        if self.directions and direction not in self.directions:
            return False
        if self.sessions and not set(self.sessions) & set(sessions):
            return False
        if self.trends and regime.trend not in self.trends:
            return False
        return not self.volatilities or regime.volatility in self.volatilities

    def to_dict(self) -> dict[str, Any]:
        return {
            "directions": [direction.value for direction in self.directions],
            "sessions": list(self.sessions),
            "trends": [trend.value for trend in self.trends],
            "volatilities": [volatility.value for volatility in self.volatilities],
        }


@dataclass(frozen=True, slots=True)
class DatasetRecipe:
    exchange: str
    symbols: tuple[str, ...]
    start: datetime
    """只收成立時間落在 [start, end) 的 Setup。"""
    end: datetime
    definitions: tuple[SetupDefinition, ...]
    smc_configs: Mapping[Timeframe, SmcConfig] = field(default_factory=dict)
    """每個時間框架的規則設定。沒有給的時間框架使用預設值；建立之後一律是完整的。"""
    warmup_days: int = DEFAULT_WARMUP_DAYS
    """`start` 之前多讀幾天的 K 線，讓結構、區域、流動性在 `start` 時已經就緒。"""
    label: LabelSettings = field(default_factory=LabelSettings)
    split: SplitSettings = field(default_factory=SplitSettings)
    regime: RegimeConfig = field(default_factory=RegimeConfig)
    filters: SampleFilters = field(default_factory=SampleFilters)

    def __post_init__(self) -> None:
        self._check_market()
        self._check_range()
        self._check_definitions()
        self._check_rule_configs()
        self._check_label_and_filters()

    def _set(self, name: str, value: Any) -> None:
        object.__setattr__(self, name, value)

    def _check_market(self) -> None:
        _require(
            isinstance(self.exchange, str) and _EXCHANGE.fullmatch(self.exchange) is not None,
            "exchange 必須是交易所代號（小寫英數字、底線、連字號，最多 32 個字元）",
        )
        symbols = tuple(self.symbols)
        _require(1 <= len(symbols) <= MAX_SYMBOLS, f"symbols 必須有 1 到 {MAX_SYMBOLS} 個商品")
        for symbol in symbols:
            _require(
                isinstance(symbol, str) and _SYMBOL.fullmatch(symbol) is not None,
                "symbols 必須是商品代號（英數字、點、底線、連字號，最多 64 個字元）",
            )
        _require(len(symbols) == len(set(symbols)), "symbols 不可重複")
        self._set("symbols", tuple(sorted(symbols)))

    def _check_range(self) -> None:
        # 先看年份再換算時區：極端的時間連換算成 UTC 都會超出範圍
        _require(
            is_supported_time(self.start) and is_supported_time(self.end),
            f"start 與 end 的{UNSUPPORTED_TIME_MESSAGE}",
        )
        start, end = ensure_utc(self.start), ensure_utc(self.end)
        _require(end > start, "end 必須晚於 start")
        _require(
            end - start <= timedelta(days=MAX_RANGE_DAYS),
            f"時間範圍最長 {MAX_RANGE_DAYS} 天",
        )
        is_days = isinstance(self.warmup_days, int) and not isinstance(self.warmup_days, bool)
        _require(
            is_days and 0 <= self.warmup_days <= MAX_WARMUP_DAYS,
            f"warmup_days 必須是 0 到 {MAX_WARMUP_DAYS} 的整數",
        )
        self._set("start", start)
        self._set("end", end)

    def _check_definitions(self) -> None:
        definitions = tuple(self.definitions)
        _require(
            1 <= len(definitions) <= MAX_DEFINITIONS,
            f"definitions 必須有 1 到 {MAX_DEFINITIONS} 份 Setup 定義",
        )
        names = [definition.name for definition in definitions]
        _require(len(names) == len(set(names)), "definitions 的名稱不可重複")
        self._set("definitions", tuple(sorted(definitions, key=lambda item: item.name)))

    def _check_rule_configs(self) -> None:
        needed = required_timeframes(self.definitions)
        unused = [timeframe.value for timeframe in self.smc_configs if timeframe not in needed]
        _require(
            not unused,
            f"smc_configs：{', '.join(unused)} 沒有任何 Setup 定義使用"
            f"（用到的時間框架是 {', '.join(timeframe.value for timeframe in needed)}）",
        )
        complete = {timeframe: self.smc_configs.get(timeframe, SmcConfig()) for timeframe in needed}
        self._set("smc_configs", MappingProxyType(complete))
        # 由實際要使用這份設定的引擎檢查：定義用到的時段是否存在、模型參數是否合理
        SetupEngine("recipe-check", self.definitions, configs=complete)

    def _check_label_and_filters(self) -> None:
        triggers = self.trigger_timeframes
        for timeframe in self.label.lower_timeframes:
            _require(
                timeframe in triggers,
                f"label.lower_timeframes：{timeframe.value} 沒有任何 Setup 定義使用",
            )
        known = {
            session.name
            for timeframe in triggers
            for session in self.smc_configs[timeframe].session.sessions
        }
        unknown = sorted(set(self.filters.sessions) - known)
        _require(not unknown, f"filters.sessions：規則設定裡沒有時段 {', '.join(unknown)}")

    @property
    def trigger_timeframes(self) -> tuple[Timeframe, ...]:
        """Setup 成立所在的時間框架（不含只用來判斷 HTF Bias 的）。"""
        return _by_size({definition.timeframe for definition in self.definitions})

    @property
    def engine_timeframes(self) -> tuple[Timeframe, ...]:
        """規則引擎會處理的時間框架：偵測用的加上 HTF Bias 用的。"""
        return tuple(self.smc_configs)

    @property
    def data_timeframes(self) -> tuple[Timeframe, ...]:
        """建置時需要讀取 K 線的時間框架：規則引擎、市場狀態、以及判斷先後用的小週期。"""
        lower = set(self.label.lower_timeframes.values())
        return _by_size({*self.engine_timeframes, self.regime.timeframe, *lower})

    @property
    def warmup_start(self) -> datetime:
        return self.start - timedelta(days=self.warmup_days)

    def to_dict(self) -> dict[str, Any]:
        """可以存成 JSON 的完整配方；`recipe_from_dict` 可以把它還原成同一份配方。"""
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
            "label": self.label.to_dict(),
            "split": self.split.to_dict(),
            "regime": self.regime.to_dict(),
            "filters": self.filters.to_dict(),
        }

    def fingerprint(self) -> str:
        """配方（含各模組版本）的雜湊：兩個資料集的識別碼相同，代表建置方式完全相同。"""
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()[:FINGERPRINT_LENGTH]
