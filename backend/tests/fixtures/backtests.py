"""回測測試共用的情境：手寫的 Setup 與 K 線，結果可以用手算。

除非另外指定：

- 商品是 BTC，一張合約 = 1 單位標的，價格最小單位 0.01，數量最小單位 0.01 張。
- Setup 是多單「進場 100、停損 95（風險 5 = 1R）、停利 110（2R）」，成立當下的價格 102，
  在 2026-03-02 00:00 UTC（第 0 根 K 線開盤）成立，5 小時之後到期。
- 撮合用 15 分鐘 K 線，**沒有任何交易成本**，風險限制全部停用。
- 帳戶 10,000、槓桿 5 倍、每筆風險 1% → 100 ÷ 5 = 20 張。
"""

import random
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Any

from app.core.timeframes import Timeframe
from app.core.trading import TradeDirection
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.simulator import (
    ModelFilter,
    SimulationResult,
    SymbolMarket,
    simulate,
)
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.backtesting.types import Invalidation, Signal, Trade
from app.modules.datasets.regime import Regime
from app.modules.features.extractor import FundingRates
from app.modules.risk_management.contract import ContractSpec
from app.modules.setups.types import DetectedSetup, SetupStatus
from app.modules.smc.types import Bar
from tests.fixtures.bars import BAR_START, ohlc_bars
from tests.fixtures.datasets import BTC, BULL_NORMAL, ETH, at, make_setup

Row = tuple[float, float, float, float]
Volume = float | Sequence[float] | None

CONTRACT = ContractSpec(BTC, 1.0, 0.01, 0.01, 0.01, 100.0)
ETH_CONTRACT = ContractSpec(ETH, 1.0, 0.01, 0.01, 0.01, 100.0)
DEFINITION = "sweep_mss_fvg_15m"

# 多單：跌破 100 成交，沒有碰到停損或停利，收在 101
FILL: Row = (102.0, 103.0, 99.0, 101.0)
# 兩邊都沒有碰到
QUIET: Row = (101.0, 102.0, 100.5, 101.5)
# 只碰到停利（越過 110）
TAKE_PROFIT: Row = (101.5, 111.0, 101.0, 110.5)
# 只碰到停損
STOP_LOSS: Row = (101.0, 101.5, 94.0, 94.5)

NO_COSTS = {
    "timeframe": "15m",
    "maker_fee_pct": 0,
    "taker_fee_pct": 0,
    "slippage_pct": 0,
    "spread_pct": 0,
}
NO_LIMITS = {
    "max_leverage": 5,
    "max_daily_loss_pct": None,
    "max_drawdown_pct": None,
    "max_open_positions": None,
    "max_total_exposure_pct": None,
    "max_consecutive_losses": None,
    "max_correlated_risk_pct": None,
}


def make_spec(**changes: Any) -> BacktestSpec:
    """測試用的回測設定。`execution`、`risk`、`account` 等段落只需要給要改的欄位。"""
    base: dict[str, Any] = {
        "exchange": "okx",
        "symbols": [BTC],
        "start": "2026-03-02T00:00:00Z",
        "end": "2026-03-04T00:00:00Z",
        "definitions": [DEFINITION],
        "execution": NO_COSTS,
        "risk": NO_LIMITS,
        "account": {"initial_equity": 10_000, "leverage": 5},
        "decision": {"min_stop_distance_pct": 0},
    }
    merged = {**base, **changes}
    for section in ("execution", "risk", "account", "decision"):
        if section in changes:
            merged[section] = {**base[section], **changes[section]}
    return spec_from_dict(merged)


def make_signal(
    hours: float = 0.0,
    *,
    symbol: str = BTC,
    direction: TradeDirection = TradeDirection.LONG,
    status: SetupStatus = SetupStatus.VALID,
    regime: Regime = BULL_NORMAL,
    sessions: tuple[str, ...] = ("london",),
    **overrides: Any,
) -> Signal:
    """在第 `hours` 個小時成立的 Setup；`overrides` 可以改掉 Setup 的任何欄位。"""
    setup = make_setup(hours, symbol=symbol, direction=direction, status=status)
    return Signal(replace(setup, **overrides), sessions, regime, features=None)


