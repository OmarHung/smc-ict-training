"""策略研究：條件的語言、特徵不偷看未來、檢驗標準分得出有用與碰巧。"""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from pydantic import ValidationError

from app.core.timeframes import Timeframe
from app.modules.pattern_study.hypotheses import trend_reader
from app.modules.pattern_study.path import resample
from app.modules.research.catalog import DEVELOPMENT, FEATURES, HOLDOUT, PATTERNS, POLICY
from app.modules.research.conditions import (
    Condition,
    ConditionError,
    Operator,
    build_variant,
    matches_all,
    parse_variant,
)
from app.modules.research.evaluation import judge_development, judge_holdout, measure
from app.modules.research.observations import FeatureReader, observe
from app.modules.smc.types import Bar
from app.schemas.research import ExperimentRequest
from app.services.research_data import (
    COLUMNS,
    ResearchDataError,
    content_digest,
    development_file,
    load_development,
    load_holdout,
)
from tests.fixtures.research import BASE, coin, strong_bodies_work, synthetic
from tests.unit.test_pattern_study import random_walk

BIG_BODY = build_variant([Condition("body_atr", Operator.AT_LEAST, 2.0)])
SWEPT = build_variant([Condition("after_sweep", Operator.EQUALS, True)])


@pytest.fixture(scope="module")
def walk() -> list[Bar]:
    return random_walk(24_000)


# ---- 條件 ----
@pytest.mark.parametrize(
    ("feature", "op", "value", "message"),
    [
        ("future_return", "gte", 1.0, "沒有這個特徵"),
        ("body_atr", "eq", 1.0, "只能用 gte 或 lte"),
        ("body_atr", "gte", 11.0, "0 到 10"),
        ("body_atr", "gte", float("nan"), "要是數字"),
        ("body_atr", "gte", True, "要是數字"),
        ("session", "gte", "asia", "只能用 eq"),
        ("session", "eq", "tokyo", "asia"),
        ("after_sweep", "eq", "true", "true 或 false"),
    ],
)
def test_conditions_outside_the_catalog_are_refused(
    feature: str, op: str, value: Any, message: str
) -> None:
    with pytest.raises(ConditionError, match=message):
        Condition(feature, Operator(op), value)


def test_conditions_match_and_round_trip() -> None:
    between = build_variant(
        [Condition("body_atr", Operator.AT_MOST, 3), Condition("body_atr", Operator.AT_LEAST, 2)]
    )
    values: dict[str, Any] = {**dict.fromkeys(FEATURES), "body_atr": 2.5}
    assert matches_all(between, values) is True
    assert matches_all(between, {**values, "body_atr": 3.5}) is False
    assert matches_all(between, {**values, "body_atr": None}) is None
    assert matches_all((), values) is True
    assert parse_variant([item.as_dict() for item in reversed(between)]) == between
    with pytest.raises(ConditionError, match="只能出現一次"):
        build_variant([*BIG_BODY, Condition("body_atr", Operator.AT_LEAST, 1.0)])


@pytest.mark.parametrize(
    "changes",
    [
        {"pattern": "moon"},
        {"timeframe": "5m"},
        {"variants": []},
        {"variants": [[], []]},
        {"variants": [[]] * (POLICY.max_variants + 1)},
        {"hypothesis": "短"},
        {"variants": [[{"feature": "body_atr", "op": "gte", "value": 99}]]},
        {"variants": [[{"feature": "body_atr", "op": "gte", "value": 1, "code": "x"}]]},
        {"data": "holdout"},
    ],
)
def test_invalid_experiments_are_refused(changes: dict[str, Any]) -> None:
    ExperimentRequest.model_validate(BASE)
    with pytest.raises(ValidationError):
        ExperimentRequest.model_validate({**BASE, **changes})


# ---- 觀察 ----
def test_features_do_not_change_when_the_future_changes(walk: list[Bar]) -> None:
    bars = resample(walk, Timeframe.H1)
    cut = 400
    altered = [
        *bars[: cut + 1],
        *(
            replace(bar, high=bar.high * 3, close=bar.close * 2, volume=99.0)
            for bar in bars[cut + 1 :]
        ),
    ]
    sweeps = {1: [cut - 3], -1: [cut + 1]}
    for side in (1, -1):
        first, second = (
            FeatureReader(items, trend_reader(items), sweeps).read(cut, side)
            for items in (bars, altered)
        )
        assert first == second
        assert set(first) == set(FEATURES)
        assert first["after_sweep"] is (side == 1)


def test_features_mirror_the_direction_and_admit_missing_history(walk: list[Bar]) -> None:
    bars = resample(walk, Timeframe.H1)
    reader = FeatureReader(bars, trend_reader(bars), {})
    up, down = reader.read(300, 1), reader.read(300, -1)
    for key in ("close_strength", "range_position"):
        assert up[key] + down[key] == pytest.approx(1.0)  # type: ignore[operator]
    assert up["run_up_atr"] == pytest.approx(-down["run_up_atr"])  # type: ignore[operator]
    assert {up["direction"], down["direction"]} == {"bullish", "bearish"}
    early = reader.read(0, 1)
    for key in ("body_atr", "volume_ratio", "volatility_rank", "atr_percent"):
        assert early[key] is None
    assert early["range_position"] is None and early["run_up_atr"] is None
    assert up["atr_percent"] == down["atr_percent"]
    flat = replace(bars[300], high=1.0, low=1.0, open=1.0, close=1.0)
    changed = FeatureReader([*bars[:300], flat], trend_reader(bars[:1]), {}).read(300, 1)
    assert changed["close_strength"] is None


