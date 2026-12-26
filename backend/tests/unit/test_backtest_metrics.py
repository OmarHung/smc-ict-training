"""回測的績效指標：用可以手算的交易與權益曲線檢查每一項，並確認算不出來的指標不會給數字。"""

import math
from datetime import datetime, timedelta

import numpy as np
import pytest

from app.core.bootstrap import block_length, bootstrap_mean
from app.core.trading import TradeDirection
from app.modules.backtesting.metrics import (
    MIN_TRADES_FOR_STATISTICS,
    NO_CLOSED_TRADES_NOTE,
    NO_TRADES_NOTE,
    REASON_FLAT,
    REASON_NO_CLOSED_TRADES,
    REASON_NO_DOWNSIDE,
    REASON_NO_DRAWDOWN,
    REASON_NO_LOSSES,
    REASON_NO_TRADES,
    REASON_TOO_SHORT,
    REASON_WIPED_OUT,
    average_r_interval,
    compute_metrics,
    cost_contribution,
    daily_returns,
    drawdown,
    monthly_returns,
    risk_ratios,
    streaks,
    trade_statistics,
    wilson_interval,
)
from app.modules.backtesting.simulator import SimulationResult
from app.modules.backtesting.types import EquityPoint, ExitReason
from tests.fixtures.backtest_results import INITIAL, START, curve, make_trade, result_of
from tests.fixtures.backtests import (
    FILL,
    QUIET,
    STOP_LOSS,
    TAKE_PROFIT,
    at,
    make_signal,
    make_spec,
    run,
)

pytestmark = pytest.mark.unit


# ---- 一組交易的統計 ----
class TestTradeStatistics:
    def test_counts_wins_losses_and_breakeven_by_net_result(self) -> None:
        stats = trade_statistics(
            [make_trade(200), make_trade(-100), make_trade(-50), make_trade(0)]
        )

        assert (stats["trades"], stats["wins"], stats["losses"], stats["breakeven"]) == (4, 1, 2, 1)
        assert stats["win_rate"] == pytest.approx(0.25)

    def test_trade_that_only_wins_before_costs_is_a_loss(self) -> None:
        stats = trade_statistics([make_trade(-1.0, gross=4.0, fees=5.0)])

        assert (stats["wins"], stats["losses"]) == (0, 1)
        assert stats["gross_profit_before_costs"] == pytest.approx(4.0)
        assert stats["net_profit"] == pytest.approx(-1.0)

    def test_profit_factor_is_gross_wins_over_gross_losses_after_costs(self) -> None:
        stats = trade_statistics(
            [make_trade(200), make_trade(100), make_trade(-100), make_trade(-50)]
        )

        assert stats["profit_factor"] == pytest.approx(2.0)

    def test_profit_factor_is_undefined_without_losses_and_zero_without_wins(self) -> None:
        assert trade_statistics([make_trade(200)])["profit_factor"] is None
        assert trade_statistics([make_trade(-200)])["profit_factor"] == 0.0

    def test_expectancy_and_average_r_are_means_per_trade(self) -> None:
        stats = trade_statistics([make_trade(200), make_trade(-100), make_trade(-100)])

        assert stats["expectancy"] == pytest.approx(0.0)
        assert stats["average_r"] == pytest.approx(0.0)
        assert stats["total_r"] == pytest.approx(0.0)
        assert stats["average_win_r"] == pytest.approx(2.0)
        assert stats["average_loss_r"] == pytest.approx(-1.0)

    def test_average_r_before_costs_is_reported_next_to_the_net_one(self) -> None:
        stats = trade_statistics([make_trade(90, fees=6, slippage=3, funding=1)])

        assert stats["average_r"] == pytest.approx(0.9)
        assert stats["average_r_before_costs"] == pytest.approx(1.0)
        assert (stats["fees"], stats["slippage"], stats["funding"]) == (6, 3, 1)

    def test_average_holding_time_is_in_seconds(self) -> None:
        stats = trade_statistics([make_trade(1, lasts=1.0), make_trade(1, lasts=3.0)])

        assert stats["average_holding_seconds"] == pytest.approx(7200.0)

    def test_empty_group_has_no_ratios(self) -> None:
        stats = trade_statistics([])

        assert stats["trades"] == 0
        assert stats["net_profit"] == 0
        for name in ("win_rate", "win_rate_interval", "profit_factor", "expectancy", "average_r"):
            assert stats[name] is None

    def test_small_samples_are_flagged(self) -> None:
        few = [make_trade(1)] * (MIN_TRADES_FOR_STATISTICS - 1)

        assert trade_statistics(few)["is_small_sample"]
        assert not trade_statistics([*few, make_trade(1)])["is_small_sample"]