def setup_of(signal: Signal) -> DetectedSetup:
    return signal.setup


def market(
    rows: Sequence[Row],
    *,
    timeframe: Timeframe = Timeframe.M15,
    contract: ContractSpec = CONTRACT,
    funding: FundingRates = (),
    volume: Volume = None,
) -> SymbolMarket:
    """`volume`：每一根的成交量（標的數量）；給一個數字就是每一根都一樣。"""
    bars: list[Bar] = ohlc_bars(rows, timeframe=timeframe)
    if volume is not None:
        volumes = [volume] * len(bars) if isinstance(volume, int | float) else list(volume)
        bars = [replace(bar, volume=float(size)) for bar, size in zip(bars, volumes, strict=True)]
    return SymbolMarket(contract, bars, funding)


def run(
    rows: Sequence[Row],
    signals: Sequence[Signal] | None = None,
    *,
    spec: BacktestSpec | None = None,
    invalidations: Sequence[Invalidation] = (),
    model_filter: ModelFilter | None = None,
    funding: FundingRates = (),
    volume: Volume = None,
    contract: ContractSpec = CONTRACT,
) -> SimulationResult:
    """用一個商品的 K 線執行回測；沒有給訊號時是一個在第 0 個小時成立的預設 Setup。"""
    used = spec or make_spec()
    return simulate(
        used,
        {
            BTC: market(
                rows,
                timeframe=used.execution.timeframe,
                funding=funding,
                volume=volume,
                contract=contract,
            )
        },
        [make_signal()] if signals is None else signals,
        invalidations,
        model_filter=model_filter,
    )


def random_signal(
    generator: random.Random, bars: Sequence[Bar], index: int, *, symbol: str = BTC
) -> Signal:
    """在第 `index` 根開盤的那一刻（前一根剛收盤）成立的隨機 Setup，只用到那之前的價格。

    進場價在現價的不利一側（等價格回撤），停損距離 0.3%–2%，停利 0.3R–3R，等 1–12 根成交。
    停利有時會落在進場價與現價之間（成立時價格已經越過停利）。價格都落在 0.01 的格線上。
    """
    reference = bars[index - 1].close
    direction = generator.choice((TradeDirection.LONG, TradeDirection.SHORT))
    sign = direction.sign
    entry = round(reference * (1 - sign * generator.uniform(0.0005, 0.008)), 2)
    stop = round(entry * (1 - sign * generator.uniform(0.003, 0.02)), 2)
    target = round(entry + sign * abs(entry - stop) * generator.uniform(0.3, 3.0), 2)
    detected = bars[index].open_time
    timeframe = Timeframe.M15
    return make_signal(
        (detected - BAR_START) / timedelta(hours=1),
        symbol=symbol,
        direction=direction,
        entry_price=entry,
        stop_loss=stop,
        take_profit=target,
        reference_price=reference,
        expires_at=timeframe.floor(detected) + generator.randint(1, 12) * timeframe.delta,
    )


def only_trade(result: SimulationResult) -> Trade:
    assert len(result.trades) == 1, [trade.exit_reason for trade in result.trades]
    return result.trades[0]


def hour_of(index: int, *, timeframe: Timeframe = Timeframe.M15) -> float:
    """第 `index` 根 K 線**收盤**的時刻，是測試起點之後第幾個小時。"""
    return (index + 1) * timeframe.seconds / 3600


__all__ = [
    "BTC",
    "CONTRACT",
    "ETH",
    "ETH_CONTRACT",
    "FILL",
    "QUIET",
    "STOP_LOSS",
    "TAKE_PROFIT",
    "at",
    "hour_of",
    "make_signal",
    "make_spec",
    "market",
    "only_trade",
    "random_signal",
    "run",
    "setup_of",
]
