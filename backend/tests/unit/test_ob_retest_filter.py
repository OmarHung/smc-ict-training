import sys
from dataclasses import replace
from datetime import UTC, datetime

from scripts import train_ob_retest_filter
from scripts.train_ob_retest_filter import OB_RETEST, OOS_START, SWEEP_MSS_FVG, _label, _spec
from tests.fixtures.backtests import (
    CONTRACT,
    FILL,
    QUIET,
    TAKE_PROFIT,
    at,
    make_signal,
    make_spec,
    market,
)


def test_open_position_at_cutoff_does_not_produce_a_training_label() -> None:
    bars = list(market([FILL]).bars)
    spec = replace(make_spec(), end=at(0.25))

    assert (
        _label(spec, make_signal(), None, CONTRACT, bars, [bar.open_time for bar in bars]) is None
    )


def test_filled_and_expired_setups_have_distinct_labels() -> None:
    completed = list(market([FILL, TAKE_PROFIT]).bars)
    expired = list(market([QUIET] * 21).bars)
    times = [bar.open_time for bar in expired]
    spec = make_spec()
    signal = make_signal()

    win = _label(replace(spec, end=at(0.5)), signal, None, CONTRACT, completed, times[:2])
    no_fill = _label(replace(spec, end=at(5.25)), signal, None, CONTRACT, expired, times)

    assert win is not None and win.filled and win.net_r == 2.0 and win.maturity == at(0.5)
    assert no_fill is not None and not no_fill.filled and no_fill.net_r == 0.0


def test_ongoing_comparison_stops_at_its_fixed_cutoff(monkeypatch, tmp_path) -> None:
    target = datetime(2027, 1, 25, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return datetime(2027, 1, 26, 4, tzinfo=tz)

    called = []
    monkeypatch.setattr(train_ob_retest_filter, "datetime", Clock)
    monkeypatch.setattr(
        train_ob_retest_filter, "_read", lambda _: {"spec": {"end": "2027-01-24T04:45:00+00:00"}}
    )
    monkeypatch.setattr(
        train_ob_retest_filter, "_review_market", lambda out, seed, end, study: called.append(end)
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "train_ob_retest_filter",
            "compare",
            "--output",
            str(tmp_path),
            "--until",
            target.isoformat(),
        ],
    )

    train_ob_retest_filter.main()

    assert called == [target]


def test_fvg_uses_its_existing_setup_and_the_same_execution_and_risk_rules() -> None:
    end = datetime(2027, 1, 25, tzinfo=UTC)
    ob = _spec(OB_RETEST, OOS_START, end, funding=True)
    fvg = _spec(SWEEP_MSS_FVG, OOS_START, end, funding=True)

    assert fvg.definitions[0].name == "sweep_mss_fvg_15m"
    assert fvg.definitions[0].entry.level == 0.5
    assert fvg.execution == ob.execution and fvg.risk == ob.risk
    assert "cond_fvg_with_displacement" in SWEEP_MSS_FVG.features
    assert "cond_ob_with_fvg" not in SWEEP_MSS_FVG.features