class TestIntervals:
    def test_wilson_interval_matches_the_textbook_value(self) -> None:
        # 10 次裡 5 次：Wilson 95% 區間是 0.2366–0.7634
        interval = wilson_interval(5, 10)

        assert interval is not None
        assert interval["low"] == pytest.approx(0.2366, abs=1e-4)
        assert interval["high"] == pytest.approx(0.7634, abs=1e-4)

    def test_wilson_interval_stays_inside_zero_and_one(self) -> None:
        none, every = wilson_interval(0, 5), wilson_interval(5, 5)

        assert none is not None and every is not None
        assert none["low"] == 0.0 and 0.0 < none["high"] < 1.0
        assert every["high"] == 1.0 and 0.0 < every["low"] < 1.0

    def test_wilson_interval_narrows_with_more_trades(self) -> None:
        few, many = wilson_interval(5, 10), wilson_interval(500, 1000)

        assert few is not None and many is not None
        assert many["high"] - many["low"] < few["high"] - few["low"]

    def test_average_r_interval_uses_trades_in_closing_order(self) -> None:
        trades = [
            make_trade(net, hours=float(index), sequence=index)
            for index, net in enumerate([200, -100, 150, -100, -100, 300, -50, 120])
        ]

        interval = average_r_interval(trades[::-1])

        expected = bootstrap_mean(np.array([trade.r_net for trade in trades]))
        assert interval == expected
        assert interval["low"] < interval["mean"] < interval["high"]

    def test_single_trade_has_no_interval(self) -> None:
        assert average_r_interval([make_trade(100)]) is None
        assert average_r_interval([]) is None

    def test_two_trades_give_an_interval_with_some_width(self) -> None:
        # 區塊長度不可以等於樣本數：那樣每一輪都抽到全部的樣本，區間的寬度會是 0
        interval = bootstrap_mean(np.array([3.0, -1.0]))

        assert interval["mean"] == 1.0
        assert interval["low"] < 1.0 < interval["high"]

    @pytest.mark.parametrize(
        ("count", "expected"),
        [(1, 1), (2, 1), (3, 2), (8, 2), (9, 3), (27, 3), (28, 4), (64, 4), (1000, 10)],
    )
    def test_block_length_is_the_cube_root_rounded_up_and_shorter_than_the_sample(
        self, count: int, expected: int
    ) -> None:
        assert block_length(count) == expected


class TestStreaks:
    def test_longest_runs_of_wins_and_losses(self) -> None:
        nets = [100, 100, -50, -50, -50, 100, -50, 100, 100, 100, 100]

        assert streaks([make_trade(net) for net in nets]) == {
            "max_consecutive_wins": 4,
            "max_consecutive_losses": 3,
        }

    def test_breakeven_trade_ends_both_runs(self) -> None:
        nets = [100, 0, 100, -50, 0, -50]

        assert streaks([make_trade(net) for net in nets]) == {
            "max_consecutive_wins": 1,
            "max_consecutive_losses": 1,
        }

    def test_no_trades_means_no_runs(self) -> None:
        assert streaks([]) == {"max_consecutive_wins": 0, "max_consecutive_losses": 0}


