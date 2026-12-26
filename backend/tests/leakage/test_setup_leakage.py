"""資料洩漏（look-ahead）防護：Setup 只能用到它成立當下已經知道的資料。

輸入是固定種子的隨機走勢（15 分鐘 K 線，加上由它合成的 1 小時 K 線），六個模型同時執行。
檢查的是「不論走勢長什麼樣都必須成立」的性質：把未來截掉或換掉，過去的 Setup 不能有任何改變。
"""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from itertools import groupby
from typing import Any

import pytest

from app.core.timeframes import Timeframe
from app.modules.setups.definition import SetupDefinition
from app.modules.setups.engine import SetupStep
from app.modules.smc.config import SmcConfig
from app.modules.smc.multi_timeframe import combine_bias
from app.modules.smc.types import Bar
from tests.fixtures.as_of import trend_as_of
from tests.fixtures.bars import random_walk_bars
from tests.fixtures.setups import make_definition, run_steps

pytestmark = pytest.mark.leakage

M15, H1 = Timeframe.M15, Timeframe.H1
BAR_COUNT = 4000
BARS_PER_HOUR = 4
MODELS = (
    "sweep_mss_fvg",
    "order_block_retest",
    "breaker_retest",
    "ote_entry",
    "silver_bullet",
    "judas_swing",
    "displacement_bos",
)
# 在第幾根 15 分鐘 K 線之後把未來截掉 / 換掉。前四個落在整點（1H K 線剛收盤），
# 後四個落在一小時的中間：那一小時的 1H K 線還沒收盤，提早看到它就是洩漏
CUTS = [900, 1700, 2600, 3400, 901, 1702, 2603, 3401]


def hourly(bars: Sequence[Bar]) -> list[Bar]:
    """把 15 分鐘 K 線合成 1 小時 K 線；不滿四根的小時不產生（那根還沒收盤）。"""
    merged: list[Bar] = []
    for open_time, group in groupby(bars, key=lambda bar: H1.floor(bar.open_time)):
        parts = list(group)
        if len(parts) != BARS_PER_HOUR:
            continue
        merged.append(
            Bar(
                open_time=open_time,
                close_time=open_time + H1.delta,
                open=parts[0].open,
                high=max(part.high for part in parts),
                low=min(part.low for part in parts),
                close=parts[-1].close,
                volume=sum(part.volume for part in parts),
            )
        )
    return merged


def definitions() -> list[SetupDefinition]:
    """六個模型各一份：使用預設的規則設定，並把 1H 的方向記成加分條件。"""
    return [
        make_definition(
            model,
            bias_timeframes=["1H"],
            optional=["htf_bias_aligned"],
            stop_loss={"buffer_atr": 0.1},
        )
        for model in MODELS
    ]


def run(bars: Sequence[Bar]) -> list[SetupStep]:
    return run_steps(definitions(), {M15: list(bars), H1: hourly(bars)})


def outcome(steps: Sequence[SetupStep], until: datetime) -> list[Any]:
    """`until` 之前（含）成立與失效的全部 Setup，依發生順序。"""
    found: list[Any] = []
    for step in steps:
        if step.bar.close_time > until:
            break
        found.extend(setup.to_dict() for setup in step.setups)
        found.extend((item.setup_id, item.at, item.reason) for item in step.invalidations)
    return found


@pytest.fixture(scope="module")
def bars() -> list[Bar]:
    return random_walk_bars(BAR_COUNT, seed=11)


@pytest.fixture(scope="module")
def steps(bars: list[Bar]) -> list[SetupStep]:
    return run(bars)


class TestTheSeriesIsNotTrivial:
    def test_every_model_finds_setups_in_the_random_series(self, steps: list[SetupStep]) -> None:
        counts = Counter(setup.model for step in steps for setup in step.setups)

        assert set(counts) == set(MODELS), f"沒有結果的模型會讓下面的檢查失去意義：{counts}"

    def test_some_setups_are_invalidated_before_they_expire(self, steps: list[SetupStep]) -> None:
        assert any(step.invalidations for step in steps)


