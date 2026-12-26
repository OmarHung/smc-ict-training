"""把規則引擎的輸出整理成回測的事件：成立的 Setup（訊號）與之後才發生的失效。

偵測沿用資料集的那一段程式（`datasets.builder.detect_setups`），所以回測與資料集對
「哪些 Setup 會成立、成立當下的特徵是什麼」的認定完全相同。

偵測可以一次做完，因為它不受帳戶狀態影響；但 `invalidated_at` 是 Setup 成立**之後**才知道的事。
這裡把它從 Setup 上拿掉、另外做成一個發生在失效那一刻的事件，所以決策引擎拿到的 Setup
不帶任何未來的資訊——這是結構上的保證，不靠每一個使用的地方自己記得不去讀它。
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta

from app.core.timeframes import Timeframe
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.types import Invalidation, Signal
from app.modules.datasets.builder import detect_setups
from app.modules.features.extractor import FundingRates
from app.modules.smc.types import Bar

_INSTANT = timedelta(microseconds=1)


@dataclass(frozen=True, slots=True)
class SymbolSignals:
    symbol: str
    signals: tuple[Signal, ...]
    """成立時間落在 [start, end) 的 Setup，依成立時間排序。包含規則引擎判定不成立的。"""
    invalidations: tuple[Invalidation, ...]
    bars_processed: Mapping[Timeframe, int]
    """規則引擎實際處理了每個時間框架的幾根 K 線。"""


def generate_signals(
    symbol: str,
    series: Mapping[Timeframe, Sequence[Bar]],
    *,
    spec: BacktestSpec,
    funding: FundingRates = (),
    tick: Callable[[], None] | None = None,
    includes_end: bool = False,
) -> SymbolSignals:
    """對一個商品執行規則引擎，產生回測的訊號與失效事件。

    `series`：規則引擎與市場狀態要用的每個時間框架的 K 線（已收盤、依時間排序），
    應該包含 `spec.start` 之前的暖機資料。`spec.end` 之後才收盤的 K 線不會被使用。
    `funding`：（結算時間, 費率），只用來計算特徵；每個 Setup 只會用到成立當下已經公布的費率。
    `includes_end`：剛好在 `spec.end` 成立的 Setup 也算（模擬交易用：它處理到那一刻為止，
    這個 Setup 的進場單留給之後的 K 線成交）。回測不算，因為之後已經沒有 K 線可以成交。
    """
    closed = {
        timeframe: [bar for bar in bars if bar.close_time <= spec.end]
        for timeframe, bars in series.items()
    }
    detected, processed = detect_setups(
        symbol,
        closed,
        definitions=spec.definitions,
        configs=spec.smc_configs,
        regime=spec.regime,
        start=spec.start,
        end=spec.end + _INSTANT if includes_end else spec.end,
        funding=funding,
        tick=tick,
    )
    signals: list[Signal] = []
    invalidations: list[Invalidation] = []
    for item in detected:
        setup = item.setup
        if setup.invalidated_at is not None:
            invalidations.append(
                Invalidation(
                    setup.setup_id,
                    symbol,
                    setup.invalidated_at,
                    setup.invalidation_reason or "invalidated",
                )
            )
        known_at_detection = replace(setup, invalidated_at=None, invalidation_reason=None)
        signals.append(Signal(known_at_detection, item.sessions, item.regime, item.features))
    signals.sort(key=lambda signal: (signal.setup.detected_at, signal.setup.setup_id))
    invalidations.sort(key=lambda item: (item.at, item.setup_id))
    return SymbolSignals(symbol, tuple(signals), tuple(invalidations), processed)
