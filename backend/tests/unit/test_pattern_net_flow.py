"""3.0.0：新資料不偷看未來、「成立」含成本、及格標準與下載格式。不需要 PyTorch。"""

import io
import zipfile
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import httpx
import numpy as np
import polars as pl
import pytest

from app.core.timeframes import Timeframe
from app.modules.pattern_net.dataset import CHANNELS as CHART
from app.modules.pattern_net.evaluation import Scored
from app.modules.pattern_net_all.dataset import build as build_earlier
from app.modules.pattern_net_all.evaluation import KindScores, Verdict
from app.modules.pattern_net_all.spec import Kind
from app.modules.pattern_net_flow import flow, sources, spec
from app.modules.pattern_net_flow.dataset import (
    CostMarket,
    FakeLabels,
    Pair,
    build,
    join_pairs,
    net_r,
    with_fake_labels,
)
from app.modules.pattern_net_flow.evaluation import KindResult, judge, judge_benefit, report_flow
from app.modules.pattern_study.path import PricePath, resample
from app.modules.pattern_study.scoring import StudySettings
from app.modules.smc.types import Bar
from tests.unit.test_pattern_net import START, make_bars

DAYS = 150
WINDOW = 32
FIRST_MS = int(START.timestamp() * 1000)


def make_frames(days: int = DAYS, seed: int = 4) -> dict[str, pl.DataFrame]:
    rng = np.random.default_rng(seed)
    quarters, hours, eights = days * 96, days * 24, days * 3
    volume = rng.uniform(1, 5, quarters)
    quarter = FIRST_MS + 900_000 * np.arange(quarters)
    return {
        "candles": pl.DataFrame(
            {"time": quarter, "volume": volume, "taker_buy": volume * rng.uniform(0, 1, quarters)}
        ),
        "premium": pl.DataFrame({"time": quarter, "premium": rng.normal(size=quarters)}),
        "funding": pl.DataFrame(
            {
                "time": FIRST_MS + 28_800_000 * np.arange(eights) + 3,
                "value": rng.normal(size=eights),
            }
        ),
        "open_interest": pl.DataFrame(
            {
                "time": FIRST_MS + 3_600_000 * np.arange(hours),
                "value": 1000 * np.exp(np.cumsum(rng.normal(0, 0.01, hours))),
            }
        ),
    }


@pytest.fixture(scope="module")
def frames() -> dict[str, pl.DataFrame]:
    return make_frames()


@pytest.fixture(scope="module")
def base() -> list[Bar]:
    return make_bars(96 * DAYS)


@pytest.fixture(scope="module")
def pair(base: list[Bar], frames: dict[str, pl.DataFrame]) -> Pair:
    return build(base, Timeframe.H1, START, START + timedelta(days=DAYS), WINDOW, frames)


@pytest.mark.leakage
@pytest.mark.parametrize("timeframe", [Timeframe.H1, Timeframe.H4])
def test_flow_after_the_decision_never_changes_the_input(
    base: list[Bar], frames: dict[str, pl.DataFrame], timeframe: Timeframe
) -> None:
    bars = resample(base, timeframe)
    row = 600
    moment = int(bars[row].close_time.timestamp() * 1000)
    known_from = {"candles": 900_000, "premium": 900_000, "funding": 1, "open_interest": 3_600_000}

    def spoil(name: str, frame: pl.DataFrame) -> pl.DataFrame:
        late = pl.col("time") + known_from[name] > moment
        others = [column for column in frame.columns if column != "time"]
        return frame.with_columns(pl.when(late).then(99.0).otherwise(pl.col(others)).name.keep())

    changed = {name: spoil(name, frame) for name, frame in frames.items()}
    before, after = flow.flow_values(bars, frames), flow.flow_values(bars, changed)
    assert np.array_equal(before[: row + 1], after[: row + 1], equal_nan=True)
    assert np.isfinite(before[row]).all()
    assert not np.array_equal(before[row + 1 : row + 9], after[row + 1 : row + 9])


def test_raw_values_by_hand(base: list[Bar], frames: dict[str, pl.DataFrame]) -> None:
    bars = resample(base, Timeframe.H4)
    row = 100
    values = dict(zip(flow.VALUES, flow.raw_values(bars, frames)[row], strict=True))
    part = frames["candles"][row * 16 : row * 16 + 16]
    volume, buy = part["volume"].sum(), part["taker_buy"].sum()
    assert values["taker"] == pytest.approx((2 * buy - volume) / volume)
    assert values["premium"] == frames["premium"]["premium"][row * 16 + 15]
    # 第 100 根在第 404 小時收盤：最近一次已經結算的是第 400 小時
    assert values["funding"] == frames["funding"]["value"][50]
    interest = frames["open_interest"]["value"]
    assert values["open_interest"] == pytest.approx(np.log(interest[403] / interest[399]))
    # 第 101 根在第 408 小時收盤，同時結算的那一次還不算
    assert flow.raw_values(bars, frames)[row + 1, 3] == frames["funding"]["value"][50]


