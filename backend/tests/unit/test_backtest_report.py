"""回測的報表：分組績效、壓縮之後的權益曲線、AI 過濾與純規則策略的比較、結果的雜湊。"""

import random
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core.trading import TradeDirection
from app.modules.backtesting.config import MIN_TRADES_FOR_STATISTICS
from app.modules.backtesting.curve import MAX_CURVE_POINTS, equity_curve
from app.modules.backtesting.report import (
    MIN_GROUP_FOR_VERDICT,
    Verdict,
    breakdowns,
    compare_with_baseline,
    result_checksum,
    selection_lift,
)
from app.modules.backtesting.simulator import ModelFilter, SimulationResult
from app.modules.backtesting.types import EquityPoint, ExitReason, Trade
from app.modules.datasets.regime import Regime, TrendRegime, VolatilityRegime
from tests.fixtures.backtest_results import INITIAL, START, curve, make_trade, result_of
from tests.fixtures.backtests import (
    ETH,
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

BEAR_HIGH = Regime(TrendRegime.BEAR, VolatilityRegime.HIGH, 0.7, 2.0)
UNKNOWN_REGIME = Regime(None, None, None, None)


def group(rows: list[dict], dimension: str) -> dict[str, dict]:
    return {row["key"]: row for row in rows if row["dimension"] == dimension}


# ---- 分組績效 ----
class TestBreakdowns:
    def test_trades_are_grouped_along_every_dimension(self) -> None:
        trades = [
            make_trade(200, hours=1, sessions=("london",)),
            make_trade(-100, hours=2, direction=TradeDirection.SHORT, symbol=ETH, regime=BEAR_HIGH),
            make_trade(-100, hours=3, reason=ExitReason.STOP_LOSS, definition="ob_retest_1h"),
        ]

        rows = breakdowns(trades)

        assert {row["dimension"] for row in rows} == {
            "direction",
            "symbol",
            "definition",
            "session",
            "trend",
            "volatility",
            "month",
            "exit_reason",
        }
        assert group(rows, "direction")["long"]["trades"] == 2
        assert group(rows, "direction")["short"]["net_profit"] == -100
        assert group(rows, "symbol")[ETH]["trades"] == 1
        assert group(rows, "definition")["ob_retest_1h"]["win_rate"] == 0.0
        assert group(rows, "trend")["bear_trend"]["trades"] == 1
        assert group(rows, "volatility")["high_volatility"]["trades"] == 1
        assert group(rows, "exit_reason")["stop_loss"]["average_r"] == pytest.approx(-1.0)
        assert group(rows, "month")["2026-03"]["trades"] == 3

    def test_trade_in_overlapping_sessions_counts_in_each_of_them(self) -> None:
        trades = [
            make_trade(200, sessions=("london", "new_york")),
            make_trade(-100, sessions=("new_york",)),
            make_trade(50, sessions=()),
        ]

        sessions = group(breakdowns(trades), "session")

        assert sessions["london"]["trades"] == 1
        assert sessions["new_york"]["trades"] == 2
        assert sessions["new_york"]["net_profit"] == 100
        assert sessions["none"]["trades"] == 1

    def test_unknown_market_regime_gets_its_own_group(self) -> None:
        rows = breakdowns([make_trade(100, regime=UNKNOWN_REGIME)])

        assert group(rows, "trend")["unknown"]["trades"] == 1
        assert group(rows, "volatility")["unknown"]["trades"] == 1

    def test_month_is_the_month_the_trade_was_entered(self) -> None:
        trades = [make_trade(100, hours=24 * 29, lasts=24 * 5)]  # 3/31 進場、4/5 出場

        assert list(group(breakdowns(trades), "month")) == ["2026-03"]

    def test_every_group_carries_the_small_sample_flag(self) -> None:
        rows = breakdowns(
            [make_trade(100)] * MIN_TRADES_FOR_STATISTICS + [make_trade(1, symbol=ETH)]
        )

        symbols = group(rows, "symbol")
        assert not symbols["BTC-USDT-SWAP"]["is_small_sample"]
        assert symbols[ETH]["is_small_sample"]

    def test_groups_are_listed_in_a_stable_order(self) -> None:
        trades = [make_trade(1, symbol=ETH), make_trade(1)]

        keys = [row["key"] for row in breakdowns(trades) if row["dimension"] == "symbol"]

        assert keys == sorted(keys)
        assert breakdowns(trades) == breakdowns(trades[::-1])

    def test_no_trades_means_no_groups(self) -> None:
        assert breakdowns([]) == []


# ---- 權益曲線 ----
class TestEquityCurve:
    def test_curve_starts_at_the_initial_equity(self) -> None:
        points = equity_curve(curve(10_100, 10_050), INITIAL, START)

        assert (points[0].time, points[0].equity, points[0].drawdown_pct) == (START, INITIAL, 0.0)
        assert [point.equity for point in points[1:]] == [10_100, 10_050]

    def test_short_curves_are_kept_point_for_point(self) -> None:
        every = timedelta(minutes=5)
        raw = curve(*[INITIAL + index for index in range(500)], every=every)

        points = equity_curve(raw, INITIAL, START)

        assert len(points) == 501
        assert [point.time for point in points[1:]] == [point.time for point in raw]

    def test_long_curves_are_compressed_without_losing_the_lows(self) -> None:
        # 一年的 5 分鐘 K 線：約 105,000 點。中間有一根跌到 7,000
        values = [10_000.0 + (index % 7) for index in range(105_000)]
        values[40_000] = 7_000.0
        raw = curve(*values, every=timedelta(minutes=5))

        points = equity_curve(raw, INITIAL, START)

        assert len(points) <= MAX_CURVE_POINTS + 1
        assert min(point.equity_low for point in points) == 7_000.0
        assert max(point.drawdown_pct for point in points) == pytest.approx(
            (10_006 - 7_000) / 10_006 * 100
        )
        assert points[-1].time == raw[-1].time
        assert points[-1].equity == raw[-1].equity

    def test_each_point_keeps_the_last_balance_of_its_bucket(self) -> None:
        raw = [
            EquityPoint(START + timedelta(minutes=5 * (index + 1)), 10_000.0 + index, 9_990.0)
            for index in range(3_000)  # 超過 2,000 點 → 改用 15 分鐘一段
        ]

        points = equity_curve(raw, INITIAL, START)

        assert points[1].time == START + timedelta(minutes=15)
        assert points[1].balance == 10_002.0
        assert len(points) == 1_001

    def test_no_bars_gives_only_the_starting_point(self) -> None:
        assert len(equity_curve([], INITIAL, START)) == 1


# ---- 與純規則策略比較 ----
def compare(
    baseline: SimulationResult,
    filtered: SimulationResult,
    *,
    out_of_sample_from: datetime | None,
    in_sample_from: datetime | None = None,
    approved: set[str] | None = None,
) -> dict[str, Any]:
    """比較兩個策略。沒有另外指定時，模型核准的就是「過濾之後有交易到」的那些 Setup。"""
    wanted = {trade.setup_id for trade in filtered.trades} if approved is None else approved
    return compare_with_baseline(
        baseline,
        filtered,
        approves=wanted.__contains__,
        out_of_sample_from=out_of_sample_from,
        in_sample_from=in_sample_from,
    )


def trades_with(nets: list[float], *, start_hour: float = 1.0) -> list[Trade]:
    return [
        make_trade(
            net, hours=start_hour + index, sequence=index + 1, setup_id=f"s{start_hour}-{index}"
        )
        for index, net in enumerate(nets)
    ]


def keep(trades: list[Trade], wanted: list[bool]) -> list[Trade]:
    return [trade for trade, is_wanted in zip(trades, wanted, strict=True) if is_wanted]


class TestComparison:
    def test_filter_that_removes_the_losers_is_an_improvement(self) -> None:
        nets = [200.0, -100.0] * 30
        baseline = trades_with(nets)
        filtered = keep(baseline, [net > 0 for net in nets])

        report = compare(result_of(baseline), result_of(filtered), out_of_sample_from=START)
        scope = report["out_of_sample"]

        assert scope["baseline"]["trades"] == 60 and scope["filtered"]["trades"] == 30
        assert (scope["kept"], scope["removed"]["trades"], scope["added"]) == (30, 30, 0)
        assert scope["removed"]["average_r"] == pytest.approx(-1.0)
        assert scope["average_r_change"] == pytest.approx(2.0 - 0.5)
        assert scope["net_profit_change"] == pytest.approx(3_000.0)
        assert scope["selection_lift"]["mean"] == pytest.approx(1.5)
        assert scope["selection_lift"]["low"] > 0
        assert scope["verdict"] == Verdict.IMPROVED.value
        assert report["evidence"] == "out_of_sample"
        assert report["verdict"] == Verdict.IMPROVED.value
        assert report["warnings"] == []

    def test_backtest_entirely_out_of_sample_gives_the_same_verdict_for_the_whole_range(
        self,
    ) -> None:
        nets = [200.0, -100.0] * 30
        baseline = trades_with(nets)
        filtered = keep(baseline, [net > 0 for net in nets])

        report = compare(result_of(baseline), result_of(filtered), out_of_sample_from=START)

        assert report["all"]["verdict"] == Verdict.IMPROVED.value
        assert report["in_sample_baseline_trades"] == 0
        assert report["in_sample_filtered_trades"] == 0

    def test_filter_that_removes_the_winners_is_worse(self) -> None:
        nets = [200.0, -100.0] * 30
        baseline = trades_with(nets)
        filtered = keep(baseline, [net < 0 for net in nets])

        scope = compare(result_of(baseline), result_of(filtered), out_of_sample_from=START)[
            "out_of_sample"
        ]

        assert scope["selection_lift"]["high"] < 0
        assert scope["verdict"] == Verdict.WORSE.value

    def test_filter_that_picks_at_random_is_inconclusive(self) -> None:
        generator = random.Random(7)
        nets = [generator.choice((200.0, -100.0)) for _ in range(120)]
        baseline = trades_with(nets)
        # 丟銅板決定留不留：與結果無關
        filtered = keep(baseline, [generator.random() < 0.5 for _ in nets])

        scope = compare(result_of(baseline), result_of(filtered), out_of_sample_from=START)[
            "out_of_sample"
        ]

        assert scope["selection_lift"]["low"] < 0 < scope["selection_lift"]["high"]
        assert scope["verdict"] == Verdict.INCONCLUSIVE.value

    def test_coin_flip_filter_is_rarely_declared_better_or_worse(self) -> None:
        # 95% 的信賴區間：與結果無關的挑選，大約 5% 的機率被誤判成有差別。
        # 一次比較好幾個模型時，至少一個被誤判的機率會更高（見 BACKTESTING.md）
        verdicts: Counter[str] = Counter()
        for seed in range(200):
            generator = random.Random(seed)
            baseline = trades_with([generator.choice((200.0, -100.0)) for _ in range(60)])
            filtered = keep(baseline, [generator.random() < 0.5 for _ in baseline])
            report = compare(result_of(baseline), result_of(filtered), out_of_sample_from=START)
            verdicts[report["out_of_sample"]["verdict"]] += 1

        mistaken = verdicts[Verdict.IMPROVED.value] + verdicts[Verdict.WORSE.value]
        assert mistaken <= 20  # 5% 的兩倍以內
        assert verdicts[Verdict.INCONCLUSIVE.value] >= 170

    def test_too_few_trades_give_no_verdict_even_if_the_numbers_look_great(self) -> None:
        nets = [200.0, -100.0] * 10  # 20 筆，不到 30
        baseline = trades_with(nets)
        filtered = keep(baseline, [net > 0 for net in nets])

        scope = compare(result_of(baseline), result_of(filtered), out_of_sample_from=START)[
            "out_of_sample"
        ]

        assert scope["average_r_change"] > 0
        assert scope["verdict"] == Verdict.INSUFFICIENT_DATA.value

    def test_too_few_removed_trades_give_no_verdict(self) -> None:
        nets = [200.0, -100.0] * 30
        baseline = trades_with(nets)
        wanted = [True] * len(nets)
        for index in range(1, 2 * (MIN_GROUP_FOR_VERDICT - 1), 2):
            wanted[index] = False  # 只拿掉 9 筆虧損

        scope = compare(
            result_of(baseline), result_of(keep(baseline, wanted)), out_of_sample_from=START
        )["out_of_sample"]

        assert scope["removed"]["trades"] == MIN_GROUP_FOR_VERDICT - 1
        assert scope["verdict"] == Verdict.INSUFFICIENT_DATA.value

    def test_filter_that_removes_everything_gives_no_verdict(self) -> None:
        baseline = trades_with([200.0, -100.0] * 30)

        scope = compare(result_of(baseline), result_of([]), out_of_sample_from=START)[
            "out_of_sample"
        ]

        assert scope["filtered"]["trades"] == 0
        assert scope["selection_lift"] is None
        assert scope["average_r_change"] is None
        assert scope["verdict"] == Verdict.INSUFFICIENT_DATA.value

    def test_in_sample_trades_are_excluded_from_the_evidence(self) -> None:
        # 前 60 筆在模型看過的期間：模型在那裡「完美」；之後 60 筆它其實是亂挑的
        seen = trades_with([200.0, -100.0] * 30, start_hour=1.0)
        generator = random.Random(3)
        unseen = trades_with(
            [generator.choice((200.0, -100.0)) for _ in range(60)], start_hour=100.0
        )
        cutoff = at(99.0)
        filtered = [
            *keep(seen, [trade.net_pnl > 0 for trade in seen]),
            *keep(unseen, [generator.random() < 0.5 for _ in unseen]),
        ]

        report = compare(
            result_of([*seen, *unseen]), result_of(filtered), out_of_sample_from=cutoff
        )

        # 整段回測的數字很漂亮，但那是模型看過答案的期間：不對它下結論
        assert report["all"]["selection_lift"]["low"] > 0
        assert report["all"]["verdict"] is None
        assert report["out_of_sample"]["verdict"] == Verdict.INCONCLUSIVE.value
        assert report["verdict"] == Verdict.INCONCLUSIVE.value
        assert report["out_of_sample"]["baseline"]["trades"] == 60
        assert report["evidence"] == "out_of_sample"
        assert report["in_sample_baseline_trades"] == 60
        assert report["in_sample_filtered_trades"] == 30
        assert any(
            "30 筆交易" in note and "60 筆交易" in note and "高估" in note
            for note in report["warnings"]
        )

    def test_backtest_entirely_in_sample_is_not_evidence(self) -> None:
        nets = [200.0, -100.0] * 30
        baseline = trades_with(nets)
        filtered = keep(baseline, [net > 0 for net in nets])

        report = compare(result_of(baseline), result_of(filtered), out_of_sample_from=at(10_000.0))

        assert report["all"]["verdict"] is None
        assert report["verdict"] == Verdict.INSUFFICIENT_DATA.value
        assert report["evidence"] is None
        assert report["out_of_sample"]["baseline"]["trades"] == 0
        assert any(
            "兩個策略都沒有任何交易" in note and "不能當作模型有效或無效的證據" in note
            for note in report["warnings"]
        )

    def test_filtered_strategy_that_trades_only_what_the_model_has_seen_is_flagged(self) -> None:
        # 純規則策略沒有交易（例如一開始就被風險限制擋下），過濾之後的交易全部在樣本內
        seen = trades_with([200.0] * 40)

        report = compare(result_of([]), result_of(seen), out_of_sample_from=at(10_000.0))

        assert report["in_sample_baseline_trades"] == 0
        assert report["in_sample_filtered_trades"] == 40
        assert report["all"]["verdict"] is None
        assert any("40 筆交易" in note and "高估" in note for note in report["warnings"])

    def test_baseline_that_stopped_trading_before_the_unseen_period_cannot_be_compared(
        self,
    ) -> None:
        # 真實資料上發生過：純規則策略在樣本內就觸發最大回撤限制，樣本外只剩過濾之後的策略在交易
        seen = trades_with([-100.0] * 40, start_hour=1.0)
        unseen = trades_with([200.0, -100.0] * 20, start_hour=100.0)
        halted_at = at(50.0)

        report = compare(
            result_of(seen, halted_at=halted_at),
            result_of([*seen[:5], *unseen]),
            out_of_sample_from=at(99.0),
        )

        assert report["out_of_sample"]["baseline"]["trades"] == 0
        assert report["out_of_sample"]["filtered"]["trades"] == 40
        assert report["out_of_sample"]["added"] == 40
        assert report["verdict"] == Verdict.INSUFFICIENT_DATA.value
        assert report["evidence"] is None
        note = next(text for text in report["warnings"] if "沒有可以比較的對象" in text)
        assert "純規則策略在樣本外的期間沒有任何交易" in note
        assert halted_at.isoformat() in note and "最大回撤" in note
        assert at(99.0).isoformat() in note

    def test_too_few_unseen_trades_are_reported_with_their_counts(self) -> None:
        seen = trades_with([200.0, -100.0] * 30, start_hour=1.0)
        unseen = trades_with([200.0, -100.0] * 6, start_hour=100.0)

        report = compare(
            result_of([*seen, *unseen]),
            result_of([*seen[::2], *unseen[::2]]),
            out_of_sample_from=at(99.0),
        )

        assert report["verdict"] == Verdict.INSUFFICIENT_DATA.value
        assert report["evidence"] == "out_of_sample"
        note = next(text for text in report["warnings"] if "太少" in text)
        assert "12 筆" in note and "6 筆" in note
        assert str(MIN_TRADES_FOR_STATISTICS) in note and str(MIN_GROUP_FOR_VERDICT) in note

    def test_setups_detected_before_the_seen_period_are_out_of_sample(self) -> None:
        # 整段回測都在模型的訓練資料之前：模型沒有看過這些交易的結果
        nets = [200.0, -100.0] * 30
        baseline = trades_with(nets)
        filtered = keep(baseline, [net > 0 for net in nets])
        seen_from, seen_until = at(1_000.0), at(2_000.0)

        report = compare(
            result_of(baseline),
            result_of(filtered),
            out_of_sample_from=seen_until,
            in_sample_from=seen_from,
        )

        assert report["in_sample_from"] == seen_from
        assert report["out_of_sample_from"] == seen_until
        assert report["out_of_sample"]["baseline"]["trades"] == 60
        assert (report["in_sample_baseline_trades"], report["in_sample_filtered_trades"]) == (0, 0)
        assert report["evidence"] == "out_of_sample"
        assert report["verdict"] == report["all"]["verdict"] == Verdict.IMPROVED.value
        assert (report["earlier_baseline_trades"], report["earlier_filtered_trades"]) == (60, 30)

    def test_evidence_from_before_the_training_data_is_reported_as_a_backward_test(self) -> None:
        nets = [200.0, -100.0] * 30
        baseline = trades_with(nets)
        seen_from = at(1_000.0)

        report = compare(
            result_of(baseline),
            result_of(baseline[::2]),
            out_of_sample_from=at(2_000.0),
            in_sample_from=seen_from,
        )

        (note,) = report["warnings"]
        assert "60 筆交易有 60 筆" in note and "30 筆交易有 30 筆" in note
        assert seen_from.isoformat() in note
        assert "往回測" in note and "不是「當時照著做會怎樣」" in note

    def test_which_side_a_setup_falls_on_does_not_depend_on_how_its_trade_ended(self) -> None:
        # 同一刻成立的兩個 Setup，一筆很快停損、一筆抱到看過的期間開始之後才出場：
        # 分類只看成立的時刻（成立當下就知道的事），不然「出場得快的」會被挑進證據裡
        quick_loss = make_trade(-100.0, hours=9.0, lasts=0.5, setup_id="quick")
        slow_win = make_trade(200.0, hours=9.0, lasts=48.0, setup_id="slow")
        seen = make_trade(200.0, hours=12.0, setup_id="seen")

        report = compare(
            result_of([quick_loss, slow_win, seen]),
            result_of([quick_loss, slow_win, seen]),
            out_of_sample_from=at(1_000.0),
            in_sample_from=at(10.0),
        )

        assert report["out_of_sample"]["baseline"]["trades"] == 2
        assert (report["in_sample_baseline_trades"], report["in_sample_filtered_trades"]) == (1, 1)
        assert report["all"]["verdict"] is None

    def test_setup_detected_exactly_when_the_seen_period_starts_is_seen(self) -> None:
        on_the_line = make_trade(200.0, hours=10.25)  # Setup 在進場前 15 分鐘成立
        just_before = make_trade(200.0, hours=10.0, setup_id="before")

        report = compare(
            result_of([just_before, on_the_line]),
            result_of([just_before, on_the_line]),
            out_of_sample_from=at(1_000.0),
            in_sample_from=at(10.0),
        )

        assert report["in_sample_baseline_trades"] == 1
        assert report["out_of_sample"]["baseline"]["trades"] == 1

    def test_backward_test_is_reported_even_if_only_the_filtered_strategy_traded_it(self) -> None:
        # 純規則策略在訓練資料之前沒有交易（例如部位被別的單占住），過濾之後的策略有
        later = trades_with([200.0, -100.0] * 20, start_hour=200.0)
        earlier = trades_with([200.0] * 3, start_hour=1.0)

        report = compare(
            result_of(later),
            result_of([*earlier, *later[::2]]),
            out_of_sample_from=at(199.0),
            in_sample_from=at(99.0),
        )

        assert (report["earlier_baseline_trades"], report["earlier_filtered_trades"]) == (0, 3)
        backward = next(note for note in report["warnings"] if "往回測" in note)
        assert "40 筆交易有 0 筆" in backward and "23 筆交易有 3 筆" in backward

    def test_evidence_pools_the_periods_before_and_after_what_the_model_saw(self) -> None:
        before = trades_with([200.0, -100.0] * 20, start_hour=1.0)
        seen = trades_with([200.0] * 25, start_hour=100.0)
        after = trades_with([200.0, -100.0] * 15, start_hour=200.0)
        seen_from, seen_until = at(99.0), at(199.0)
        everything = [*before, *seen, *after]
        filtered = keep(everything, [trade.net_pnl > 0 for trade in everything])

        report = compare(
            result_of(everything),
            result_of(filtered),
            out_of_sample_from=seen_until,
            in_sample_from=seen_from,
        )

        assert report["out_of_sample"]["baseline"]["trades"] == 70
        assert report["out_of_sample"]["kept"] == 35
        assert (report["in_sample_baseline_trades"], report["in_sample_filtered_trades"]) == (
            25,
            25,
        )
        assert report["all"]["verdict"] is None
        assert report["verdict"] == Verdict.IMPROVED.value
        assert (report["earlier_baseline_trades"], report["earlier_filtered_trades"]) == (40, 20)
        backward = next(note for note in report["warnings"] if "往回測" in note)
        assert "70 筆交易有 40 筆" in backward and "35 筆交易有 20 筆" in backward
        seen_note = next(note for note in report["warnings"] if "高估" in note)
        assert seen_from.isoformat() in seen_note and seen_until.isoformat() in seen_note

    def test_period_before_the_training_data_counts_as_seen_when_its_start_is_unknown(
        self,
    ) -> None:
        baseline = trades_with([200.0, -100.0] * 30)

        report = compare(
            result_of(baseline), result_of(baseline[::2]), out_of_sample_from=at(10_000.0)
        )

        assert report["in_sample_from"] is None
        assert report["in_sample_baseline_trades"] == 60
        assert (report["earlier_baseline_trades"], report["earlier_filtered_trades"]) == (0, 0)
        assert report["evidence"] is None

    def test_backtest_inside_the_seen_period_says_where_the_unseen_periods_are(self) -> None:
        seen = trades_with([200.0, -100.0] * 30, start_hour=100.0)
        seen_from, seen_until = at(50.0), at(10_000.0)

        report = compare(
            result_of(seen),
            result_of(seen[::2]),
            out_of_sample_from=seen_until,
            in_sample_from=seen_from,
        )

        assert report["evidence"] is None
        note = next(text for text in report["warnings"] if "兩個策略都沒有任何交易" in text)
        assert seen_from.isoformat() in note and seen_until.isoformat() in note

    def test_unknown_training_period_means_no_out_of_sample_comparison(self) -> None:
        baseline = trades_with([200.0, -100.0] * 30)

        report = compare(result_of(baseline), result_of(baseline[::2]), out_of_sample_from=None)

        assert report["out_of_sample"] is None
        assert report["evidence"] is None
        assert report["verdict"] == Verdict.INSUFFICIENT_DATA.value
        assert report["all"]["verdict"] is None
        assert report["in_sample_from"] is None
        assert report["in_sample_baseline_trades"] is None
        assert report["in_sample_filtered_trades"] is None
        assert report["earlier_baseline_trades"] is None
        assert report["earlier_filtered_trades"] is None
        assert any("不知道這個模型的訓練資料" in note for note in report["warnings"])

    def test_trades_only_the_filtered_strategy_took_are_counted_as_added(self) -> None:
        baseline = trades_with([200.0, -100.0] * 30)
        extra = make_trade(50.0, hours=500.0, setup_id="only-after-filtering")

        scope = compare(
            result_of(baseline), result_of([*baseline[::2], extra]), out_of_sample_from=START
        )["out_of_sample"]

        assert scope["added"] == 1
        assert scope["kept"] == 30

    def test_setup_the_model_approved_is_kept_even_if_the_filtered_run_never_traded_it(
        self,
    ) -> None:
        # 過濾之後帳戶走的路不同（商品被別的單占住、冷卻、停機），模型核准的 Setup
        # 也可能沒有交易到。留下 / 濾掉看的是模型的選擇，不是那次回測碰巧交易了哪些
        baseline = trades_with([200.0, -100.0] * 30)
        approved = {trade.setup_id for trade in baseline if trade.net_pnl > 0}
        traded = [trade for trade in baseline if trade.setup_id in approved][:5]

        scope = compare(
            result_of(baseline), result_of(traded), out_of_sample_from=START, approved=approved
        )["out_of_sample"]

        assert (scope["kept"], scope["removed"]["trades"]) == (30, 30)
        assert scope["filtered"]["trades"] == 5
        assert scope["selection_lift"]["mean"] == pytest.approx(1.5)
        assert scope["verdict"] == Verdict.IMPROVED.value

    def test_setup_the_model_rejected_is_removed_whatever_the_filtered_run_traded(self) -> None:
        baseline = trades_with([200.0, -100.0] * 30)

        scope = compare(
            result_of(baseline), result_of(baseline), out_of_sample_from=START, approved=set()
        )["out_of_sample"]

        assert (scope["kept"], scope["removed"]["trades"]) == (0, 60)
        assert scope["selection_lift"] is None
        assert scope["verdict"] == Verdict.INSUFFICIENT_DATA.value

    def test_path_dependent_backtests_are_compared_by_the_scores(self) -> None:
        # A（0.1）被濾掉；B（0.9）在純規則裡進不去（A 還在場內）；C（0.9）在過濾之後進不去
        # （B 的掛單占著商品）——但模型是核准 C 的
        rows = [FILL, QUIET, QUIET, QUIET, TAKE_PROFIT, FILL, QUIET, TAKE_PROFIT, QUIET, QUIET]
        first = make_signal(0.0)
        second = make_signal(0.5, take_profit=120.0)
        third = make_signal(1.25)
        signals = [first, second, third]
        model = ModelFilter(
            "m",
            0.5,
            {
                first.setup.setup_id: 0.1,
                second.setup.setup_id: 0.9,
                third.setup.setup_id: 0.9,
            },
        )
        baseline = run(rows, signals)
        filtered = run(rows, signals, model_filter=model)

        report = compare_with_baseline(
            baseline, filtered, approves=model.approves, out_of_sample_from=START
        )

        assert [trade.setup_id for trade in baseline.trades] == [
            first.setup.setup_id,
            third.setup.setup_id,
        ]
        assert [trade.setup_id for trade in filtered.trades] == [second.setup.setup_id]
        scope = report["all"]
        assert (scope["kept"], scope["removed"]["trades"], scope["added"]) == (1, 1, 1)

    def test_selection_lift_is_measured_on_the_baseline_results(self) -> None:
        baseline = trades_with([200.0, -100.0, 300.0, -100.0])

        lift = selection_lift(baseline, {baseline[0].setup_id, baseline[2].setup_id})

        assert lift is not None
        assert lift["mean"] == pytest.approx(2.5 - 0.75)
        assert selection_lift(baseline, set()) is None

    def test_real_backtests_can_be_compared(self) -> None:
        signals = [make_signal(0.0), make_signal(3.0)]
        rows = [FILL, TAKE_PROFIT] + [QUIET] * 10 + [FILL, STOP_LOSS]
        scores = {signals[0].setup.setup_id: 0.9, signals[1].setup.setup_id: 0.1}
        model = ModelFilter("m", 0.5, scores)
        baseline = run(rows, signals)
        filtered = run(rows, signals, model_filter=model)

        report = compare_with_baseline(
            baseline, filtered, approves=model.approves, out_of_sample_from=START
        )

        scope = report["all"]
        assert (scope["baseline"]["trades"], scope["filtered"]["trades"]) == (2, 1)
        # 第一筆賺 200 之後權益是 10,200，第二筆的風險預算是 102
        assert scope["removed"]["net_profit"] == pytest.approx(-102.0)
        assert scope["net_profit_change"] == pytest.approx(102.0)
        assert scope["verdict"] == Verdict.INSUFFICIENT_DATA.value


# ---- 結果的雜湊 ----
class TestChecksum:
    def test_same_backtest_gives_the_same_checksum(self) -> None:
        spec = make_spec(execution={"taker_fee_pct": 0.05, "slippage_pct": 0.02})
        rows = [FILL, TAKE_PROFIT] + [QUIET] * 10 + [FILL, STOP_LOSS]
        signals = [make_signal(0.0), make_signal(3.0)]

        first = result_checksum(run(rows, signals, spec=spec))
        again = result_checksum(run(rows, signals, spec=spec))

        assert first == again
        assert len(first) == 64

    def test_any_difference_in_the_result_changes_the_checksum(self) -> None:
        rows = [FILL, TAKE_PROFIT, QUIET]
        base = run(rows)
        costly = run(rows, spec=make_spec(execution={"maker_fee_pct": 0.02}))
        moved = replace(base, equity=(*base.equity[:-1], replace(base.equity[-1], equity=1.0)))

        checksums = {result_checksum(item) for item in (base, costly, moved)}

        assert len(checksums) == 3