# ---- 回撤 ----
class TestDrawdown:
    def test_largest_fall_from_a_previous_high(self) -> None:
        # 高點 11,000 → 低點 8,800：跌 20%；之後回到 9,900 還沒回復
        points = curve(10_500, 11_000, 9_900, 8_800, 9_900)

        worst = drawdown(points, INITIAL, START)

        assert worst["max_drawdown_pct"] == pytest.approx(20.0)
        assert worst["max_drawdown_amount"] == pytest.approx(2_200.0)
        assert worst["max_drawdown_peak_time"] == points[1].time
        assert worst["max_drawdown_trough_time"] == points[3].time
        assert worst["max_drawdown_recovered_at"] is None

    def test_recovery_is_the_first_return_to_the_previous_high(self) -> None:
        points = curve(11_000, 9_900, 10_500, 11_000, 12_000)

        worst = drawdown(points, INITIAL, START)

        assert worst["max_drawdown_pct"] == pytest.approx(10.0)
        assert worst["max_drawdown_recovered_at"] == points[3].time

    def test_drawdown_is_measured_from_the_starting_equity_too(self) -> None:
        worst = drawdown(curve(9_000, 9_500), INITIAL, START)

        assert worst["max_drawdown_pct"] == pytest.approx(10.0)
        assert worst["max_drawdown_peak_time"] == START

    def test_later_deeper_drawdown_replaces_an_earlier_recovered_one(self) -> None:
        points = curve(9_500, 10_000, 12_000, 9_000, 9_600)

        worst = drawdown(points, INITIAL, START)

        assert worst["max_drawdown_pct"] == pytest.approx(25.0)
        assert worst["max_drawdown_peak_time"] == points[2].time
        assert worst["max_drawdown_recovered_at"] is None

    def test_curve_that_never_falls_has_no_drawdown(self) -> None:
        worst = drawdown(curve(10_000, 10_100, 10_100), INITIAL, START)

        assert worst["max_drawdown_pct"] == 0.0
        assert worst["max_drawdown_trough_time"] is None

    def test_intraday_low_counts_even_if_the_day_closes_higher(self) -> None:
        points = curve(11_000, 9_900, 11_500, every=timedelta(hours=1))

        assert drawdown(points, INITIAL, START)["max_drawdown_pct"] == pytest.approx(10.0)


# ---- 每日報酬與比率 ----
class TestRiskRatios:
    @staticmethod
    def ratios(points: list[EquityPoint], *, days: float | None = None) -> dict:
        worst = drawdown(points, INITIAL, START)
        return risk_ratios(
            points,
            initial_equity=INITIAL,
            final_equity=points[-1].equity,
            max_drawdown_pct=worst["max_drawdown_pct"],
            days=len(points) if days is None else days,
        )

    def test_daily_returns_use_the_last_equity_of_each_utc_day(self) -> None:
        hourly = curve(*[10_000 + 10 * index for index in range(1, 49)], every=timedelta(hours=1))

        returns = daily_returns(hourly, INITIAL)

        # 第 24 個點在隔天 00:00 收盤，屬於第一天
        assert returns == pytest.approx([10_240 / 10_000 - 1, 10_480 / 10_240 - 1])

    def test_sharpe_and_sortino_are_annualised_from_daily_returns(self) -> None:
        values, equity = [], INITIAL
        for index in range(40):
            equity *= 1.01 if index % 2 == 0 else 0.995
            values.append(equity)
        returns = np.array([0.01, -0.005] * 20)

        ratios = self.ratios(curve(*values))

        sharpe = returns.mean() / returns.std(ddof=1) * math.sqrt(365)
        sortino = returns.mean() / math.sqrt(np.mean(np.minimum(returns, 0) ** 2)) * math.sqrt(365)
        assert ratios["sharpe"] == {"value": pytest.approx(sharpe), "reason": None}
        assert ratios["sortino"]["value"] == pytest.approx(sortino)

    def test_calmar_is_annualised_growth_over_max_drawdown(self) -> None:
        values, equity = [], INITIAL
        for index in range(40):
            equity *= 1.01 if index % 2 == 0 else 0.995
            values.append(equity)

        ratios = self.ratios(curve(*values))

        growth = (values[-1] / INITIAL) ** (365 / 40) - 1
        assert ratios["calmar"]["value"] == pytest.approx(growth / 0.005)

    def test_short_backtests_get_no_annualised_ratios(self) -> None:
        ratios = self.ratios(curve(*[INITIAL * 1.01**index for index in range(1, 30)]))

        for name in ("sharpe", "sortino", "calmar"):
            assert ratios[name] == {"value": None, "reason": REASON_TOO_SHORT}

    def test_flat_equity_has_no_sharpe(self) -> None:
        ratios = self.ratios(curve(*[INITIAL] * 40))

        assert ratios["sharpe"] == {"value": None, "reason": REASON_FLAT}
        assert ratios["sortino"] == {"value": None, "reason": REASON_NO_DOWNSIDE}
        assert ratios["calmar"] == {"value": None, "reason": REASON_NO_DRAWDOWN}

    def test_account_that_was_wiped_out_has_no_ratios(self) -> None:
        points = curve(*[INITIAL] * 20, -500.0, *[-500.0] * 19)

        ratios = self.ratios(points)

        assert ratios["sharpe"] == {"value": None, "reason": REASON_WIPED_OUT}


