"""資料集的單一商品建置：偵測 Setup → 擷取特徵 → 判斷市場狀態 → 產生標籤。純運算，不碰資料庫。

時間的界線是整個資料集可信與否的關鍵，所以分成兩個階段，界線各自清楚：

1. **逐根處理**（只看過去）：K 線依收盤時間送入。Setup 成立的那一刻，立刻擷取特徵、
   記下當時的市場狀態與進行中的時段。這個階段的每一個值都只用到那一刻以前的資料。
2. **產生標籤**（只看未來）：整段處理完之後，才用 Setup 成立之後的 K 線判定結果。
   標籤是唯一使用未來資料的地方，而且它的結果不會回頭影響特徵。

只有狀態是 `valid` 的 Setup 會成為樣本（有特徵與標籤）；`rejected` 與 `excluded` 的也會保留，
方便檢查「型態出現了，為什麼不算」，但沒有特徵與標籤。
"""

import bisect
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from types import MappingProxyType
from typing import Any

from app.core.timeframes import Timeframe, ensure_utc
from app.modules.datasets.regime import Regime, RegimeConfig, RegimeTracker
from app.modules.features.extractor import FeatureExtractor, Features, FundingRates
from app.modules.labels.triple_barrier import generate_label
from app.modules.labels.types import (
    FillRule,
    LabelConfig,
    LabelOutcome,
    LabelResolution,
    LabelResult,
    TradePlan,
)
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.engine import SetupEngine
from app.modules.setups.types import DetectedSetup, SetupStatus
from app.modules.smc.config import SmcConfig
from app.modules.smc.multi_timeframe import merge_bars
from app.modules.smc.types import Bar

MAX_HOLDING_BARS = 10_000
MAX_COST_PCT = 5.0
TICK_EVERY_BARS = 500
TICK_EVERY_LABELS = 200
NOTE_NO_BARS_BEFORE_DEADLINE = "成交期限之內沒有任何 K 線（資料缺漏），視為沒有成交"


class BuildAborted(Exception):
    """建置被呼叫端中止（例如超過時間上限）。訊息可以直接告訴使用者。"""


@dataclass(frozen=True, slots=True)
class LabelSettings:
    fill_rule: FillRule = "through"
    cost_per_side_pct: float = 0.06
    """每一邊的交易成本（手續費 + 滑價），占成交價的百分比。預設 0.06% ≈ 吃單手續費加一點滑價。"""
    max_holding_bars: int = 96
    """成交之後最多持有幾根 K 線（Setup 所在的時間框架）。"""
    lower_timeframes: Mapping[Timeframe, Timeframe] = field(default_factory=dict)
    """Setup 的時間框架 → 用哪個較小的時間框架判斷同一根 K 線內的先後。沒有列出的就不使用。"""

    def __post_init__(self) -> None:
        LabelConfig(self.fill_rule, self.cost_per_side_pct)  # 沿用標籤模組的檢查
        if self.cost_per_side_pct > MAX_COST_PCT:
            raise ValueError(f"cost_per_side_pct 不可超過 {MAX_COST_PCT:g}")
        if not 1 <= self.max_holding_bars <= MAX_HOLDING_BARS:
            raise ValueError(f"max_holding_bars 必須介於 1 與 {MAX_HOLDING_BARS}")
        for timeframe, lower in self.lower_timeframes.items():
            if lower.seconds >= timeframe.seconds:
                raise ValueError(f"lower_timeframes：{lower.value} 必須小於 {timeframe.value}")
        ordered = sorted(self.lower_timeframes.items(), key=lambda item: item[0].seconds)
        object.__setattr__(self, "lower_timeframes", MappingProxyType(dict(ordered)))

    @property
    def label_config(self) -> LabelConfig:
        return LabelConfig(self.fill_rule, self.cost_per_side_pct)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fill_rule": self.fill_rule,
            "cost_per_side_pct": self.cost_per_side_pct,
            "max_holding_bars": self.max_holding_bars,
            "lower_timeframes": {
                timeframe.value: lower.value for timeframe, lower in self.lower_timeframes.items()
            },
        }


