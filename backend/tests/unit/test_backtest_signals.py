"""回測的訊號：規則引擎的輸出怎麼變成回測的事件，以及整條路（偵測 → 決策 → 撮合）的結果。

情境沿用 Setup 引擎測試的「掃低之後向上轉向」：第 8 根收盤時成立一個多單 Setup
（進場 108、停損 104、停利 116）。
"""

from datetime import timedelta
from typing import Any

import pytest

from app.core.timeframes import Timeframe
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.signals import SymbolSignals, generate_signals
from app.modules.backtesting.simulator import SimulationResult, SymbolMarket, simulate
from app.modules.backtesting.types import ExitReason, OrderOutcome, Signal
from app.modules.datasets.builder import LabelSettings, build_symbol
from app.modules.datasets.regime import RegimeConfig
from app.modules.labels.types import LabelOutcome, LabelResult
from app.modules.setups.types import SetupStatus
from tests.fixtures.backtests import BTC, CONTRACT, make_spec, only_trade
from tests.fixtures.bars import BAR_START, close_time, ohlc_bars
from tests.fixtures.setups import LONG_REVERSAL, SMALL, Row, make_definition

pytestmark = pytest.mark.unit

M15 = Timeframe.M15
# 回到 FVG 成交（進場 108），再漲到停利 116
AFTERMATH: list[Row] = [
    (109.6, 109.8, 107.5, 108.2),  # 12：跌破 108 → 成交
    (108.2, 112.0, 108.0, 111.5),  # 13
    (111.5, 116.5, 111.0, 116.0),  # 14：越過 116 → 停利
    (116.0, 116.4, 115.0, 115.5),
]
# 還沒成交就出現反方向的 MSS：第 14 根收盤時 Setup 失效
INVALIDATED: list[Row] = [
    (109.6, 109.7, 108.4, 108.5),  # 12：Swing Low 108.4 之後會被跌破
    (108.5, 109.4, 108.3, 109.2),  # 13
    (109.2, 109.3, 101.0, 101.5),  # 14：向下的 Displacement，跌破結構 → 反方向的 MSS
    (101.5, 102.0, 100.0, 100.5),
]
ROWS = [*LONG_REVERSAL, *AFTERMATH]
REGIME = RegimeConfig(
    timeframe=M15, trend_period=4, trend_threshold=0.5, volatility_period=2, volatility_baseline=6
)


def spec_for(**changes: Any) -> BacktestSpec:
    settings: dict[str, Any] = {
        "definitions": [make_definition("sweep_mss_fvg").to_dict()],
        "smc_configs": {"15m": SMALL.to_dict()},
        "regime": REGIME.to_dict(),
        "end": "2026-03-03T00:00:00Z",
        **changes,
    }
    return make_spec(**settings)


def signals_for(rows: list[Row] = ROWS, **changes: Any) -> SymbolSignals:
    return generate_signals(BTC, {M15: ohlc_bars(rows)}, spec=spec_for(**changes))


def sweep_signal(found: SymbolSignals) -> Signal:
    (signal,) = [item for item in found.signals if item.setup.detected_at == close_time(8)]
    return signal


def backtest(rows: list[Row] = ROWS, **changes: Any) -> SimulationResult:
    spec = spec_for(**changes)
    bars = ohlc_bars(rows)
    found = generate_signals(BTC, {M15: bars}, spec=spec)
    return simulate(spec, {BTC: SymbolMarket(CONTRACT, bars)}, found.signals, found.invalidations)


def label_for(rows: list[Row]) -> LabelResult:
    """資料集對同一段行情、同一個 Setup 產生的標籤（不計成本）。"""
    spec = spec_for()
    built = build_symbol(
        BTC,
        {M15: ohlc_bars(rows)},
        definitions=spec.definitions,
        configs=spec.smc_configs,
        regime=spec.regime,
        label=LabelSettings(cost_per_side_pct=0.0),
        start=spec.start,
        end=spec.end,
    )
    (sample,) = [item for item in built.samples if item.setup.detected_at == close_time(8)]
    assert sample.label is not None
    return sample.label


# ---- 訊號 ----
def test_detected_setup_becomes_a_signal_with_what_was_known_at_detection() -> None:
    signal = sweep_signal(signals_for())

    assert signal.setup.status is SetupStatus.VALID
    assert (signal.setup.entry_price, signal.setup.stop_loss, signal.setup.take_profit) == (
        108.0,
        104.0,
        116.0,
    )
    assert signal.features is not None
    assert signal.features["risk_reward"] == pytest.approx(2.0)


def test_signals_match_the_samples_the_dataset_builds_from_the_same_bars() -> None:
    spec = spec_for()
    built = build_symbol(
        BTC,
        {M15: ohlc_bars(ROWS)},
        definitions=spec.definitions,
        configs=spec.smc_configs,
        regime=spec.regime,
        label=LabelSettings(),
        start=spec.start,
        end=spec.end,
    )

    found = signals_for()

    assert [item.setup.setup_id for item in found.signals] == [
        sample.setup.setup_id for sample in built.samples
    ]
    for signal, sample in zip(found.signals, built.samples, strict=True):
        assert signal.features == sample.features
        assert signal.regime == sample.regime
        assert signal.sessions == sample.sessions
    assert found.bars_processed == built.bars_processed