class TestMonthlyReturns:
    def test_each_month_is_measured_from_the_previous_month_end(self) -> None:
        # 起點 2026-03-02；三月底 11,000、四月底 9,900
        points = [
            EquityPoint(datetime(2026, 3, 20, tzinfo=START.tzinfo), 10_500, 10_500),
            EquityPoint(
                datetime(2026, 4, 1, tzinfo=START.tzinfo), 11_000, 11_000
            ),  # 三月的最後一刻
            EquityPoint(datetime(2026, 4, 15, tzinfo=START.tzinfo), 9_900, 9_900),
        ]
        trades = [
            make_trade(500, hours=24 * 17),
            make_trade(500, hours=24 * 29, lasts=23.0),
            make_trade(-1_100, hours=24 * 40),
        ]

        months = monthly_returns(points, trades, INITIAL)

        assert [item["month"] for item in months] == ["2026-03", "2026-04"]
        assert [item["return_pct"] for item in months] == pytest.approx([10.0, -10.0])
        assert [item["net_profit"] for item in months] == pytest.approx([1_000.0, -1_100.0])
        assert [item["trades"] for item in months] == [2, 1]

    def test_no_equity_points_means_no_months(self) -> None:
        assert monthly_returns([], [], INITIAL) == []


class TestCosts:
    def test_each_cost_is_reported_as_an_amount_and_a_share(self) -> None:
        trades = [
            make_trade(170, fees=10, slippage=15, funding=5),
            make_trade(-120, fees=10, slippage=5, funding=5),
        ]

        costs = cost_contribution(trades, INITIAL)

        assert (costs["fees"], costs["slippage"], costs["funding"], costs["total"]) == (
            20,
            20,
            10,
            50,
        )
        assert costs["fees_return_pct"] == pytest.approx(0.2)
        assert costs["total_return_pct"] == pytest.approx(0.5)
        assert costs["average_cost_r"] == pytest.approx(0.25)
        # 未扣成本的獲利 200 − 100 = 100，成本 50 吃掉一半
        assert costs["share_of_gross_profit_pct"] == pytest.approx(50.0)

    def test_share_of_gross_profit_is_undefined_when_there_is_no_gross_profit(self) -> None:
        costs = cost_contribution([make_trade(-110, fees=10)], INITIAL)

        assert costs["share_of_gross_profit_pct"] is None

    def test_funding_received_reduces_the_total_cost(self) -> None:
        costs = cost_contribution([make_trade(105, fees=5, funding=-10)], INITIAL)

        assert costs["total"] == pytest.approx(-5.0)