@dataclass(frozen=True, slots=True)
class Sample:
    setup: DetectedSetup
    sessions: tuple[str, ...]
    """Setup 成立時正在進行的時段。"""
    regime: Regime
    """Setup 成立時的市場狀態。"""
    features: Features | None
    label: LabelResult | None


@dataclass(frozen=True, slots=True)
class SymbolBuild:
    symbol: str
    samples: tuple[Sample, ...]
    """依成立時間排序。"""
    bars_processed: Mapping[Timeframe, int]
    """規則引擎實際處理了每個時間框架的幾根 K 線。"""


class _Series:
    """一個時間框架的 K 線，加上以開盤時間查找位置的索引。"""

    def __init__(self, bars: Sequence[Bar]) -> None:
        self.bars = bars
        self._open_times = [bar.open_time for bar in bars]

    def index_at(self, moment: datetime) -> int:
        """開盤時間不早於 `moment` 的第一根 K 線的位置。"""
        return bisect.bisect_left(self._open_times, moment)

    def between(self, start: datetime, end: datetime) -> Sequence[Bar]:
        """開盤時間落在 [start, end) 的 K 線。"""
        return self.bars[self.index_at(start) : self.index_at(end)]


def _not_filled(deadline: datetime) -> LabelResult:
    return LabelResult(
        outcome=LabelOutcome.CANCELLED,
        is_win=None,
        entry_time=None,
        exit_time=None,
        exit_price=None,
        realized_r=None,
        realized_r_net=None,
        mfe_r=None,
        mae_r=None,
        bars_to_entry=None,
        bars_held=None,
        seconds_to_exit=None,
        label_end_time=deadline,
        resolution=LabelResolution.NOT_FILLED,
        notes=(NOTE_NO_BARS_BEFORE_DEADLINE,),
    )


def _label(
    setup: DetectedSetup, series: _Series, lower: _Series | None, settings: LabelSettings
) -> LabelResult:
    """用 Setup 成立之後的 K 線判定結果。成交的期限是到期或提前失效，取較早者。

    只有在期限之前收盤的 K 線才算等待期間：期限不在 K 線的格線上時（例如自訂的時間窗），
    跨過期限的那一根不算——它裡面的成交可能發生在期限之後。
    """
    deadline = setup.timeframe.floor(setup.entry_deadline)
    first = series.index_at(setup.detected_at)
    available = series.index_at(deadline) - first
    if series.bars and series.bars[-1].close_time >= deadline:
        # 資料涵蓋了整段等待期間：以實際存在的 K 線計算（中間有缺漏就少幾根）
        if available == 0:
            return _not_filled(setup.entry_deadline)
        entry_bars = available
    else:
        # 資料在期限之前就結束了：以時間計算應有的根數，還沒成交就會被判成「資料不足」
        slots = (deadline - setup.detected_at) // setup.timeframe.delta
        entry_bars = max(slots, available, 1)
    window = series.bars[first : first + entry_bars + settings.max_holding_bars + 1]
    plan = TradePlan(
        direction=setup.direction,
        entry_price=setup.entry_price,
        stop_loss=setup.stop_loss,
        take_profit=setup.take_profit,
        reference_price=setup.reference_price,
        detected_at=setup.detected_at,
        max_entry_bars=entry_bars,
        max_holding_bars=settings.max_holding_bars,
    )
    lower_bars = None
    if lower is not None and window:
        lower_bars = lower.between(setup.detected_at, window[-1].close_time)
    return generate_label(plan, window, lower_bars=lower_bars, config=settings.label_config)


@dataclass(frozen=True, slots=True)
class Detection:
    """逐根處理階段記下的內容：全部是 Setup 成立當下已經知道的事。"""

    setup: DetectedSetup
    sessions: tuple[str, ...]
    regime: Regime
    features: Features | None


