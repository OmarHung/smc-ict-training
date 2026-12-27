"""看 K 線的神經網路：輸入不看未來、切分不重疊、及格標準不會誤判。不需要 PyTorch。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.core.timeframes import Timeframe
from app.modules.pattern_net import spec
from app.modules.pattern_net.checks import FakeLabels, with_fake_labels
from app.modules.pattern_net.dataset import (
    CHANNELS,
    MIRROR_SIGN,
    Dataset,
    bar_context,
    bar_windows,
    build,
    combine,
    mirror,
)
from app.modules.pattern_net.evaluation import Scored, Verdict, auc, evaluate, judge
from app.modules.pattern_net.folds import split_by_year
from app.modules.pattern_net.simple import fit_predict
from app.modules.research.catalog import PATTERNS
from app.modules.smc.types import Bar

START = datetime(2022, 1, 1, tzinfo=UTC)
QUARTER = timedelta(minutes=15)
WINDOW = 32
DAY = 86400.0


def make_bars(count: int, seed: int = 1, step: timedelta = QUARTER) -> list[Bar]:
    rng = np.random.default_rng(seed)
    closes = 1000 * np.exp(np.cumsum(rng.standard_t(3, count) * 0.002))
    bars, previous = [], 1000.0
    for index, close in enumerate(closes):
        high = max(previous, close) * (1 + abs(rng.normal(0, 0.001)))
        low = min(previous, close) * (1 - abs(rng.normal(0, 0.001)))
        opened = START + index * step
        volume = float(rng.uniform(1, 5))
        bars.append(Bar(opened, opened + step, previous, high, low, float(close), volume))
        previous = float(close)
    return bars


@pytest.fixture(scope="module")
def data() -> Dataset:
    base = make_bars(4 * 24 * 150)
    end = START + timedelta(days=150)
    return build(base, Timeframe.H1, PATTERNS["displacement"], START, end, WINDOW)


@pytest.mark.leakage
def test_inputs_do_not_change_when_later_bars_change() -> None:
    bars = make_bars(200)
    row = np.array([120])
    later = [
        replace(bar, open=9.0, high=9.0, low=9.0, close=9.0, volume=0.0) if i > 120 else bar
        for i, bar in enumerate(bars)
    ]
    assert np.array_equal(bar_windows(bars, row, WINDOW), bar_windows(later, row, WINDOW))
    assert np.array_equal(bar_context(bars, row), bar_context(later, row))
    changed = [replace(bar, close=bar.high) if i == 120 else bar for i, bar in enumerate(bars)]
    assert not np.array_equal(bar_windows(bars, row, WINDOW), bar_windows(changed, row, WINDOW))


def test_window_describes_the_last_bar_in_atr_units() -> None:
    bars = make_bars(200)
    window = bar_windows(bars, np.array([150]), WINDOW)[0]
    assert window.shape == (len(CHANNELS), WINDOW)
    last = dict(zip(CHANNELS, window[:, -1], strict=True))
    bar = bars[150]
    assert last["position"] == 0
    assert last["body"] / last["upper"] == pytest.approx(
        (bar.close - bar.open) / (bar.high - bar.close), rel=1e-3
    )


def test_mirror_equals_the_window_of_an_upside_down_market() -> None:
    bars = make_bars(200)
    flipped = [replace(b, open=-b.open, high=-b.low, low=-b.high, close=-b.close) for b in bars]
    rows = np.arange(100, 120)
    expected = bar_windows(flipped, rows, WINDOW)
    actual = mirror(bar_windows(bars, rows, WINDOW), np.array(MIRROR_SIGN, dtype=np.float32))
    assert actual == pytest.approx(expected, abs=1e-5)


def test_dataset_rows_are_aligned(data: Dataset) -> None:
    assert len(data.event_hit) > 30
    assert np.isfinite(data.windows).all() and np.isfinite(data.context).all()
    up = data.event_side > 0
    from_bars = np.where(up, data.up[data.event_row], data.down[data.event_row])
    assert np.array_equal(from_bars, data.event_hit)
    years = [datetime.fromtimestamp(t, UTC).year for t in data.time[data.event_row]]
    assert years == data.event_year.tolist()


def test_combine_shifts_event_rows(data: Dataset) -> None:
    both = combine([data, data])
    count = len(data.event_hit)
    assert np.array_equal(both.time[both.event_row[count:]], data.time[data.event_row])
    assert both.event_row[count] == data.event_row[0] + len(data.time)


@pytest.mark.leakage
def test_answers_are_known_before_the_next_part_starts() -> None:
    time = np.arange(
        datetime(2020, 3, 1, tzinfo=UTC).timestamp(),
        datetime(2026, 12, 1, tzinfo=UTC).timestamp(),
        3600.0,
    )
    horizon = 2 * DAY
    for year in spec.TEST_YEARS:
        split = split_by_year(time, horizon, year)
        total = split.train.astype(int) + split.validation + split.test
        assert total.max() == 1
        assert time[split.train].max() + horizon < time[split.validation].min()
        assert time[split.validation].max() + horizon < time[split.test].min()
        years = {datetime.fromtimestamp(t, UTC).year for t in time[split.test][[0, -1]]}
        assert years == {year}


def scored(net_power: float, simple_power: float, seed: int, count: int = 2400) -> Scored:
    """每筆的命中率由兩個互不相關的訊號決定；power 是高分與低分相差多少。"""
    rng = np.random.default_rng(seed)
    first, second = rng.normal(size=count), rng.normal(size=count)
    chance = 0.55 + net_power / 2 * np.sign(first) + simple_power / 2 * np.sign(second)
    position = np.arange(count)
    return Scored(
        year=2023 + position * 4 // count,
        block=position // 12,
        hit=(rng.random(count) < chance).astype(float),
        expected=np.full(count, 0.5),
        net=first,
        simple=second,
        net_high=first > 0,
        simple_high=second > 0,
    )


@pytest.mark.parametrize(
    ("net_power", "simple_power", "expected"),
    [
        (0.2, 0.0, Verdict.CANDIDATE),
        (0.2, 0.2, Verdict.SIMPLE_IS_ENOUGH),
        (0.0, 0.2, Verdict.NO_EVIDENCE),
        (-0.2, 0.0, Verdict.NO_EVIDENCE),
    ],
)
def test_verdicts(net_power: float, simple_power: float, expected: Verdict) -> None:
    report = evaluate(scored(net_power, simple_power, seed=3))
    assert judge([report], spec.PASS_RULE)[0][0] is expected


def test_gap_recovers_the_true_difference() -> None:
    report = evaluate(scored(0.2, 0.0, seed=5))
    assert report.net_gap is not None
    assert report.net_gap.low < 0.2 < report.net_gap.high


def test_random_scores_rarely_pass() -> None:
    verdicts = [
        judge([evaluate(scored(0, 0, seed)) for seed in (item, item + 1000)], spec.PASS_RULE)
        for item in range(60)
    ]
    passed = sum(any(v is not Verdict.NO_EVIDENCE for v, _ in pair) for pair in verdicts)
    assert passed <= 5


def test_declining_effect_is_not_mistaken_for_skill() -> None:
    """早年效果好、分數也剛好偏高，但同一年之內分數沒有用。"""
    rng = np.random.default_rng(2)
    base = scored(0, 0, seed=2)
    early = base.year <= 2024
    items = replace(
        base,
        hit=(rng.random(len(early)) < np.where(early, 0.75, 0.45)).astype(float),
        net_high=rng.random(len(early)) < np.where(early, 0.8, 0.2),
    )
    report = evaluate(items)
    assert report.net_gap is not None and abs(report.net_gap.value) < 0.06


def test_too_few_events_or_a_constant_score() -> None:
    few = evaluate(scored(0.4, 0, seed=1, count=120))
    assert judge([few], spec.PASS_RULE)[0][0] is Verdict.INSUFFICIENT
    items = scored(0.4, 0, seed=1)
    constant = evaluate(replace(items, net_high=np.zeros(len(items.hit), dtype=bool)))
    assert constant.net_gap is None and constant.high_effect is None
    assert judge([constant], spec.PASS_RULE) == [(Verdict.NO_EVIDENCE, 1.0)]


def test_auc() -> None:
    hit = np.array([1.0, 1.0, 0.0, 0.0])
    assert auc(hit, np.array([0.9, 0.8, 0.2, 0.1])) == 1.0
    assert auc(hit, np.full(4, 0.5)) == 0.5
    assert auc(np.ones(4), hit) is None


def test_simple_model_only_learns_from_the_training_part() -> None:
    rng = np.random.default_rng(1)
    features = rng.normal(size=(400, 3)).astype(np.float32)
    features[::7, 1] = np.nan
    hit = (features[:, 0] > 0).astype(np.float32)
    train = np.arange(400) < 300
    before = fit_predict(features, hit, train, 1)
    after = fit_predict(features, np.where(train, hit, 1 - hit), train, 1)
    assert np.array_equal(before, after)
    assert auc(hit[~train].astype(float), before[~train]) == pytest.approx(1.0, abs=0.02)


def test_fake_labels_replace_every_real_answer(data: Dataset) -> None:
    coin = with_fake_labels(data, FakeLabels.COIN, 1)
    planted = with_fake_labels(data, FakeLabels.PLANTED, 1)
    assert coin.up.mean() == pytest.approx(0.5, abs=0.03)
    assert np.array_equal(coin.up + coin.down, np.ones(len(coin.up)))
    moved = data.windows[:, 0, -6:-2].sum(axis=1) > 0
    assert planted.up[moved].mean() - planted.up[~moved].mean() == pytest.approx(0.2, abs=0.06)
    assert (coin.event_expected == 0.5).all()


def test_fingerprint_follows_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    before = spec.fingerprint()
    monkeypatch.setattr(spec, "NET", replace(spec.NET, dropout=0.5))
    assert spec.fingerprint() != before