# ---- 整份績效 ----
class TestComputeMetrics:
    @staticmethod
    def metrics(result: SimulationResult, *, days: int = 2) -> dict:
        return compute_metrics(
            result, initial_equity=INITIAL, start=START, end=START + timedelta(days=days)
        )

    def test_real_backtest_reports_net_and_gross_side_by_side(self) -> None:
        spec = make_spec(execution={"maker_fee_pct": 0.02, "taker_fee_pct": 0.05})
        rows = [FILL, TAKE_PROFIT] + [QUIET] * 10 + [FILL, STOP_LOSS]
        result = run(rows, [make_signal(0.0), make_signal(3.0)], spec=spec)

        metrics = self.metrics(result)

        net = sum(trade.net_pnl for trade in result.trades)
        gross = sum(trade.gross_pnl for trade in result.trades)
        assert metrics["costs_included"] is True
        assert metrics["net_profit"] == pytest.approx(net)
        assert metrics["final_equity"] == pytest.approx(INITIAL + net)
        assert metrics["total_return_pct"] == pytest.approx(net / INITIAL * 100)
        assert metrics["total_return_before_costs_pct"] == pytest.approx(gross / INITIAL * 100)
        assert metrics["total_return_pct"] < metrics["total_return_before_costs_pct"]
        assert metrics["costs"]["total"] == pytest.approx(gross - net)
        assert (metrics["trades"], metrics["wins"], metrics["losses"]) == (2, 1, 1)
        assert metrics["long"]["trades"] == 2 and metrics["short"]["trades"] == 0

    def test_long_and_short_performance_are_separated(self) -> None:
        trades = [
            make_trade(200, direction=TradeDirection.LONG),
            make_trade(-100, direction=TradeDirection.SHORT),
            make_trade(-100, direction=TradeDirection.SHORT),
        ]

        metrics = self.metrics(result_of(trades, curve(10_200, 10_000)))

        assert metrics["long"]["net_profit"] == 200 and metrics["long"]["win_rate"] == 1.0
        assert metrics["short"]["net_profit"] == -200 and metrics["short"]["win_rate"] == 0.0

    def test_headline_numbers_of_a_hand_made_result(self) -> None:
        trades = [
            make_trade(200, hours=1, lasts=1),
            make_trade(-100, hours=3, lasts=2),
            make_trade(300, hours=6, lasts=6),
        ]

        metrics = self.metrics(
            result_of(trades, curve(10_200, 10_100, 10_400, every=timedelta(hours=6)))
        )

        assert metrics["net_profit"] == pytest.approx(400.0)
        assert metrics["win_rate"] == pytest.approx(2 / 3)
        assert metrics["profit_factor"] == pytest.approx(5.0)
        assert metrics["expectancy"] == pytest.approx(400 / 3)
        assert metrics["average_r"] == pytest.approx(4 / 3)
        assert (metrics["best_trade_r"], metrics["worst_trade_r"]) == (3.0, -1.0)
        assert metrics["average_holding_seconds"] == pytest.approx(3 * 3600)
        assert metrics["median_holding_seconds"] == pytest.approx(2 * 3600)
        assert metrics["max_consecutive_wins"] == 1
        assert metrics["max_drawdown_pct"] == pytest.approx(100 / 10_200 * 100)
        assert metrics["monthly_returns"][0]["return_pct"] == pytest.approx(4.0)
        assert metrics["days"] == 2

    def test_headline_numbers_follow_the_final_equity_when_positions_are_still_open(self) -> None:
        # 模擬交易還持有部位時：期末權益含未實現損益，交易統計仍然只算已經出場的交易
        trades = [make_trade(200, hours=1, lasts=1)]
        result = result_of(trades, curve(10_200, 10_050))

        metrics = compute_metrics(
            result,
            initial_equity=INITIAL,
            start=START,
            end=START + timedelta(days=2),
            final_equity=10_050,
        )

        assert metrics["final_equity"] == 10_050
        assert metrics["net_profit"] == pytest.approx(50.0)
        assert metrics["closed_net_profit"] == pytest.approx(200.0)
        assert metrics["total_return_pct"] == pytest.approx(0.5)
        assert (metrics["trades"], metrics["wins"], metrics["win_rate"]) == (1, 1, 1.0)

    def test_account_that_only_holds_a_position_is_not_described_as_having_no_trades(self) -> None:
        # 模擬交易持有部位、還沒有任何一筆出場：權益已經在變動，不能說「沒有任何交易」
        result = result_of([], curve(9_990))

        metrics = compute_metrics(
            result,
            initial_equity=INITIAL,
            start=START,
            end=START + timedelta(days=1),
            final_equity=9_990,
        )

        assert metrics["net_profit"] == pytest.approx(-10.0)
        assert metrics["warnings"] == [NO_CLOSED_TRADES_NOTE]
        assert metrics["unavailable"] == {
            "win_rate": REASON_NO_CLOSED_TRADES,
            "profit_factor": REASON_NO_CLOSED_TRADES,
        }
        assert "已經出場的交易" in NO_CLOSED_TRADES_NOTE
        assert "所有績效指標" not in NO_CLOSED_TRADES_NOTE

    def test_backtest_report_has_no_separate_figure_for_closed_trades(self) -> None:
        # 回測結束時部位都已經平倉：淨損益只有一個
        metrics = self.metrics(result_of([make_trade(200, hours=1, lasts=1)], curve(10_200)))

        assert metrics["net_profit"] == 200
        assert "closed_net_profit" not in metrics

    def test_backtest_without_trades_reports_nothing_as_a_number(self) -> None:
        metrics = self.metrics(run([QUIET, QUIET], []))

        assert metrics["trades"] == 0
        assert metrics["net_profit"] == 0.0
        assert metrics["win_rate"] is None and metrics["average_r"] is None
        assert metrics["average_r_interval"] is None
        assert metrics["unavailable"] == {
            "win_rate": REASON_NO_TRADES,
            "profit_factor": REASON_NO_TRADES,
        }
        assert metrics["sharpe"]["value"] is None
        assert metrics["warnings"] == [NO_TRADES_NOTE]
        assert "沒有任何交易" in NO_TRADES_NOTE

    def test_undefined_profit_factor_comes_with_a_reason(self) -> None:
        metrics = self.metrics(result_of([make_trade(200)], curve(10_200)))

        assert metrics["profit_factor"] is None
        assert metrics["unavailable"]["profit_factor"] == REASON_NO_LOSSES

    def test_few_trades_raise_a_warning(self) -> None:
        metrics = self.metrics(result_of([make_trade(200), make_trade(-100)], curve(10_100)))

        assert metrics["is_small_sample"]
        assert any("只有 2 筆交易" in note for note in metrics["warnings"])

    def test_enough_trades_raise_no_sample_warning(self) -> None:
        trades = [make_trade(10, hours=float(index)) for index in range(MIN_TRADES_FOR_STATISTICS)]

        metrics = self.metrics(result_of(trades, curve(10_300)))

        assert not metrics["is_small_sample"]
        assert metrics["warnings"] == []

    def test_forced_exits_halts_and_wipe_outs_are_called_out(self) -> None:
        trades = [make_trade(50, reason=ExitReason.END_OF_BACKTEST)]
        result = result_of(
            trades,
            curve(10_050),
            halted_at=at(5.0),
            depleted_at=at(9.0),
            exits_over_participation=3,
        )

        metrics = self.metrics(result)

        assert metrics["forced_exits"] == 1
        text = "\n".join(metrics["warnings"])
        assert "1 筆交易是回測結束時強制平倉" in text
        assert "最大回撤限制" in text and at(5.0).isoformat() in text
        assert "權益在" in text and "沒有模擬強制平倉" in text
        assert "3 次出場的張數超過" in text

    def test_stop_moves_retraced_within_their_bar_are_called_out(self) -> None:
        result = result_of([make_trade(50)], curve(10_050), stop_moves=7, stop_moves_retraced=3)

        metrics = self.metrics(result)

        assert (metrics["stop_moves"], metrics["stop_moves_retraced"]) == (7, 3)
        text = "\n".join(metrics["warnings"])
        assert "停損移動了 7 次" in text and "3 次" in text
        assert "即時" in text

    def test_stop_moves_that_were_never_retraced_raise_no_warning(self) -> None:
        result = result_of([make_trade(50)], curve(10_050), stop_moves=7, stop_moves_retraced=0)

        metrics = self.metrics(result)

        assert not any("停損移動" in note for note in metrics["warnings"])

    def test_equity_below_zero_is_called_out_as_a_number_without_liquidation(self) -> None:
        result = result_of([make_trade(-15_000)], curve(-5_000), depleted_at=at(9.0))

        metrics = self.metrics(result)

        assert metrics["total_return_pct"] == pytest.approx(-150.0)
        assert any("超過了起始資金" in note for note in metrics["warnings"])

    def test_decision_and_order_counts_are_carried_over(self) -> None:
        result = run([FILL, QUIET], [make_signal(0.0), make_signal(0.25)])

        metrics = self.metrics(result)

        assert metrics["signals"] == 2
        assert metrics["decisions"] == {"buy": 1, "wait:risk_limits:symbol_exposure": 1}
        assert metrics["orders"] == {"filled": 1}
