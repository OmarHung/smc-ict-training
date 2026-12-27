"""早期歷史的檢查：缺漏的處理、不碰封存期間、結論的判斷。不需要 PyTorch。"""

from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from app.modules.pattern_net_trade import history
from app.modules.pattern_net_trade.evaluation import report_on
from app.modules.pattern_net_trade.history import (
    LIMIT,
    Verdict,
    combine_traded,
    find_history,
    judge,
)
from app.modules.pattern_net_trade.signals import HORIZON_SECONDS, find_signals
from app.modules.pattern_study.path import resample
from app.modules.smc.types import Bar
from tests.unit.test_pattern_net_trade import make_bars, results

DAYS = 200


@pytest.fixture(scope="module")
def base() -> list[Bar]:
    """結束在 2018-03-01 的假行情。"""
    bars = make_bars(96 * DAYS)
    shift = LIMIT - bars[-1].close_time
    return [
        replace(bar, open_time=bar.open_time + shift, close_time=bar.close_time + shift)
        for bar in bars
    ]


def test_without_gaps_it_equals_the_forward_signals(base: list[Bar]) -> None:
    assert combine_traded(base) == resample(base, history.TIMEFRAME)
    found, fills = find_history(base, base[0].open_time, window=32)
    until = LIMIT.timestamp() - HORIZON_SECONDS + 1
    expected = find_signals(base, base[0].open_time.timestamp(), until, window=32)
    assert len(found.side) == len(fills.side) > 10
    for name in found.__dataclass_fields__:
        assert np.array_equal(getattr(found, name), getattr(expected, name)), name


def test_missing_candles_are_skipped_not_filled(base: list[Bar]) -> None:
    first = base[:16]
    assert combine_traded(first[:7]) == []
    partial = combine_traded([*first[:3], *first[8:]])[0]
    kept = [*first[:3], *first[8:]]
    assert partial.high == max(bar.high for bar in kept)
    assert partial.close == first[-1].close
    assert partial.volume == sum(bar.volume for bar in kept)


def test_patterns_right_after_a_long_gap_are_not_scored(base: list[Bar]) -> None:
    every, _ = find_history(base, base[0].open_time, window=128)
    gap = 96 * 100
    broken = [*base[:gap], *base[gap + 96 * 5 :]]
    found, _ = find_history(broken, base[0].open_time, window=128)
    end = base[gap + 96 * 5].open_time.timestamp()
    clean = end + timedelta(days=21).total_seconds()
    inside = (found.opened_at > end) & (found.opened_at < clean)
    assert not inside.any()
    assert ((every.opened_at > end) & (every.opened_at < clean)).any()
    assert (found.opened_at > clean).any()


def test_the_sealed_period_is_refused(base: list[Bar]) -> None:
    later = [
        replace(
            bar,
            open_time=bar.open_time + timedelta(minutes=15),
            close_time=bar.close_time + timedelta(minutes=15),
        )
        for bar in base
    ]
    with pytest.raises(ValueError, match="封存"):
        find_history(later, base[0].open_time, window=32)


def test_verdicts() -> None:
    assert judge(report_on(results(0.5, 0, -0.5, seed=3))) is Verdict.SEPARATES
    assert judge(report_on(results(0.0, 0, 0.3, seed=3))) is Verdict.DOES_NOT_SEPARATE
    assert judge(report_on(results(-0.5, 0, 0.0, seed=3))) is Verdict.DOES_NOT_SEPARATE
    assert judge(report_on(results(0.5, 0, 0.0, seed=3, n=80))) is Verdict.INSUFFICIENT