def detect_setups(
    symbol: str,
    series: Mapping[Timeframe, Sequence[Bar]],
    *,
    definitions: Sequence[SetupDefinition],
    configs: Mapping[Timeframe, SmcConfig],
    regime: RegimeConfig,
    start: datetime,
    end: datetime,
    funding: FundingRates,
    tick: Callable[[], None] | None,
) -> tuple[list[Detection], dict[Timeframe, int]]:
    """逐根處理階段：找出成立時間落在 [start, end) 的 Setup，以及每一個成立當下的特徵與市場狀態。

    回傳的 Setup 帶著 `invalidated_at`——那是成立**之後**才知道的事（見 `DetectedSetup`）。
    資料集的標籤與回測都要用它，但只能在時間走到那一刻之後才使用。
    """
    engine = SetupEngine(symbol, definitions, configs=configs)
    engine_timeframes = set(engine.timeframes)
    stream = sorted(engine_timeframes | {regime.timeframe}, key=lambda item: item.seconds)
    missing = [timeframe.value for timeframe in stream if timeframe not in series]
    if missing:
        raise ValueError(f"缺少時間框架 {', '.join(missing)} 的 K 線")

    extractor = FeatureExtractor(sorted({d.timeframe for d in definitions}), funding)
    tracker = RegimeTracker(regime)
    found: dict[str, Detection] = {}
    merged = merge_bars({timeframe: series[timeframe] for timeframe in stream})
    for count, (timeframe, bar) in enumerate(merged):
        if tick is not None and count % TICK_EVERY_BARS == 0:
            tick()
        if timeframe is regime.timeframe:
            tracker.on_bar(bar)
        if timeframe not in engine_timeframes:
            continue
        step = engine.on_bar(timeframe, bar)
        extractor.observe(step, engine.market)
        for item in step.invalidations:
            if item.setup_id in found:
                known = found[item.setup_id]
                invalidated = replace(
                    known.setup, invalidated_at=item.at, invalidation_reason=item.reason
                )
                found[item.setup_id] = replace(known, setup=invalidated)
        for setup in step.setups:
            if not start <= setup.detected_at < end:
                continue
            is_valid = setup.status is SetupStatus.VALID
            found[setup.setup_id] = Detection(
                setup=setup,
                sessions=engine.market.engine(timeframe).active_sessions(setup.detected_at),
                regime=tracker.current(),
                features=extractor.extract(setup, engine.market) if is_valid else None,
            )
    processed = {
        timeframe: engine.market.engine(timeframe).bars_processed for timeframe in engine.timeframes
    }
    return list(found.values()), processed


def build_symbol(
    symbol: str,
    series: Mapping[Timeframe, Sequence[Bar]],
    *,
    definitions: Sequence[SetupDefinition],
    configs: Mapping[Timeframe, SmcConfig] | None = None,
    regime: RegimeConfig | None = None,
    label: LabelSettings | None = None,
    start: datetime,
    end: datetime,
    funding: FundingRates = (),
    tick: Callable[[], None] | None = None,
) -> SymbolBuild:
    """建立一個商品的樣本。

    `series`：每個時間框架已收盤的 K 線（依時間排序）。應該包含 `start` 之前的暖機資料
    （讓結構、區域、流動性在 `start` 時已經就緒），以及 `end` 之後足夠判定標籤的資料。
    只保留成立時間落在 [start, end) 的 Setup。
    `tick`：每處理一批 K 線、每產生一批標籤呼叫一次；丟出 `BuildAborted` 可以中止建置。
    """
    start, end = ensure_utc(start), ensure_utc(end)
    if end <= start:
        raise ValueError("end 必須晚於 start")
    settings = label or LabelSettings()
    detected, processed = detect_setups(
        symbol,
        series,
        definitions=definitions,
        configs=configs or {},
        regime=regime or RegimeConfig(),
        start=start,
        end=end,
        funding=funding,
        tick=tick,
    )
    indexed = {timeframe: _Series(bars) for timeframe, bars in series.items()}
    samples: list[Sample] = []
    for count, item in enumerate(detected):
        if tick is not None and count % TICK_EVERY_LABELS == 0:
            tick()
        setup = item.setup
        result: LabelResult | None = None
        if setup.status is SetupStatus.VALID:
            lower_timeframe = settings.lower_timeframes.get(setup.timeframe)
            lower = indexed.get(lower_timeframe) if lower_timeframe else None
            result = _label(setup, indexed[setup.timeframe], lower, settings)
        samples.append(Sample(setup, item.sessions, item.regime, item.features, result))
    samples.sort(key=lambda sample: (sample.setup.detected_at, sample.setup.setup_id))
    return SymbolBuild(symbol, tuple(samples), MappingProxyType(processed))
