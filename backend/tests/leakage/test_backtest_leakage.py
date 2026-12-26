"""回測的資料洩漏（look-ahead）防護：任何時刻的決策、成交與權益，都只能取決於那一刻之前的資料。

檢查的是「不論走勢長什麼樣都必須成立」的性質，所以輸入用固定種子的隨機走勢：

- 把某個時刻之後的 K 線換掉或截掉，那一刻之前的權益曲線、已經出場的交易、
  還在持有的部位到那一刻為止的成交，全部不能變。
- 之後才公布的資金費率、之後才發生的 Setup 失效、之後才成立的 Setup 的模型分數，也都不能影響過去。
- 進場單不可能在建立它的那一根 K 線（或更早的 K 線）成交。
- 整條路一起檢查：規則引擎 → 特徵 → 決策 → 撮合（用 5 分鐘 K 線撮合 15 分鐘的 Setup）。
"""

import random
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core.timeframes import Timeframe
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.signals import generate_signals
from app.modules.backtesting.simulator import (
    ModelFilter,
    SimulationResult,
    SymbolMarket,
    simulate,
)
from app.modules.backtesting.types import Invalidation, Signal
from app.modules.datasets.regime import RegimeConfig
from app.modules.features.extractor import FundingRates
from app.modules.smc.types import Bar
from tests.fixtures.backtests import BTC, CONTRACT, make_signal, make_spec, random_signal
from tests.fixtures.bars import BAR_START, aggregate_bars, ohlc_bars, random_walk_bars
from tests.fixtures.setups import make_definition

pytestmark = pytest.mark.leakage

M5, M15, H1 = Timeframe.M5, Timeframe.M15, Timeframe.H1
BAR_COUNT = 320  # 80 小時的 15 分鐘 K 線
SEEDS = range(6)
CUTS = (40, 121, 202, 283)
COSTS = {"maker_fee_pct": 0.02, "taker_fee_pct": 0.05, "slippage_pct": 0.02, "spread_pct": 0.01}
MANAGEMENT = {
    "partial_targets": [{"r_multiple": 1, "fraction": 0.5}],
    "break_even": {"trigger_r": 1},
    "trailing_stop": {"activation_r": 1.5, "distance_r": 1},
}
# 讓決策取決於帳戶的歷史：連續虧損與單日虧損的限制都會被觸發
RISK = {"max_consecutive_losses": 2, "consecutive_loss_cooldown_hours": 3, "max_daily_loss_pct": 2}
SPEC = make_spec(
    end="2026-03-06T00:00:00Z",
    execution={**COSTS, "max_holding_bars": 12},
    management=MANAGEMENT,
    risk=RISK,
    decision={"min_risk_reward": 0.1},
)
History = tuple[Any, ...]


def scenario(seed: int) -> tuple[list[Bar], list[Signal], FundingRates]:
    """一段隨機走勢、每 5 根一個隨機 Setup，以及每 8 小時一次的資金費率。"""
    bars = random_walk_bars(BAR_COUNT, seed=seed)
    generator = random.Random(seed + 1_000)
    signals = [random_signal(generator, bars, index) for index in range(3, BAR_COUNT - 20, 5)]
    funding = [
        (BAR_START + timedelta(hours=8 * step), generator.uniform(-0.0003, 0.0003))
        for step in range(1, 10)
    ]
    return bars, signals, funding


def backtest(
    bars: Sequence[Bar],
    signals: Sequence[Signal],
    funding: FundingRates = (),
    *,
    invalidations: Sequence[Invalidation] = (),
    model_filter: ModelFilter | None = None,
    spec: BacktestSpec = SPEC,
) -> SimulationResult:
    markets = {BTC: SymbolMarket(CONTRACT, bars, funding)}
    return simulate(spec, markets, signals, invalidations, model_filter=model_filter)


