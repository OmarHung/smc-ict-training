"""特徵擷取：在 Setup 成立的當下，把市場狀態整理成一組數值。

**時間保證**：特徵只讀取三種來源——規則引擎目前的狀態、追蹤器累積的已確認結果、
以及引擎保留的最近幾根已收盤 K 線。三者都只包含 Setup 成立時刻（`detected_at`）以前的資料，
所以同一筆訓練資料裡不會出現那個時刻之後才知道的資訊。

**方向正規化**：有方向性的特徵一律換算成「對這筆交易有利為正」。做多與做空因此可以放在
同一個資料集裡；原始方向保留在 `is_long`。沒有方向性的特徵（K 線形狀、成交量、時間）維持原值。

數值都是 float；布林值是 1.0 / 0.0；資料不足或不適用時是 None（不補值，由訓練階段決定如何處理）。
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.core.timeframes import Timeframe
from app.modules.features import price_action
from app.modules.features.tracker import FeatureTracker
from app.modules.setups.engine import SetupStep
from app.modules.setups.types import (
    DetectedSetup,
    market_direction,
    swept_side,
    target_side,
)
from app.modules.smc.engine import SmcEngine
from app.modules.smc.multi_timeframe import MultiTimeframeEngine
from app.modules.smc.premium_discount import is_in_ote, range_position
from app.modules.smc.types import Bar, BreakKind, Direction, Scope, SwingKind, Zone, ZoneKind

# 特徵的計算方式有任何會改變輸出的修改（含新增、移除、改名）時，必須遞增這個版本號。
FEATURE_VERSION = "1.0.0"

Features = dict[str, float | None]
FundingRates = Sequence[tuple[datetime, float]]

HISTORY_BARS = 21
"""最長的回溯（20 根的報酬率與波動度）需要 21 根 K 線。"""
FUNDING_MAX_AGE = timedelta(hours=24)
"""資金費率超過這麼久沒有更新，就視為沒有資料。"""
HTF_TIMEFRAMES = (Timeframe.H1, Timeframe.H4, Timeframe.D1)
_FVG_KINDS = (ZoneKind.FVG, ZoneKind.INVERSE_FVG)
_BLOCK_KINDS = (ZoneKind.ORDER_BLOCK, ZoneKind.BREAKER)
_PERIOD_LABELS = ("PDH", "PDL", "PWH", "PWL")
_SECONDS_PER_DAY = 86400


def _flag(value: bool) -> float:
    return 1.0 if value else 0.0


def _ratio(value: float | None, unit: float | None) -> float | None:
    """`value` 是 `unit` 的幾倍；任何一邊沒有資料（或單位為 0）就是 None。"""
    if value is None or unit is None or unit <= 0:
        return None
    return value / unit


@dataclass(frozen=True, slots=True)
class _View:
    """擷取一個 Setup 的特徵時共用的資料。"""

    setup: DetectedSetup
    engine: SmcEngine
    tracker: FeatureTracker
    bars: Sequence[Bar]
    atr: float | None

    @property
    def close(self) -> float:
        return self.bars[-1].close

    @property
    def sign(self) -> int:
        return self.setup.direction.sign

    @property
    def market(self) -> Direction:
        return market_direction(self.setup.direction)

    def aligned(self, direction: Direction | None) -> float:
        """方向與這筆交易相同 +1、相反 -1、不知道 0。"""
        if direction is None:
            return 0.0
        return 1.0 if direction is self.market else -1.0

    def favourable(self, value: float | None) -> float | None:
        return None if value is None else value * self.sign

    def ahead(self, price: float | None) -> float | None:
        """價位在交易方向上離收盤價多遠（以 ATR 計）；已經越過則為負。"""
        distance = None if price is None else (price - self.close) * self.sign
        return _ratio(distance, self.atr)

    def behind(self, price: float | None) -> float | None:
        """價位在交易的反方向上離收盤價多遠（以 ATR 計）。"""
        distance = None if price is None else (self.close - price) * self.sign
        return _ratio(distance, self.atr)


def _setup_features(view: _View) -> Features:
    setup = view.setup
    conditions = {f"cond_{name}": _flag(value) for name, value in sorted(setup.conditions.items())}
    return {
        "is_long": _flag(view.sign > 0),
        "risk_atr": _ratio(setup.risk, view.atr),
        "risk_pct": setup.risk / setup.entry_price * 100,
        "risk_reward": setup.risk_reward,
        "entry_distance_atr": view.behind(setup.entry_price),
        "entry_zone_size_atr": _ratio(setup.entry_high - setup.entry_low, view.atr),
        "optional_met_count": float(len(setup.optional_met)),
        **conditions,
    }


def _price_features(view: _View) -> Features:
    bars, last = view.bars, view.bars[-1]
    bar_direction = (last.close > last.open) - (last.close < last.open)
    rsi = price_action.rsi(bars)
    return {
        "ret_1": view.favourable(price_action.simple_return(bars, 1)),
        "ret_5": view.favourable(price_action.simple_return(bars, 5)),
        "ret_20": view.favourable(price_action.simple_return(bars, 20)),
        "log_ret_1": view.favourable(price_action.log_return(bars)),
        "momentum_10": view.favourable(price_action.simple_return(bars, 10)),
        "atr_pct": _ratio(view.atr, view.close),
        # 做空時把 RSI 上下顛倒：數值高一律代表「價格已經往有利的方向走了一段」
        "rsi_14": None if rsi is None else (rsi if view.sign > 0 else price_action.RSI_MAX - rsi),
        "volatility_20": price_action.volatility(bars),
        "range_atr": _ratio(last.range, view.atr),
        "bar_direction": float(bar_direction * view.sign),
        **price_action.candle_shape(last),
    }


def _since(view: _View, seen_at: int | None) -> float | None:
    return None if seen_at is None else float(view.tracker.index - seen_at)


def _structure_features(view: _View) -> Features:
    tracker = view.tracker
    features: Features = {
        "trend_external": view.aligned(view.engine.trend(Scope.EXTERNAL)),
        "trend_internal": view.aligned(view.engine.trend(Scope.INTERNAL)),
    }
    for kind in BreakKind:
        index, direction = tracker.breaks.get(kind, (None, None))
        features[f"last_{kind.value}"] = view.aligned(direction)
        features[f"bars_since_{kind.value}"] = _since(view, index)
    ahead_kind = SwingKind.HIGH if view.sign > 0 else SwingKind.LOW
    behind_kind = SwingKind.LOW if view.sign > 0 else SwingKind.HIGH
    for scope in Scope:
        ahead = tracker.swings.get((scope, ahead_kind))
        behind = tracker.swings.get((scope, behind_kind))
        features[f"{scope.value}_swing_ahead_atr"] = view.ahead(ahead.price if ahead else None)
        features[f"{scope.value}_swing_behind_atr"] = view.behind(behind.price if behind else None)
    index, strength = tracker.displacements.get(view.market, (None, None))
    features["displacement_strength"] = strength
    features["bars_since_displacement"] = _since(view, index)
    return features


def _liquidity_features(view: _View) -> Features:
    direction, tracker = view.setup.direction, view.tracker
    ahead_side, behind_side = target_side(direction), swept_side(direction)
    ahead = view.engine.nearest_liquidity(ahead_side)
    behind = view.engine.nearest_liquidity(behind_side)
    features: Features = {
        "liquidity_ahead_atr": view.ahead(ahead.price if ahead else None),
        "liquidity_behind_atr": view.behind(behind.price if behind else None),
        "equal_levels_ahead": float(tracker.equal_levels[ahead_side]),
        "equal_levels_behind": float(tracker.equal_levels[behind_side]),
        # 進場之前該掃的那一側（做多 → 下方）最近一次被掃是幾根之前
        "bars_since_sweep": _since(view, tracker.sweeps.get(behind_side)),
        "bars_since_opposing_sweep": _since(view, tracker.sweeps.get(ahead_side)),
    }
    for label in _PERIOD_LABELS:
        level = tracker.period_levels.get(label)
        distance = None if level is None else level.price - view.close
        features[f"{label.lower()}_distance_atr"] = _ratio(distance, view.atr)
    return features


def _nearest_zone(view: _View, kinds: tuple[ZoneKind, ...]) -> tuple[Zone, float] | None:
    """交易方向的區域（做多 → 多方區域）裡離收盤價最近的一個，與它的距離（在區域內為 0）。"""
    found: tuple[Zone, float] | None = None
    for zone in view.tracker.open_zones.values():
        if zone.kind not in kinds or zone.direction is not view.market:
            continue
        near_edge = zone.top if view.sign > 0 else zone.bottom
        distance = max((view.close - near_edge) * view.sign, 0.0)
        if found is None or distance < found[1]:
            found = (zone, distance)
    return found


def _zone_features(view: _View) -> Features:
    block = _nearest_zone(view, _BLOCK_KINDS)
    gap = _nearest_zone(view, _FVG_KINDS)
    features: Features = {
        "ob_distance_atr": None,
        "ob_mitigated": None,
        "fvg_distance_atr": None,
        "fvg_size_atr": None,
        "fvg_fill_ratio": None,
    }
    if block is not None:
        features["ob_distance_atr"] = _ratio(block[1], view.atr)
        features["ob_mitigated"] = _flag(view.engine.zone(block[0].id).mitigated_at is not None)
    if gap is not None:
        features["fvg_distance_atr"] = _ratio(gap[1], view.atr)
        features["fvg_size_atr"] = _ratio(gap[0].size, view.atr)
        features["fvg_fill_ratio"] = view.engine.zone(gap[0].id).fill_ratio
    return features


def _range_features(view: _View) -> Features:
    dealing_range = view.engine.dealing_range
    if dealing_range is None:
        return dict.fromkeys(
            ("range_position", "entry_range_position", "in_ote", "entry_in_ote"), None
        )
    config = view.engine.config.premium_discount

    def depth(price: float) -> float:
        """0 = 對這筆交易最有利的一端（做多的低點、做空的高點），1 = 另一端。"""
        position = range_position(dealing_range, price)
        return position if view.sign > 0 else 1.0 - position

    entry = view.setup.entry_price
    return {
        "range_position": depth(view.close),
        "entry_range_position": depth(entry),
        "in_ote": _flag(is_in_ote(dealing_range, view.close, config)),
        "entry_in_ote": _flag(is_in_ote(dealing_range, entry, config)),
    }


def _time_features(view: _View) -> Features:
    engine, now = view.engine, view.setup.detected_at
    active = engine.active_sessions(now)
    categories = {engine.session_category(name) for name in active}
    features: Features = {
        f"in_{category}": _flag(category in categories)
        for category in ("session", "killzone", "macro")
    }
    for definition in engine.config.session.sessions:
        if definition.category == "session":
            features[f"session_{definition.name}"] = _flag(definition.name in active)
    seconds = now.hour * 3600 + now.minute * 60 + now.second
    angle = 2 * math.pi * seconds / _SECONDS_PER_DAY
    features["hour_sin"] = math.sin(angle)
    features["hour_cos"] = math.cos(angle)
    features["weekday"] = float(now.weekday())
    current = engine.open_prices()
    # 每個設定的開盤價都有一欄：還沒看到、或已經不是目前這一個時是 None（同一個定義的欄位固定）
    for name in sorted(definition.name for definition in engine.config.session.opens):
        opened = current.get(name)
        features[f"{name}_distance_atr"] = view.behind(opened.price if opened else None)
    return features


def _htf_features(view: _View, market: MultiTimeframeEngine) -> Features:
    """較大時間框架的外部結構趨勢。

    這次分析沒有那個時間框架、或它不比 Setup 的時間框架大時為 None。
    """
    setup = view.setup
    bias = {"bullish": Direction.BULLISH, "bearish": Direction.BEARISH}.get(setup.htf_bias or "")
    features: Features = {"htf_bias": view.aligned(bias)}
    for timeframe in HTF_TIMEFRAMES:
        is_available = (
            timeframe in market.timeframes and timeframe.seconds > setup.timeframe.seconds
        )
        features[f"htf_trend_{timeframe.value}"] = (
            view.aligned(market.engine(timeframe).trend(Scope.EXTERNAL)) if is_available else None
        )
    return features


class FeatureExtractor:
    def __init__(self, timeframes: Sequence[Timeframe], funding: FundingRates = ()) -> None:
        """`timeframes`：會有 Setup 的時間框架。`funding`：（結算時間, 費率），依時間排序。"""
        self._trackers = {timeframe: FeatureTracker() for timeframe in timeframes}
        self._funding = list(funding)
        self._funding_cursor = 0

    def observe(self, step: SetupStep, market: MultiTimeframeEngine) -> None:
        """每處理一根 K 線呼叫一次（在擷取那根 K 線的 Setup 特徵之前）。"""
        tracker = self._trackers.get(step.timeframe)
        if tracker is not None:
            index = market.engine(step.timeframe).bars_processed - 1
            tracker.observe(index, step.events)

    def extract(self, setup: DetectedSetup, market: MultiTimeframeEngine) -> Features:
        """Setup 成立當下的特徵。必須在處理完成立它的那根 K 線之後、下一根之前呼叫。"""
        engine = market.engine(setup.timeframe)
        last = engine.last_bar
        if last is None or last.close_time != setup.detected_at:
            raise ValueError("特徵必須在 Setup 成立的那根 K 線收盤時擷取，不能事後補算")
        view = _View(
            setup=setup,
            engine=engine,
            tracker=self._trackers[setup.timeframe],
            bars=engine.recent_bars(HISTORY_BARS),
            atr=engine.atr,
        )
        return {
            **_setup_features(view),
            **_price_features(view),
            **_structure_features(view),
            **_liquidity_features(view),
            **_zone_features(view),
            **_range_features(view),
            **_time_features(view),
            **_htf_features(view, market),
            "volume_ratio_20": price_action.volume_ratio(view.bars),
            "volume_change": price_action.volume_change(view.bars),
            "funding_rate": self._funding_rate(setup.detected_at),
        }

    def _funding_rate(self, moment: datetime) -> float | None:
        """`moment` 以前最近一次結算的資金費率；沒有資料或資料太舊時為 None。"""
        funding = self._funding
        while self._funding_cursor < len(funding) and funding[self._funding_cursor][0] <= moment:
            self._funding_cursor += 1
        if self._funding_cursor == 0:
            return None
        settled_at, rate = funding[self._funding_cursor - 1]
        return rate if moment - settled_at <= FUNDING_MAX_AGE else None
