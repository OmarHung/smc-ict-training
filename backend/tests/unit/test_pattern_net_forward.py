"""新行情的模擬交易：訊號與訓練資料一致、帳本不能改、停用標準。不需要 PyTorch。"""

from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from app.modules.pattern_net.dataset import MIRROR_SIGN, mirror
from app.modules.pattern_net_trade import events, forward_spec
from app.modules.pattern_net_trade.forward_spec import StopRule
from app.modules.pattern_net_trade.ledger import Decision, LedgerConflictError, Trade, decide, merge
from app.modules.pattern_net_trade.signals import HORIZON_SECONDS, find_signals, leave_if_done
from app.modules.pattern_net_trade.trades import Candles, Exit
from app.modules.smc.types import Bar
from tests.unit.test_pattern_net_trade import START, make_bars

DAYS = 240
HOUR = 3600.0
RULE = StopRule(max_loss_r=5, review_trades=20, final_trades=400)


@pytest.fixture(scope="module")
def base() -> list[Bar]:
    return make_bars(96 * DAYS)


def test_signals_are_the_ones_the_model_was_trained_on(base: list[Bar]) -> None:
    end = START + timedelta(days=DAYS)
    data, fills = events.build_events(base, START, end, window=32)
    found = find_signals(base, 0, data.time[-1] + 1, window=32)
    assert np.array_equal(found.opened_at, data.time[data.event_row])
    assert np.array_equal(found.side, data.event_side)
    assert np.array_equal(found.entry, fills.entry) and np.array_equal(found.unit, fills.unit)
    assert np.array_equal(found.context, data.context[data.event_row])
    raw = data.windows[data.event_row]
    flipped = mirror(raw, np.array(MIRROR_SIGN, dtype=np.float32))
    expected = np.where((data.event_side > 0)[:, None, None], raw, flipped)
    assert np.array_equal(found.windows, expected)
    candles = Candles.from_bars(base)
    for index, moment in enumerate(found.opened_at):
        left = leave_if_done(
            candles, moment, found.entry[index], int(found.side[index]), found.unit[index]
        )
        assert left is not None
        assert (left[0], left[1], left[2]) == (
            fills.reason[index],
            fills.exit[index],
            fills.closed_at[index],
        )


@pytest.mark.leakage
def test_later_bars_do_not_change_earlier_signals(base: list[Bar]) -> None:
    half = len(base) // 2
    full = find_signals(base, 0, base[half].open_time.timestamp() + 1, window=32)
    early = find_signals(base[:half], 0, 1e12, window=32)
    assert len(early.side) > 5
    for name in early.__dataclass_fields__:
        assert np.array_equal(getattr(early, name), getattr(full, name)), name


def test_only_bars_closed_after_the_start_count(base: list[Bar]) -> None:
    every = find_signals(base, 0, 1e12, window=32).opened_at
    later = find_signals(base, every[3], every[-1], window=32).opened_at
    assert later.tolist() == every[4:-1].tolist()
    nothing = find_signals(base, every[-1], 1e12, window=32)
    assert len(nothing.side) == 0 and nothing.windows.shape[0] == 0


def test_a_trade_stays_open_until_it_is_decided() -> None:
    flat = [replace(bar, open=100, high=101, low=99, close=100) for bar in make_bars(800)]
    moment = START.timestamp()
    short, full = Candles.from_bars(flat[:700]), Candles.from_bars(flat)
    assert leave_if_done(short, moment, 100, 1, 10) is None
    left = leave_if_done(full, moment, 100, 1, 10)
    assert left == (Exit.TIMEOUT, 100, moment + HORIZON_SECONDS)
    assert leave_if_done(short, moment + 700 * 900, 100, 1, 10) is None


def trade(number: int, net: float | None, is_high: bool = True) -> Trade:
    opened = 1.8e9 + number * 72 * HOUR
    item = Trade("BTC", opened, 1, 1000.0, 10.0, 0.6, is_high, opened + 60)
    if net is None:
        return item
    return replace(
        item, closed_at=opened + HOUR, exit_reason="target", exit=1010.0, gross_r=net, net_r=net
    )


def test_merge_adds_and_closes_but_keeps_the_record_time() -> None:
    recorded = [trade(0, 1.0), trade(1, None)]
    later = [replace(trade(n, 1.0), recorded_at=9e9) for n in range(3)]
    result = merge(recorded, later)
    assert result[0] == recorded[0]
    assert result[1].net_r == 1.0 and result[1].recorded_at == recorded[1].recorded_at
    assert result[2].recorded_at == 9e9


@pytest.mark.parametrize(
    "change",
    [
        {"side": -1},
        {"is_high": False},
        {"entry": 1001.0},
        {"score": 0.61},
        {"net_r": 0.9},
        {"exit_reason": "stop"},
        {"closed_at": None, "net_r": None},
    ],
)
def test_the_ledger_cannot_be_rewritten(change: dict) -> None:
    with pytest.raises(LedgerConflictError):
        merge([trade(0, 1.0)], [replace(trade(0, 1.0), **change)])


def test_a_recorded_trade_cannot_disappear() -> None:
    with pytest.raises(LedgerConflictError):
        merge([trade(0, None)], [])


def run(values: list[float], low: list[float] | None = None) -> Decision:
    trades = [trade(number, value) for number, value in enumerate(values)]
    trades += [trade(number, value, is_high=False) for number, value in enumerate(low or [])]
    return decide(trades, RULE)


def test_decisions() -> None:
    assert decide([], RULE) is Decision.CONTINUE
    assert run([-1.0] * 4) is Decision.CONTINUE
    assert run([-1.0] * 5) is Decision.STOPPED_BY_LOSS
    assert run([-1.0] * 5 + [1.0] * 50) is Decision.STOPPED_BY_LOSS  # 之後賺回來也不恢復
    assert run([1.0, -1.0] * 9 + [1.0]) is Decision.CONTINUE
    assert run([1.0, -1.0] * 10) is Decision.STOPPED_AT_REVIEW
    assert run([1.0, -1.0] * 10 + [1.0] * 50) is Decision.STOPPED_AT_REVIEW
    assert run([1.0] * 20 + [-1.0] * 25) is Decision.STOPPED_BY_LOSS
    assert run([1.0] * 21) is Decision.CONTINUE
    assert run([1.0] * 3, low=[-1.0] * 50) is Decision.CONTINUE  # 低分不算進成績


def test_final_decision_needs_an_edge_over_the_low_scores() -> None:
    good, even = [1.0, 1.0, -1.0] * 140, [1.0, -1.0] * 210
    assert run(good, low=even) is Decision.CONFIRMED
    assert run(good, low=good) is Decision.NO_EVIDENCE
    assert run([1.0, *even], low=[-1.0] * 400) is Decision.NO_EVIDENCE


def test_open_trades_do_not_count() -> None:
    assert decide([trade(n, None) for n in range(50)], RULE) is Decision.CONTINUE


def test_fingerprint_follows_the_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    before = forward_spec.fingerprint()
    monkeypatch.setattr(forward_spec, "RULE", RULE)
    assert forward_spec.fingerprint() != before