def test_missing_and_stale_data_are_marked(
    base: list[Bar], frames: dict[str, pl.DataFrame]
) -> None:
    bars = resample(base, Timeframe.H1)
    start = FIRST_MS + 3_600_000 * 2000
    gap = pl.col("time").is_between(start, start + 3_600_000 * 20)
    broken = {
        **frames,
        "premium": frames["premium"].filter(~gap),
        "open_interest": frames["open_interest"].with_columns(
            pl.when(gap).then(0.0).otherwise(pl.col("value")).alias("value")
        ),
    }
    values = flow.raw_values(bars, broken)
    assert np.isnan(values[2010, [1, 2, 4]]).all() and np.isfinite(values[2010, [0, 3]]).all()
    table = flow.windows(flow.flow_values(bars, broken), np.array([2010, 3000]), 4)
    premium, interest = (flow.CHANNELS.index(f"{x}_known") for x in ("premium", "open_interest"))
    assert (table[0, [premium, interest], -1] == 0).all()
    assert (table[1, [premium, interest], -1] == 1).all() and np.isfinite(table).all()


def test_relative_compares_only_with_the_past() -> None:
    rng = np.random.default_rng(1)
    values = rng.normal(5, 2, (400, 1))
    result = flow.relative(values, 100)
    past = values[200:300, 0]
    assert result[300, 0] == pytest.approx((values[300, 0] - past.mean()) / past.std())
    assert np.isnan(result[:50]).all() and np.isfinite(result[50:]).all()


def test_flow_is_flipped_for_falling_patterns(pair: Pair) -> None:
    data = pair.rich.data
    size = len(flow.TOTALS)
    numbers = data.event_features[:, -size:]
    recent = data.windows[data.event_row][:, len(CHART) : len(CHART) + 5, -4:].mean(axis=2)
    known = np.isfinite(numbers[:, :5]).all(axis=1) & (data.event_row > 1000)
    down = known & (data.event_side < 0)
    assert numbers[down, :5] == pytest.approx(recent[down] * flow.VALUE_SIGN, abs=1e-5)
    up = known & (data.event_side > 0)
    assert numbers[up, :5] == pytest.approx(recent[up], abs=1e-5)


def test_without_cost_the_answers_equal_the_earlier_version(
    base: list[Bar], frames: dict[str, pl.DataFrame], pair: Pair
) -> None:
    end = START + timedelta(days=DAYS)
    free = build(base, Timeframe.H1, START, end, WINDOW, frames, cost=0.0).plain
    earlier = build_earlier(base, Timeframe.H1, START, end, WINDOW)
    for name in ("windows", "up", "down", "event_row", "event_hit", "event_expected"):
        assert np.array_equal(
            getattr(free.data, name), getattr(earlier.data, name), equal_nan=True
        ), name
    assert np.array_equal(free.kinds, earlier.kinds)
    assert np.nanmean(pair.plain.data.up) < np.nanmean(free.data.up)


def test_success_needs_one_range_plus_cost() -> None:
    flat = [replace(b, open=100, high=101, low=99, close=100) for b in make_bars(96 * 4)]
    for high, expected in ((102.05, None), (102.15, True)):
        base = [replace(bar, high=high) if i == 200 else bar for i, bar in enumerate(flat)]
        settings = StudySettings()
        market = CostMarket(base, PricePath.from_bars(base), settings, 0.001)
        assert market.outcome(190, 1, None) is expected  # ATR 是 2，要走到 102.1
        assert market.outcome(190, -1, None) is False
        assert market.outcome(200, 1, None) is None
    both = [replace(bar, high=103, low=97) if i == 200 else bar for i, bar in enumerate(flat)]
    market = CostMarket(both, PricePath.from_bars(both), StudySettings(), 0.001)
    assert market.outcome(190, 1, None) is False
    with pytest.raises(ValueError, match="收盤價"):
        market.outcome(190, 1, 0.5)


def test_both_models_get_the_same_questions(pair: Pair) -> None:
    rich, plain = pair.rich.data, pair.plain.data
    assert rich.windows.shape[1] == len(CHART) + len(flow.CHANNELS)
    assert np.array_equal(rich.windows[:, : len(CHART)], plain.windows)
    assert rich.event_hit is plain.event_hit and pair.unanswered >= 0
    earned = net_r(plain)
    assert (earned[plain.event_hit == 1] == 1).all() and (earned[plain.event_hit == 0] < -1).all()
    both = join_pairs([pair, pair])
    assert len(both.rich.data.event_hit) == 2 * len(plain.event_hit)


@pytest.mark.parametrize("kind", list(FakeLabels))
def test_fake_answers_are_shared_by_both_models(pair: Pair, kind: FakeLabels) -> None:
    fake = with_fake_labels(pair, kind, 3)
    rich, plain = fake.rich.data, fake.plain.data
    assert np.array_equal(rich.event_hit, plain.event_hit) and np.array_equal(rich.up, plain.up)
    assert not np.array_equal(plain.event_hit, pair.plain.data.event_hit)
    moved = rich.windows[:, len(CHART), -6:-2].sum(axis=1)
    gap = rich.up[moved > 0].mean() - rich.up[moved < 0].mean()
    assert gap == pytest.approx(0.2 if kind is FakeLabels.FLOW else 0.0, abs=0.07)


