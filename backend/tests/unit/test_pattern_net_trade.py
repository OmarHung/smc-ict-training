"""神經網路的交易檢查：進出場與成本的計算、補回沒有結果的型態、及格標準不會誤判。不需要 PyTorch。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.modules.pattern_net import spec as net_spec
from app.modules.pattern_net_trade import events, spec
from app.modules.pattern_net_trade.evaluation import (
    Results,
    Verdict,
    average,
    checks,
    judge,
    report_on,
)
from app.modules.pattern_net_trade.trades import (
    Candles,
    Exit,
    Fills,
    gross_r,
    net_r,
    with_outcomes,
)
from app.modules.smc.types import Bar

START = datetime(2022, 1, 1, tzinfo=UTC)
QUARTER = timedelta(minutes=15)
STEP = 900.0
FREE = spec.Costs(0.0, 0.0, 0.0)


def candles(rows: list[tuple[float, float, float, float]]) -> Candles:
    return Candles.from_bars(
        [
            Bar(START + i * QUARTER, START + (i + 1) * QUARTER, *row, 1.0)
            for i, row in enumerate(rows)
        ]
    )


def fill(side: int, exit_price: float, reason: Exit, hours: float = 1.0) -> Fills:
    """進場價 1000、1R 是 10。"""
    return Fills(
        side=np.array([side]),
        unit=np.array([10.0]),
        entry=np.array([1000.0]),
        exit=np.array([exit_price]),
        reason=np.array([int(reason)]),
        opened_at=np.array([0.0]),
        closed_at=np.array([hours * 3600]),
    )


FLAT = (100.0, 101.0, 99.0, 100.0)


@pytest.mark.parametrize(
    ("last", "side", "expected"),
    [
        ((100.0, 111.0, 99.0, 105.0), 1, (Exit.TARGET, 110.0)),
        ((100.0, 111.0, 99.0, 105.0), -1, (Exit.STOP, 110.0)),
        ((100.0, 101.0, 89.0, 95.0), 1, (Exit.STOP, 90.0)),
        ((100.0, 101.0, 89.0, 95.0), -1, (Exit.TARGET, 90.0)),
        ((100.0, 111.0, 89.0, 95.0), 1, (Exit.STOP, 90.0)),  # 同一根兩邊都碰到
        ((100.0, 111.0, 89.0, 95.0), -1, (Exit.STOP, 110.0)),
        ((85.0, 86.0, 84.0, 85.0), 1, (Exit.STOP, 85.0)),  # 開盤就越過停損
        ((115.0, 116.0, 114.0, 115.0), -1, (Exit.STOP, 115.0)),
        ((100.0, 105.0, 95.0, 104.0), 1, (Exit.TIMEOUT, 104.0)),
    ],
)
def test_leave(
    last: tuple[float, float, float, float], side: int, expected: tuple[Exit, float]
) -> None:
    path = candles([FLAT, FLAT, last, (100.0, 200.0, 1.0, 100.0)])
    moment = START.timestamp()
    reason, price, closed = path.leave(moment, 100.0, side, 10.0, 3 * STEP)
    assert (reason, price) == expected
    assert closed == moment + 3 * STEP


def test_bars_before_the_entry_are_ignored() -> None:
    path = candles([(100.0, 200.0, 1.0, 100.0), FLAT])
    reason, _, _ = path.leave(START.timestamp() + STEP, 100.0, 1, 10.0, STEP)
    assert reason is Exit.TIMEOUT
    with pytest.raises(ValueError, match="沒有 K 線"):
        path.leave(START.timestamp() + 2 * STEP, 100.0, 1, 10.0, STEP)


def test_costs_match_the_backtest_defaults() -> None:
    pytest.importorskip("pydantic", reason="回測模組需要後端環境的套件")
    from app.modules.backtesting.config import ExecutionConfig

    backtest = ExecutionConfig()
    assert spec.COSTS.taker_fee_pct == backtest.taker_fee_pct
    assert spec.COSTS.maker_fee_pct == backtest.maker_fee_pct
    assert spec.COSTS.slip_pct / 100 == pytest.approx(backtest.taker_slip)


@pytest.mark.parametrize("side", [1, -1])
def test_net_result_by_hand(side: int) -> None:
    target = fill(side, 1000 + side * 10, Exit.TARGET)
    stop = fill(side, 1000 - side * 10, Exit.STOP)
    assert gross_r(target)[0] == 1 and gross_r(stop)[0] == -1
    assert net_r(target, FREE)[0] == pytest.approx(1)
    paid = 1000 * (1 + side * 0.00025)
    won = side * (1000 + side * 10 - paid) - paid * 0.0005 - (1000 + side * 10) * 0.0002
    assert net_r(target, spec.COSTS)[0] == pytest.approx(won / 10)
    got = (1000 - side * 10) * (1 - side * 0.00025)
    lost = side * (got - paid) - paid * 0.0005 - got * 0.0005
    assert net_r(stop, spec.COSTS)[0] == pytest.approx(lost / 10)
    assert net_r(stop, spec.COSTS)[0] < -1.1


def test_funding_is_paid_by_longs_and_received_by_shorts() -> None:
    costs = replace(FREE, funding_pct=0.01)
    assert net_r(fill(1, 1000, Exit.TIMEOUT, 7.9), costs)[0] == 0
    assert net_r(fill(1, 1000, Exit.TIMEOUT, 17), costs)[0] == pytest.approx(-0.02)
    assert net_r(fill(-1, 1000, Exit.TIMEOUT, 17), costs)[0] == pytest.approx(0.02)


def test_scenarios_only_make_costs_change() -> None:
    assert spec.SCENARIOS["成本 1.5 倍"].taker_fee_pct == pytest.approx(0.075)
    assert spec.SCENARIOS["資金費率每 8 小時 0.01%"].slip_pct == spec.COSTS.slip_pct


def test_fake_outcomes_replace_the_real_exit() -> None:
    real = Fills.join([fill(1, 1003, Exit.TIMEOUT), fill(-1, 1010, Exit.STOP)])
    changed = with_outcomes(real, np.array([0.0, 1.0], dtype=np.float32))
    assert changed.reason.tolist() == [Exit.STOP, Exit.TARGET]
    assert gross_r(changed).tolist() == [-1, 1]


def make_bars(count: int) -> list[Bar]:
    rng = np.random.default_rng(1)
    closes = 1000 * np.exp(np.cumsum(rng.standard_t(3, count) * 0.002))
    bars, previous = [], 1000.0
    for index, close in enumerate(closes):
        high = max(previous, close) * (1 + abs(rng.normal(0, 0.001)))
        low = min(previous, close) * (1 - abs(rng.normal(0, 0.001)))
        opened = START + index * QUARTER
        bars.append(Bar(opened, opened + QUARTER, previous, high, low, float(close), 1.0))
        previous = float(close)
    return bars


DAYS = 240


@pytest.fixture(scope="module")
def base() -> list[Bar]:
    return make_bars(96 * DAYS)


def test_trades_agree_with_the_answers_the_model_learns(base: list[Bar]) -> None:
    data, fills = events.build_events(base, START, START + timedelta(days=DAYS), window=32)
    assert len(fills.side) == len(data.event_row) > 20
    won = data.event_hit == 1
    assert gross_r(fills)[won] == pytest.approx(1)
    assert (gross_r(fills)[data.event_hit == 0] <= -1 + 1e-9).all()
    assert (net_r(fills, spec.COSTS) < gross_r(fills)).all()
    assert (np.diff(data.event_row) > 0).all()


def test_unanswered_patterns_are_put_back(base: list[Bar], monkeypatch: pytest.MonkeyPatch) -> None:
    """拿掉幾次型態，應該原樣補回來，只有答案變成未知。"""
    end = START + timedelta(days=DAYS)
    full, _ = events.build_events(base, START, end, window=32)
    names = [name for name in full.__dataclass_fields__ if name.startswith("event_")]
    keep = np.arange(len(full.event_row)) % 4 != 1
    short = replace(full, **{name: getattr(full, name)[keep] for name in names})
    monkeypatch.setattr(events, "build", lambda *_: short)
    monkeypatch.setattr(events, "_check", lambda *_: None)
    data, fills = events.build_events(base, START, end, window=32)
    for name in ("event_row", "event_side", "event_block", "event_year"):
        assert np.array_equal(getattr(data, name), getattr(full, name)), name
    assert np.array_equal(data.event_features, full.event_features, equal_nan=True)
    assert np.isnan(data.event_hit[~keep]).all()
    assert np.array_equal(data.event_hit[keep], full.event_hit[keep])
    assert len(fills.side) == len(full.event_row)


def test_disagreement_stops_the_calculation(
    base: list[Bar], monkeypatch: pytest.MonkeyPatch
) -> None:
    end = START + timedelta(days=DAYS)
    data, _ = events.build_events(base, START, end, window=32)
    wrong = replace(data, event_hit=1 - data.event_hit)
    monkeypatch.setattr(events, "build", lambda *_: wrong)
    with pytest.raises(ValueError, match="不一致"):
        events.build_events(base, START, end, window=32)


def results(
    net_power: float, simple_power: float, mean: float, seed: int, n: int = 1600
) -> Results:
    """每筆 ±1R；`power` 是高分與低分的平均相差多少 R，`mean` 是全部的平均。"""
    rng = np.random.default_rng(seed)
    first, second = rng.normal(size=n), rng.normal(size=n)
    edge = mean + net_power / 2 * np.sign(first) + simple_power / 2 * np.sign(second)
    value = np.where(rng.random(n) < (1 + edge) / 2, 1.0, -1.0)
    position = np.arange(n)
    return Results(
        year=2023 + position * 4 // n,
        block=position // 16,
        symbol=position % 2,
        side=np.where(position % 3, 1, -1),
        net_r=value,
        gross_r=value + 0.1,
        net=first,
        simple=second,
        net_high=first > 0,
        simple_high=second > 0,
    )


@pytest.mark.parametrize(
    ("net_power", "simple_power", "mean", "expected"),
    [
        (0.4, 0.0, 0.0, Verdict.WORTH_FORWARD_TEST),
        (0.4, 0.4, 0.0, Verdict.NOT_BETTER_THAN_SIMPLE),
        (0.4, 0.0, -0.3, Verdict.NO_EVIDENCE),  # 分得出高低，但扣成本後沒有剩
        (0.0, 0.0, 0.3, Verdict.NO_EVIDENCE),  # 全部都賺，不是模型的功勞
        (-0.4, 0.0, 0.0, Verdict.NO_EVIDENCE),
    ],
)
def test_verdicts(net_power: float, simple_power: float, mean: float, expected: Verdict) -> None:
    report = report_on(results(net_power, simple_power, mean, seed=3))
    assert judge(report, spec.PASS_RULE) is expected


def test_random_scores_rarely_pass() -> None:
    """就算交易本身剛好打平，亂給分數也幾乎不會通過。"""
    found = [judge(report_on(results(0, 0, 0, seed)), spec.PASS_RULE) for seed in range(100)]
    assert sum(item is not Verdict.NO_EVIDENCE for item in found) <= 3


def test_interval_covers_the_true_average() -> None:
    items = results(0.4, 0.0, 0.1, seed=5)
    high = average(items.pick(items.net_high))
    assert high is not None and high.low is not None and high.high is not None
    assert high.low < 0.3 < high.high
    assert high.gross == pytest.approx(high.net + 0.1)


def test_one_good_year_is_not_enough() -> None:
    items = results(0.4, 0.0, 0.0, seed=3)
    lucky = np.where(items.year == 2023, 1.0, np.where(items.net_high, -0.01, -1.0))
    report = report_on(replace(items, net_r=lucky))
    passed = checks(report, spec.PASS_RULE)
    assert passed[1] and passed[2] and not passed[3]
    assert judge(report, spec.PASS_RULE) is Verdict.NO_EVIDENCE


def test_small_or_degenerate_samples() -> None:
    few = report_on(results(0.8, 0, 0.1, seed=1, n=150))
    assert judge(few, spec.PASS_RULE) is Verdict.INSUFFICIENT
    items = results(0.4, 0, 0, seed=1)
    nothing = np.zeros(len(items.net_r), dtype=bool)
    report = report_on(replace(items, net_high=nothing))
    assert report.high is None and report.over_simple is None and report.high_minus_low is None
    assert set(report.high_by_year.values()) == {None}
    assert judge(report, spec.PASS_RULE) is Verdict.INSUFFICIENT
    with pytest.raises(ValueError, match="沒有任何交易"):
        report_on(items.pick(nothing))


def test_fingerprint_follows_the_rules_and_leaves_the_model_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert net_spec.fingerprint() == "0948825e5a6bd431"
    before = spec.fingerprint()
    monkeypatch.setattr(spec, "COSTS", spec.COSTS.scaled(2))
    assert spec.fingerprint() != before
