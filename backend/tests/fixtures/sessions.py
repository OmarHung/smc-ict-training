"""模擬交易測試共用的情境：一段隨機行情加上一串隨機的 Setup，可以在任何一根 K 線「切開」。

切在第 N 根，就是「當時只看得到前 N 根 K 線、以及那之前成立的 Setup」時的模擬——
模擬交易每一次重算看到的就是這樣的資料。交易成本與風險限制都開著，
讓決策取決於帳戶的歷史（連續虧損與單日虧損的限制都會被觸發）。
"""

import random
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from app.core.timeframes import Timeframe
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.simulator import SessionSimulation, SymbolMarket, simulate_session
from app.modules.backtesting.types import Signal
from app.modules.smc.types import Bar
from tests.fixtures.backtests import BTC, CONTRACT, make_spec, random_signal
from tests.fixtures.bars import BAR_START, random_walk_bars

M15 = Timeframe.M15
BAR_COUNT = 240
SEEDS = range(5)
CUTS = (31, 97, 150, 211)
COSTS = {"maker_fee_pct": 0.02, "taker_fee_pct": 0.05, "slippage_pct": 0.02, "spread_pct": 0.01}
RISK = {"max_consecutive_losses": 2, "consecutive_loss_cooldown_hours": 3, "max_daily_loss_pct": 2}
FUNDING_RATE = 0.0003
FUNDING_TIMES = tuple(BAR_START + timedelta(hours=hours) for hours in range(8, 80, 8))
CONTRACTS = {BTC: CONTRACT}


def scenario(seed: int) -> tuple[list[Bar], list[Signal]]:
    generator = random.Random(seed)
    bars = random_walk_bars(BAR_COUNT, seed=seed)
    signals = [random_signal(generator, bars, index) for index in range(3, BAR_COUNT - 5, 4)]
    return bars, signals


def spec_at(bars: Sequence[Bar], cut: int, **changes: Any) -> BacktestSpec:
    """在第 `cut` 根 K 線收盤的那一刻結束的設定。"""
    settings: dict[str, Any] = {
        "end": bars[cut - 1].close_time.isoformat(),
        "execution": {**COSTS, "max_holding_bars": 12},
        "risk": RISK,
        "decision": {"min_risk_reward": 0.1},
        **changes,
    }
    return make_spec(**settings)


def session_at(
    bars: Sequence[Bar], signals: Sequence[Signal], cut: int, *, is_final: bool = False
) -> SessionSimulation:
    """只看得到前 `cut` 根 K 線、以及那之前成立的 Setup 時的模擬。"""
    spec = spec_at(bars, cut)
    funding = tuple((moment, FUNDING_RATE) for moment in FUNDING_TIMES if moment <= spec.end)
    known = [signal for signal in signals if signal.setup.detected_at <= spec.end]
    markets = {BTC: SymbolMarket(CONTRACT, bars[:cut], funding)}
    return simulate_session(spec, markets, known, is_final=is_final)