def scored(
    power: float,
    other: float,
    seed: int,
    faded: bool = False,
    count: int = 2400,
    middle: float = 0.55,
) -> Scored:
    rng = np.random.default_rng(seed)
    first, second = rng.random(count), rng.random(count)
    position = np.arange(count)
    year = 2023 + position * 4 // count
    strength = np.where(faded & (year >= 2025), -0.03, power)
    chance = middle + strength * np.sign(first - 0.5) / 2 + other * np.sign(second - 0.5) / 2
    return Scored(
        year=year,
        block=position // 12,
        hit=(rng.random(count) < chance).astype(float),
        expected=np.full(count, 0.47),
        net=first,
        simple=second,
        net_high=first > 0.5,
        simple_high=second > 0.5,
    )


def verdict(items: Scored) -> Verdict:
    kind = KindScores(items, items.net > 0.8, items.simple > 0.8)
    key = (Timeframe.H1, Kind.FVG)
    return judge({key: report_flow(KindResult(kind, items, np.ones(len(items.hit))))})[key].verdict


def test_verdicts() -> None:
    assert verdict(scored(0.3, 0, 1)) is Verdict.HIGH_PROBABILITY
    assert verdict(scored(0.0, 0, 1)) is Verdict.NO_EVIDENCE
    assert verdict(scored(0.3, 0, 1, count=150)) is Verdict.INSUFFICIENT
    assert verdict(scored(0.2, 0, 1, middle=0.45)) is Verdict.USEFUL


def test_an_effect_that_disappeared_recently_does_not_pass() -> None:
    items = scored(0.4, 0, 1, faded=True)
    kind = KindScores(items, items.net > 0.8, items.simple > 0.8)
    report = report_flow(KindResult(kind, items, np.ones(len(items.hit))))
    assert report.recent_gap is not None and report.recent_gap < 0.05
    result = judge({(Timeframe.H1, Kind.FVG): report})[Timeframe.H1, Kind.FVG]
    assert result.checks[1] and result.checks[3] == (report.recent_gap > 0)


def test_new_data_is_useful_only_when_it_beats_the_model_without_it() -> None:
    result = judge_benefit({Timeframe.H1: scored(0.3, 0, 1), Timeframe.H4: scored(0.2, 0.2, 2)})
    assert result[Timeframe.H1].is_useful and not result[Timeframe.H4].is_useful


def test_changed_files_are_refused(tmp_path: Path, frames: dict[str, pl.DataFrame]) -> None:
    with pytest.raises(flow.FlowDataError, match="找不到"):
        flow.load_frames(tmp_path, "BTCUSDT")
    frames["candles"].write_parquet(tmp_path / "BTCUSDT-candles.parquet")
    with pytest.raises(flow.FlowDataError, match="不同"):
        flow.load_frames(tmp_path, "BTCUSDT")
    assert len(spec.fingerprint()) == 16


def archive(text: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as file:
        file.writestr("x.csv", text)
    return buffer.getvalue()


def test_archives_with_and_without_header() -> None:
    assert sources.read_archive(archive("time,a\n1,2\n")) == [("1", "2")]
    assert sources.read_archive(archive("1,2\n3,4\n")) == [("1", "2"), ("3", "4")]
    urls = sources.archive_urls("klines", "BTCUSDT")
    assert urls[0].endswith("2020-01.zip") and urls[-1].endswith("2026-12-25.zip")
    assert len(urls) == 83 + 25


def test_download_reads_every_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sources, "FIRST_DAY", sources.LAST_DAY - timedelta(days=1))
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        start = int(request.url.params.get("startTime", 0))
        if "fundingRate" in request.url.path:
            late = start > sources._moments()[0]
            found = [] if late else [{"fundingTime": start, "fundingRate": "0.1"}]
            return httpx.Response(200, json=found)
        if "open-interest" in request.url.path:
            items = [{"timestamp": str(start + n), "openInterest": "5"} for n in (1, 0)]
            return httpx.Response(200, json={"retCode": 0, "result": {"list": items}})
        return httpx.Response(200, content=archive("5,1,1,1,9,8,0,0,0,4,0,0\n"))

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        found = sources.download_all(client, "BTCUSDT")
    assert found["candles"].row(0) == (5, 9.0, 8.0, 4.0) and len(found["funding"]) == 1
    assert found["open_interest"]["time"].is_sorted() and any("premium" in x for x in seen)


def test_download_errors_are_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sources.time, "sleep", lambda _: None)
    codes = iter([500, 200, 404, 500, 500, 500, 500])
    transport = httpx.MockTransport(lambda request: httpx.Response(next(codes)))
    with httpx.Client(transport=transport) as client:
        assert sources.fetch(client, "https://example.test/a").status_code == 200
        for text in ("404", "重試"):
            with pytest.raises(sources.SourceError, match=text):
                sources.fetch(client, "https://example.test/a")