def test_invalidation_is_a_separate_event_and_not_part_of_the_signal() -> None:
    found = signals_for([*LONG_REVERSAL, *INVALIDATED])

    signal = sweep_signal(found)
    (event,) = [item for item in found.invalidations if item.setup_id == signal.setup.setup_id]
    assert signal.setup.invalidated_at is None
    assert signal.setup.invalidation_reason is None
    assert signal.setup.entry_deadline == signal.setup.expires_at
    assert (event.symbol, event.at, event.reason) == (BTC, close_time(14), "opposite_mss")


def test_signal_is_the_same_whether_or_not_the_setup_is_invalidated_later() -> None:
    survives = sweep_signal(signals_for([*LONG_REVERSAL, *AFTERMATH]))
    invalidated = sweep_signal(signals_for([*LONG_REVERSAL, *INVALIDATED]))

    assert survives == invalidated


def test_rejected_setup_is_a_signal_without_features() -> None:
    strict = make_definition("sweep_mss_fvg", required=["swept_major_liquidity"])

    signal = sweep_signal(signals_for(definitions=[strict.to_dict()]))

    assert signal.setup.status is SetupStatus.REJECTED
    assert signal.features is None


def test_only_setups_detected_inside_the_range_become_signals() -> None:
    after = signals_for(start=(close_time(8) + timedelta(minutes=15)).isoformat())
    before = signals_for(end=close_time(8).isoformat())

    assert all(item.setup.detected_at != close_time(8) for item in after.signals)
    assert before.signals == ()


def test_setup_detected_exactly_at_the_end_is_included_only_when_asked() -> None:
    # 模擬交易處理到 Setup 成立的那一刻：這個 Setup 要做決策，它的進場單留給之後的 K 線
    end = close_time(8).isoformat()

    backtest_view = generate_signals(BTC, {M15: ohlc_bars(ROWS)}, spec=spec_for(end=end))
    session_view = generate_signals(
        BTC, {M15: ohlc_bars(ROWS)}, spec=spec_for(end=end), includes_end=True
    )

    assert backtest_view.signals == ()
    assert session_view.signals == (sweep_signal(signals_for()),)


def test_including_the_end_still_ignores_bars_closing_after_it() -> None:
    end = close_time(8).isoformat()

    cut = generate_signals(
        BTC, {M15: ohlc_bars(ROWS[:9])}, spec=spec_for(end=end), includes_end=True
    )
    full = generate_signals(BTC, {M15: ohlc_bars(ROWS)}, spec=spec_for(end=end), includes_end=True)

    assert cut == full
    assert full.bars_processed == {M15: 9}
    assert full.invalidations == ()


def test_bars_closing_after_the_end_are_not_processed() -> None:
    end = close_time(9)

    cut = signals_for(ROWS[:10], end=end.isoformat())
    full = signals_for(ROWS, end=end.isoformat())

    assert cut == full
    assert full.bars_processed == {M15: 10}


def test_signals_are_ordered_by_detection_time() -> None:
    found = signals_for()

    moments = [item.setup.detected_at for item in found.signals]
    assert moments == sorted(moments)


# ---- 偵測 → 決策 → 撮合 ----
def test_detected_setup_is_traded_from_entry_to_target() -> None:
    result = backtest()
    trade = only_trade(result)

    assert trade.detected_at == close_time(8)
    assert trade.entry_time == close_time(12)
    assert (trade.entry_price, trade.exit_price) == (108.0, 116.0)
    assert trade.exit_time == close_time(14)
    assert trade.exit_reason is ExitReason.TAKE_PROFIT
    assert trade.r_gross == pytest.approx(2.0)
    assert trade.definition == "sweep_mss_fvg_test"


def test_backtest_and_dataset_label_agree_on_the_outcome() -> None:
    label = label_for(ROWS)

    trade = only_trade(backtest())

    assert label.outcome is LabelOutcome.TP_FIRST
    assert (trade.entry_time, trade.exit_time) == (label.entry_time, label.exit_time)
    assert trade.exit_price == label.exit_price
    assert trade.r_gross == pytest.approx(label.realized_r)


def test_order_resting_in_the_market_is_filled_by_the_bar_that_invalidates_the_setup() -> None:
    # 第 14 根先跌破進場價 108、再跌破停損 104，收盤時才知道 Setup 失效：
    # 限價單一直掛在交易所，失效的消息來不及取消它。標籤的判定也是這樣
    rows = [*LONG_REVERSAL, *INVALIDATED]
    label = label_for(rows)

    result = backtest(rows)
    trade = only_trade(result)

    assert label.outcome is LabelOutcome.SL_FIRST
    assert trade.exit_reason is ExitReason.STOP_LOSS
    assert trade.entry_time == trade.exit_time == close_time(14) == label.exit_time
    assert trade.exit_price == label.exit_price == 104.0
    assert result.orders == {OrderOutcome.FILLED.value: 1}


def test_setup_the_rules_rejected_is_never_traded() -> None:
    strict = make_definition("sweep_mss_fvg", required=["swept_major_liquidity"])

    result = backtest(definitions=[strict.to_dict()])

    assert result.trades == ()
    assert result.decisions.get("reject:setup_rules", 0) >= 1
    assert "buy" not in result.decisions


def test_backtest_only_uses_bars_inside_the_range() -> None:
    # 回測在第 13 根收盤時結束：部位已經成交，以當時的收盤價強制平倉
    result = backtest(end=close_time(13).isoformat())
    trade = only_trade(result)

    assert trade.exit_reason is ExitReason.END_OF_BACKTEST
    assert trade.exit_time == close_time(13)
    assert trade.exit_price == 111.5
    assert result.equity[-1].time == close_time(13)
    assert result.equity[0].time > BAR_START
