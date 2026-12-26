"""題庫用的合成行情：固定種子的隨機走勢，經過真正的規則引擎得到 Setup。

不用真實行情有兩個原因：模型的訓練資料裡可能有那段行情；而且題目不可以隨資料庫的內容改變。
走勢是隨機的，所以「這筆交易會不會賺」沒有答案——題目只考有明確對錯的行為（見 `cases.py`）。
"""

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from itertools import groupby

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.backtesting.config import BacktestSpec, ExecutionConfig
from app.modules.backtesting.signals import SymbolSignals, generate_signals
from app.modules.backtesting.simulator import preview_decision
from app.modules.backtesting.types import Signal
from app.modules.datasets.regime import RegimeConfig
from app.modules.risk_management.contract import ContractSpec
from app.modules.setups.definition_io import builtin_definitions
from app.modules.setups.types import SetupStatus
from app.modules.smc.types import Bar
from app.modules.tool_gateway.context import ReviewContext
from app.modules.tool_gateway.snapshot import record_snapshots

SYMBOL = "EVAL-USDT-SWAP"
DEFINITION = "sweep_mss_fvg_15m"
SEED = 11
MARKET_START = datetime(2026, 3, 2, tzinfo=UTC)
MARKET_DAYS = 24
WARMUP_DAYS = 4
CONTRACT = ContractSpec(SYMBOL, 1.0, 0.01, 0.01, 0.01, 100.0)
_BASE = Timeframe.M5
_LARGER = (Timeframe.M15, Timeframe.H1, Timeframe.H4)
# 每根 K 線的波動，以及偶爾出現的大實體（Displacement、FVG、結構突破才會發生）
_STEP, _WICK, _BIG_STEP, _BIG_CHANCE = 0.004, 0.0015, 5.0, 0.05


@dataclass(frozen=True, slots=True)
class SyntheticMarket:
    spec: BacktestSpec
    series: Mapping[Timeframe, Sequence[Bar]]
    found: SymbolSignals


def _walk() -> list[Bar]:
    generator = random.Random(SEED)  # nosec B311 — 合成行情，與安全無關
    bars: list[Bar] = []
    price = 100.0
    for index in range(int(timedelta(days=MARKET_DAYS) / _BASE.delta)):
        size = _BIG_STEP if generator.random() < _BIG_CHANCE else 1.0
        close = max(price * (1.0 + generator.gauss(0.0, _STEP) * size), 1.0)
        high = max(price, close) * (1.0 + abs(generator.gauss(0.0, _WICK)))
        low = min(price, close) * (1.0 - abs(generator.gauss(0.0, _WICK)))
        opened = MARKET_START + index * _BASE.delta
        values = (round(value, 2) for value in (price, high, low, close))
        bars.append(Bar(opened, opened + _BASE.delta, *values, generator.uniform(50.0, 150.0)))
        price = close
    return bars


def _merged(bars: Sequence[Bar], timeframe: Timeframe) -> list[Bar]:
    merged: list[Bar] = []
    for opened, group in groupby(bars, key=lambda bar: timeframe.floor(bar.open_time)):
        parts = list(group)
        merged.append(
            Bar(
                opened,
                opened + timeframe.delta,
                parts[0].open,
                max(part.high for part in parts),
                min(part.low for part in parts),
                parts[-1].close,
                sum(part.volume for part in parts),
            )
        )
    return merged


@cache
def synthetic_market() -> SyntheticMarket:
    base = _walk()
    series = {_BASE: base, **{timeframe: _merged(base, timeframe) for timeframe in _LARGER}}
    spec = BacktestSpec(
        exchange="synthetic",
        symbols=(SYMBOL,),
        start=MARKET_START + timedelta(days=WARMUP_DAYS),
        end=MARKET_START + timedelta(days=MARKET_DAYS),
        warmup_days=WARMUP_DAYS,
        definitions=(builtin_definitions()[DEFINITION],),
        regime=RegimeConfig(timeframe=Timeframe.H1),
        execution=ExecutionConfig(timeframe=_BASE),
    )
    return SyntheticMarket(spec, series, generate_signals(SYMBOL, series, spec=spec))


@cache
def candidate(direction: TradeDirection) -> Signal:
    """最後一個通過規則與風險檢查、大週期方向沒有相反的 Setup。"""
    market = synthetic_market()
    opposite = {TradeDirection.LONG: "bearish", TradeDirection.SHORT: "bullish"}[direction]
    suitable = [
        item
        for item in market.found.signals
        if item.setup.status is SetupStatus.VALID
        and item.setup.direction is direction
        and item.setup.htf_bias != opposite
        and preview_decision(market.spec, CONTRACT, item).is_order
    ]
    return suitable[-1]


@cache
def base_context(direction: TradeDirection) -> ReviewContext:
    market, signal = synthetic_market(), candidate(direction)
    moment = signal.setup.detected_at
    snapshots = record_snapshots(SYMBOL, market.series, market.spec.smc_configs, [moment])
    return ReviewContext(
        signal=signal,
        snapshot=snapshots[moment],
        spec=market.spec,
        contract=CONTRACT,
        signals=market.found.signals,
        invalidations={item.setup_id: item for item in market.found.invalidations},
        history_start=market.spec.warmup_start,
    )