def test_observe_stays_inside_the_window(walk: list[Bar]) -> None:
    start, end = walk[4_000].open_time, walk[-1].close_time
    found = observe(walk, Timeframe.H1, PATTERNS["displacement"], start, end)
    assert found and all(0 <= item.expected <= 1 and item.hit in (0, 1) for item in found)
    assert observe(walk, Timeframe.H1, PATTERNS["displacement"], end, end) == []
    assert observe([], Timeframe.H1, PATTERNS["displacement"], start, end) == []


# ---- 評分 ----
def test_a_useful_condition_becomes_a_candidate_and_a_useless_one_does_not() -> None:
    items = synthetic(strong_bodies_work)
    useful, useless = judge_development([measure(items, BIG_BODY), measure(items, SWEPT)], POLICY)
    assert useful["verdict"] == "candidate" and useful["failures"] == []
    assert useful["improvement"]["difference"] > 0.1
    # 型態整體有效，所以這個條件也比隨機好；但它沒有比「不符合條件的」好
    assert useless["effect"]["difference"] > 0
    assert useless["verdict"] == "rejected" and "improvement" in useless["failures"]


def test_a_pattern_without_conditions_is_only_compared_with_chance() -> None:
    [result] = judge_development([measure(synthetic(strong_bodies_work), ())], POLICY)
    assert result["improvement"] is None and result["verdict"] == "candidate"


def test_random_outcomes_rarely_become_candidates() -> None:
    results = [
        judge_development(
            [measure(synthetic(coin, seed=seed), item) for item in (BIG_BODY, SWEPT)], POLICY
        )
        for seed in range(30)
    ]
    assert sum(item["verdict"] == "candidate" for group in results for item in group) <= 1


def test_small_or_missing_samples_are_not_judged() -> None:
    few = synthetic(strong_bodies_work, count=60)
    never = build_variant([Condition("volume_ratio", Operator.AT_LEAST, 1.0)])
    results = judge_development([measure(few, BIG_BODY), measure(few, never)], POLICY)
    assert [item["verdict"] for item in results] == ["insufficient", "insufficient"]
    assert results[1]["effect"] is None and results[0]["improvement"]["p_value"] is None


def test_one_good_year_is_not_enough() -> None:
    items = [
        replace(item, hit=0.0 if item.year != 2020 and index % 2 else 1.0)
        for index, item in enumerate(synthetic(coin))
    ]
    lucky = [replace(item, expected=0.5 if item.year == 2020 else 0.51) for item in items]
    [result] = judge_development([measure(lucky, ())], POLICY)
    assert result["effect"]["difference"] > 0 and "years" in result["failures"]


def test_holdout_verdicts() -> None:
    good, bad = synthetic(strong_bodies_work), synthetic(lambda _: 0.4)
    few = synthetic(strong_bodies_work, count=20)
    verdicts = [
        judge_holdout([measure(items, BIG_BODY)], POLICY)[0]["verdict"]
        for items in (good, bad, few)
    ]
    assert verdicts == ["supported", "refuted", "inconclusive"]
    slight = synthetic(lambda values: 0.55 if values["body_atr"] >= 2 else 0.5, count=200, seed=4)
    assert judge_holdout([measure(slight, BIG_BODY)], POLICY)[0]["verdict"] == "inconclusive"


# ---- 資料 ----
def _write(path: Path, bars: list[Bar]) -> str:
    rows = [tuple(getattr(bar, name) for name in COLUMNS) for bar in bars]
    frame = pl.DataFrame(rows, schema=list(COLUMNS), orient="row")
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.write_parquet(path)
    return content_digest(frame)


def test_only_the_registered_content_is_loaded(tmp_path: Path, walk: list[Bar]) -> None:
    path = development_file(tmp_path, "X")
    digest = _write(path, walk[:50])
    assert load_development(tmp_path, "X", digest) == walk[:50]
    with pytest.raises(ResearchDataError, match="找不到"):
        load_holdout(tmp_path, "X", digest)
    with pytest.raises(ResearchDataError, match="登記的版本不同"):
        load_development(tmp_path, "X", "0" * 64)
    path.write_bytes(b"broken")
    with pytest.raises(ResearchDataError, match="讀不出來"):
        load_development(tmp_path, "X", digest)


def test_the_sealed_window_does_not_overlap_the_development_window() -> None:
    assert HOLDOUT.end <= DEVELOPMENT.start
    assert HOLDOUT.end == datetime(2020, 1, 1, tzinfo=UTC)
    assert not {symbol for symbol, _ in HOLDOUT.digests} & {s for s, _ in DEVELOPMENT.digests}