class TestDetectionTime:
    def test_setup_is_detected_at_the_close_of_the_bar_that_completed_it(
        self, steps: list[SetupStep]
    ) -> None:
        for step in steps:
            for setup in step.setups:
                assert setup.detected_at == step.bar.close_time
                assert setup.timeframe is step.timeframe

    def test_nothing_in_the_evidence_is_later_than_the_detection(
        self, steps: list[SetupStep]
    ) -> None:
        def moments(value: Any) -> list[datetime]:
            if isinstance(value, dict):
                return [moment for item in value.values() for moment in moments(item)]
            if isinstance(value, str) and value[:2] == "20" and "T" in value:
                return [datetime.fromisoformat(value)]
            return []

        checked = 0
        for step in steps:
            for setup in step.setups:
                # 時間窗的結尾是期限，本來就在未來；其餘都是已經發生的事
                evidence = {key: item for key, item in setup.evidence.items() if key != "window"}
                for moment in moments(evidence):
                    checked += 1
                    assert moment <= setup.detected_at, (setup.model, moment, setup.detected_at)
        assert checked > 0

    def test_setup_expires_after_it_is_detected(self, steps: list[SetupStep]) -> None:
        for step in steps:
            for setup in step.setups:
                assert setup.expires_at > setup.detected_at

    def test_invalidation_comes_after_detection_and_before_expiry(
        self, steps: list[SetupStep]
    ) -> None:
        by_id = {setup.setup_id: setup for step in steps for setup in step.setups}

        for step in steps:
            for item in step.invalidations:
                setup = by_id[item.setup_id]
                assert setup.detected_at < item.at < setup.expires_at


class TestHigherTimeframeAsOfDetection:
    """1H 的方向只能來自 Setup 成立當下已經收盤的 1H K 線。"""

    def test_cut_points_include_moments_inside_an_hour(self, bars: list[Bar]) -> None:
        aligned = [H1.is_aligned(bars[cut - 1].close_time) for cut in CUTS]

        assert aligned.count(True) >= 3 and aligned.count(False) >= 3

    def test_htf_bias_matches_the_trend_of_the_hourly_bars_closed_by_then(
        self, bars: list[Bar], steps: list[SetupStep]
    ) -> None:
        trend_at = trend_as_of(hourly(bars), SmcConfig())
        inside_an_hour = 0
        biases: Counter[str | None] = Counter()

        for step in steps:
            for setup in step.setups:
                expected = combine_bias([trend_at(setup.detected_at)])
                assert setup.htf_bias == expected, (setup.setup_id, setup.detected_at)
                inside_an_hour += not H1.is_aligned(setup.detected_at)
                biases[setup.htf_bias] += 1

        # 這個檢查有意義的前提：多數 Setup 成立在一小時的中間，而且方向確實有變化
        assert inside_an_hour > 100
        assert {"bullish", "bearish"} <= set(biases), biases


class TestFutureDataCannotChangeThePast:
    @pytest.mark.parametrize("cut", CUTS)
    def test_running_only_the_past_gives_the_same_setups(
        self, bars: list[Bar], steps: list[SetupStep], cut: int
    ) -> None:
        until = bars[cut - 1].close_time

        assert outcome(run(bars[:cut]), until) == outcome(steps, until)

    @pytest.mark.parametrize("cut", CUTS)
    def test_changing_later_bars_leaves_earlier_setups_untouched(
        self, bars: list[Bar], steps: list[SetupStep], cut: int
    ) -> None:
        until = bars[cut - 1].close_time
        other_future = random_walk_bars(BAR_COUNT, seed=97)[cut:]

        changed = run([*bars[:cut], *other_future])

        assert outcome(changed, until) == outcome(steps, until)
        assert outcome(changed, changed[-1].bar.close_time) != outcome(
            steps, steps[-1].bar.close_time
        )  # 未來確實不同：這個比較不是空的

    def test_same_input_always_gives_the_same_setups(
        self, bars: list[Bar], steps: list[SetupStep]
    ) -> None:
        last = bars[-1].close_time

        assert outcome(run(bars), last) == outcome(steps, last)
