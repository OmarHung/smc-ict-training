"""分辨所有型態的神經網路：找到的型態、輸入與及格標準。不需要 PyTorch。"""

from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from app.core.timeframes import Timeframe
from app.modules.pattern_net.evaluation import Scored
from app.modules.pattern_net.folds import Split
from app.modules.pattern_net_all import spec
from app.modules.pattern_net_all.dataset import (
    FakeLabels,
    Labelled,
    build,
    join,
    with_fake_labels,
)
from app.modules.pattern_net_all.evaluation import (
    KindScores,
    Verdict,
    join_years,
    judge,
    report_on,
    score_year,
)
from app.modules.pattern_net_all.moments import NUMBERS, Moment, MomentFinder
from app.modules.pattern_net_all.spec import HYPOTHESES, KINDS, Kind
from app.modules.pattern_study.hypotheses import find_events
from app.modules.pattern_study.path import resample
from tests.unit.test_pattern_net import START, make_bars

HOUR = timedelta(hours=1)
WINDOW = 32
DAYS = 150


def test_the_groups_were_chosen_before_training() -> None:
    assert sum(len(item) for item in spec.JUDGED.values()) == 11
    assert Kind.PO3 not in spec.JUDGED[Timeframe.H1]


def test_events_are_the_same_as_the_earlier_study() -> None:
    bars = make_bars(4000, step=HOUR)
    expected: dict[Kind, set[tuple[int, int]]] = {kind: set() for kind in HYPOTHESES.values()}
    for event in find_events(bars, lambda _: None):
        if event.hypothesis not in HYPOTHESES:
            continue
        index = event.index
        if event.edge is not None:
            later = range(index + 1, min(index + 1 + spec.RETURN_BARS, len(bars)))
            touched = (
                i
                for i in later
                if (bars[i].low <= event.edge if event.side > 0 else bars[i].high >= event.edge)
            )
            index = next(touched, -1)
        if index >= 0:
            expected[HYPOTHESES[event.hypothesis]].add((index, event.side))
    found = MomentFinder(bars).find(None)
    for kind, places in expected.items():
        assert {(m.index, m.side) for m in found if kind in m.kinds} == places
        assert len(places) > 10, kind


@pytest.mark.leakage
def test_later_candles_do_not_change_a_moment() -> None:
    base = make_bars(4 * 24 * 200)
    bars = resample(base, Timeframe.H1)

    def find(hours: int) -> list[Moment]:
        return MomentFinder(bars[:hours]).find(base[: 4 * hours])

    full = find(len(bars))
    assert {kind for item in full for kind in item.kinds} == set(KINDS)
    for hours in (1500, 3003, 4111):
        known = [item for item in full if item.index < hours]
        assert find(hours) == known


def test_numbers_describe_the_pattern() -> None:
    bars = make_bars(4000, step=HOUR)
    for item in MomentFinder(bars).find(None):
        has_fvg = "fvg_width" in item.numbers
        assert has_fvg == (Kind.FVG in item.kinds)
        assert set(item.numbers) <= set(NUMBERS)
        assert all(np.isfinite(value) for value in item.numbers.values())
        if has_fvg:
            assert item.numbers["fvg_depth"] >= 0 and item.numbers["fvg_strength"] >= 1.5
            assert item.numbers["fvg_age"] >= np.log1p(2)
        if Kind.SWEEP in item.kinds:
            assert item.numbers["sweep_depth"] > 0 and item.numbers["sweep_reclaim"] >= 0


@pytest.fixture(scope="module")
def items() -> Labelled:
    end = START + timedelta(days=DAYS)
    return build(make_bars(96 * DAYS), Timeframe.H1, START, end, WINDOW)


def test_dataset_is_aligned(items: Labelled) -> None:
    data = items.data
    assert len(items.kinds) == len(data.event_hit) > 200 and items.kinds.any(axis=1).all()
    answers = np.where(data.event_side > 0, data.up[data.event_row], data.down[data.event_row])
    assert np.array_equal(answers, data.event_hit)
    pairs = set(zip(data.event_row.tolist(), data.event_side.tolist(), strict=True))
    assert len(pairs) == len(data.event_row)
    width = data.event_features[:, NUMBERS.index("fvg_width")]
    assert np.array_equal(~np.isnan(width), items.kinds[:, KINDS.index(Kind.FVG)])
    both = join([items, items])
    assert len(both.kinds) == 2 * len(items.kinds) == len(both.data.event_row)
    assert items.simple_features.shape == (len(items.kinds), 8 + 2 * data.event_features.shape[1])