def history(result: SimulationResult, moment: datetime, *, inclusive: bool = True) -> History:
    """`moment` 當下已經發生的一切：權益、已經出場的交易、持有中的部位到此為止的成交。"""

    def happened(time: datetime) -> bool:
        return time <= moment if inclusive else time < moment

    equity = tuple(point for point in result.equity if happened(point.time))
    closed = tuple(trade for trade in result.trades if happened(trade.exit_time))
    holding = tuple(
        (
            trade.setup_id,
            trade.entry_time,
            trade.entry_price,
            trade.contracts,
            tuple(fill for fill in trade.fills if happened(fill.time)),
        )
        for trade in result.trades
        if happened(trade.entry_time) and not happened(trade.exit_time)
    )
    return equity, closed, holding


# ---- 手寫訊號：撮合、決策與帳戶 ----
@pytest.mark.parametrize("seed", SEEDS)
def test_bars_after_a_moment_cannot_change_anything_before_it(seed: int) -> None:
    bars, signals, funding = scenario(seed)
    other = random_walk_bars(BAR_COUNT, seed=seed + 500)
    original = backtest(bars, signals, funding)

    for cut in CUTS:
        moment = bars[cut].close_time
        changed = backtest([*bars[: cut + 1], *other[cut + 1 :]], signals, funding)

        assert history(changed, moment) == history(original, moment), cut
        assert changed != original  # 換掉的未來確實會影響之後的結果

    assert len(original.trades) >= 5
    assert any(key.startswith("wait:") for key in original.decisions)


@pytest.mark.parametrize("seed", SEEDS)
def test_running_on_less_data_gives_the_same_history(seed: int) -> None:
    bars, signals, funding = scenario(seed)
    original = backtest(bars, signals, funding)

    for cut in CUTS:
        moment = bars[cut].close_time
        shorter = backtest(bars[: cut + 1], signals, funding)

        # 資料結束的那一刻會強制平倉，所以只比較那一刻之前
        expected = history(original, moment, inclusive=False)
        assert history(shorter, moment, inclusive=False) == expected, cut


@pytest.mark.parametrize("seed", SEEDS)
def test_later_funding_invalidations_and_scores_cannot_change_the_past(seed: int) -> None:
    bars, signals, funding = scenario(seed)
    generator = random.Random(seed + 2_000)
    scores = {signal.setup.setup_id: generator.random() for signal in signals}
    original = backtest(bars, signals, funding, model_filter=ModelFilter("m", 0.3, scores))

    for cut in CUTS:
        moment = bars[cut].close_time
        later = [signal.setup for signal in signals if signal.setup.detected_at > moment]
        changed_funding = [
            (time, rate if time <= moment else -5 * rate - 0.001) for time, rate in funding
        ]
        invalidations = [
            Invalidation(setup.setup_id, BTC, setup.detected_at + timedelta(minutes=15), "test")
            for setup in later
        ]
        changed_scores = {**scores, **{setup.setup_id: 0.0 for setup in later[::2]}}

        changed = backtest(
            bars,
            signals,
            changed_funding,
            invalidations=invalidations,
            model_filter=ModelFilter("m", 0.3, changed_scores),
        )

        assert history(changed, moment) == history(original, moment), cut


@pytest.mark.parametrize("seed", SEEDS)
def test_every_fill_happens_in_a_bar_that_opened_after_the_setup_was_detected(seed: int) -> None:
    bars, signals, funding = scenario(seed)

    result = backtest(bars, signals, funding)

    assert result.trades
    for trade in result.trades:
        # 成交時間是那一根的收盤：最早也要在成立之後一整根
        assert trade.entry_time >= trade.detected_at + M15.delta
        assert trade.fills[0].time == trade.entry_time
        assert all(fill.time >= trade.entry_time for fill in trade.fills)
        assert trade.exit_time >= trade.entry_time


def test_order_cannot_fill_in_the_bar_during_which_the_setup_was_detected() -> None:
    # Setup 在 00:06 成立（不在 15 分鐘的格線上）：00:00–00:15 那一根在它成立之前就開盤了
    rows = [(102.0, 103.0, 99.0, 101.0), (101.0, 102.0, 100.5, 101.5), (101.5, 102.0, 99.0, 101.0)]
    spec = make_spec()

    result = simulate(spec, {BTC: SymbolMarket(CONTRACT, ohlc_bars(rows))}, [make_signal(0.1)])

    (trade,) = result.trades
    assert trade.entry_time == BAR_START + timedelta(minutes=45)