def test_fake_labels_replace_every_answer(items: Labelled) -> None:
    is_fvg = items.kinds[:, KINDS.index(Kind.FVG)]
    depth = items.data.event_features[:, NUMBERS.index("fvg_depth")]
    shallow = depth < np.nanmedian(depth)
    rates = []
    for seed in range(20):
        hit = with_fake_labels(items, FakeLabels.TYPED, seed).data.event_hit
        rates.append((hit[shallow].mean(), hit[is_fvg & ~shallow].mean(), hit[~is_fvg].mean()))
    assert np.mean(rates, axis=0) == pytest.approx([0.65, 0.35, 0.5], abs=0.06)
    for kind in (FakeLabels.COIN, FakeLabels.PLANTED):
        fake = with_fake_labels(items, kind, 1).data
        assert (fake.event_expected == 0.5).all()


def scores_of(high: float, low: float, top: float, count: int = 2400, seed: int = 3) -> KindScores:
    """高分、低分與最高兩成各自的真正命中率；簡單模型的分數是亂數。"""
    rng = np.random.default_rng(seed)
    score, other = rng.random(count), rng.random(count)
    chance = np.where(score > 0.8, top, np.where(score > 0.5, high, low))
    position = np.arange(count)
    scored = Scored(
        year=2023 + position * 4 // count,
        block=position // 12,
        hit=(rng.random(count) < chance).astype(float),
        expected=np.full(count, 0.5),
        net=score,
        simple=other,
        net_high=score > 0.5,
        simple_high=other > 0.5,
    )
    return KindScores(scored, score > 0.8, other > 0.8)


@pytest.mark.parametrize(
    ("rates", "count", "expected"),
    [
        ((0.6, 0.45, 0.72), 2400, Verdict.HIGH_PROBABILITY),
        ((0.6, 0.45, 0.56), 2400, Verdict.USEFUL),
        ((0.5, 0.5, 0.5), 2400, Verdict.NO_EVIDENCE),
        ((0.45, 0.6, 0.45), 2400, Verdict.NO_EVIDENCE),
        ((0.8, 0.3, 0.9), 150, Verdict.INSUFFICIENT),
    ],
)
def test_verdicts(rates: tuple[float, float, float], count: int, expected: Verdict) -> None:
    key = (Timeframe.H1, Kind.FVG)
    result = judge({key: report_on(scores_of(*rates, count))}, spec.JUDGED, spec.PASS_RULE)
    assert result[key].verdict is expected


def test_groups_not_chosen_are_never_judged_or_corrected() -> None:
    strong = report_on(scores_of(0.7, 0.4, 0.8))
    keys = [(Timeframe.H1, Kind.PO3), (Timeframe.H4, Kind.CHOCH), (Timeframe.H1, Kind.CHOCH)]
    result = judge(dict.fromkeys(keys, strong), spec.JUDGED, spec.PASS_RULE)
    assert [result[key].verdict for key in keys[:2]] == [Verdict.INSUFFICIENT] * 2
    assert result[keys[0]].adjusted_p is None
    assert strong.report.net_gap is not None
    assert result[keys[2]].adjusted_p == strong.report.net_gap.p_value


def test_random_scores_rarely_pass_any_group() -> None:
    keys = [(frame, kind) for frame, kinds in spec.JUDGED.items() for kind in kinds]
    passed = 0
    for run in range(20):
        reports = {
            key: report_on(scores_of(0.5, 0.5, 0.5, 1200, 100 * run + i))
            for i, key in enumerate(keys)
        }
        result = judge(reports, spec.JUDGED, spec.PASS_RULE).values()
        passed += any(item.verdict is not Verdict.NO_EVIDENCE for item in result)
    assert passed <= 3


@pytest.mark.leakage
def test_thresholds_come_from_validation_of_the_same_kind(items: Labelled) -> None:
    count = len(items.kinds)
    third = np.arange(count) * 3 // count
    split = Split(train=third == 0, validation=third == 1, test=third == 2)
    score = np.random.default_rng(1).random(count)
    before = score_year(items, split, score, score, spec.PASS_RULE)
    column = KINDS.index(Kind.FVG)
    others = np.where(items.kinds[:, column], score, score + 5)
    after = score_year(items, split, others, others, spec.PASS_RULE)[Kind.FVG]
    assert np.array_equal(before[Kind.FVG].scored.net_high, after.scored.net_high)
    valid = score[split.validation & items.kinds[:, column]]
    test = score[split.test & items.kinds[:, column]]
    assert np.array_equal(after.net_top, test > np.quantile(valid, 0.8))
    joined = join_years([before, before])
    assert len(joined[Kind.FVG].net_top) == 2 * len(test)
    nothing = replace(items, kinds=np.zeros_like(items.kinds))
    assert score_year(nothing, split, score, score, spec.PASS_RULE) == {}