def test_equity_curve_never_contains_a_point_from_the_future() -> None:
    bars, signals, funding = scenario(0)

    result = backtest(bars, signals, funding)

    times = [point.time for point in result.equity]
    assert times == sorted(set(times))
    assert times[-1] <= bars[-1].close_time


# ---- 整條路：規則引擎 → 特徵 → 決策 → 撮合 ----
FIVE_MINUTE_BARS = 4_500  # 1,500 根 15 分鐘 K 線，約 15 天
MODELS = ("sweep_mss_fvg", "order_block_retest", "breaker_retest", "ote_entry")
PIPELINE_CUTS = (1_800, 2_701, 3_602)  # 第幾根 5 分鐘 K 線；後兩個不在 15 分鐘 / 1 小時的格線上
PIPELINE_SPEC = make_spec(
    start=(BAR_START + timedelta(days=2)).isoformat(),
    end=(BAR_START + timedelta(days=15)).isoformat(),
    warmup_days=2,
    definitions=[
        make_definition(
            model,
            bias_timeframes=["1H"],
            optional=["htf_bias_aligned"],
            stop_loss={"buffer_atr": 0.1},
        ).to_dict()
        for model in MODELS
    ],
    regime=RegimeConfig(timeframe=H1).to_dict(),
    execution={**COSTS, "timeframe": "5m", "max_holding_bars": 48},
    management=MANAGEMENT,
    risk=RISK,
)


def pipeline(five: Sequence[Bar], spec: BacktestSpec = PIPELINE_SPEC) -> SimulationResult:
    quarter = aggregate_bars(five, M15, 3)
    series = {M15: quarter, H1: aggregate_bars(quarter, H1, 4)}
    found = generate_signals(BTC, series, spec=spec)
    markets = {BTC: SymbolMarket(CONTRACT, five)}
    return simulate(spec, markets, found.signals, found.invalidations)


@pytest.fixture(scope="module")
def five_minute_bars() -> list[Bar]:
    return random_walk_bars(FIVE_MINUTE_BARS, seed=23, timeframe=M5)


@pytest.fixture(scope="module")
def full_run(five_minute_bars: list[Bar]) -> SimulationResult:
    return pipeline(five_minute_bars)


def test_pipeline_produces_trades_to_compare(full_run: SimulationResult) -> None:
    assert len(full_run.trades) >= 10
    assert full_run.signals > len(full_run.trades)


@pytest.mark.parametrize("cut", PIPELINE_CUTS)
def test_pipeline_history_does_not_depend_on_bars_that_come_later(
    cut: int, five_minute_bars: list[Bar], full_run: SimulationResult
) -> None:
    moment = five_minute_bars[cut].close_time
    other = random_walk_bars(FIVE_MINUTE_BARS, seed=97, timeframe=M5)

    changed = pipeline([*five_minute_bars[: cut + 1], *other[cut + 1 :]])
    shorter = pipeline(five_minute_bars[: cut + 1])

    assert history(changed, moment) == history(full_run, moment)
    expected = history(full_run, moment, inclusive=False)
    assert history(shorter, moment, inclusive=False) == expected
    assert changed != full_run


def test_pipeline_is_reproducible(five_minute_bars: list[Bar], full_run: SimulationResult) -> None:
    assert pipeline(five_minute_bars) == full_run


def test_pipeline_ignores_everything_after_the_end(
    five_minute_bars: list[Bar], full_run: SimulationResult
) -> None:
    early_end = replace(PIPELINE_SPEC, end=BAR_START + timedelta(days=9))
    cut = next(
        index for index, bar in enumerate(five_minute_bars) if bar.close_time > early_end.end
    )

    with_future = pipeline(five_minute_bars, early_end)
    without_future = pipeline(five_minute_bars[:cut], early_end)

    assert with_future == without_future
    assert with_future.equity[-1].time <= early_end.end
