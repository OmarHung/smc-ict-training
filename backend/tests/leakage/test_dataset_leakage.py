"""資料集層級的資料洩漏防護與可重現性：偵測 → 特徵 → 市場狀態 → 標籤 → 切分，整條一起檢查。

輸入是固定種子的隨機走勢（5 分鐘 K 線，加上由它合成的 15 分鐘與 1 小時 K 線）。六個模型在
15 分鐘上偵測，1 小時當作 HTF Bias 與市場狀態，5 分鐘只用來判斷同一根 K 線內的先後。

檢查的是「不論走勢長什麼樣都必須成立」的性質：

- 把未來截掉或換掉，過去的樣本在成立當下知道的一切（Setup、特徵、時段、市場狀態）都不能變。
- 已經有結果的標籤也不能變；標籤不會用到 Setup 成立之前的價格，也不會影響特徵。
- 切分之後，較早一段的標籤區間不會伸進（或太靠近）下一段。
- 同樣的輸入永遠得到同樣的內容雜湊，換一個行程（不同的雜湊種子）也一樣。
"""

import os
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.core.timeframes import Timeframe
from app.modules.datasets.assembly import AssembledDataset, assemble
from app.modules.datasets.builder import LabelSettings, SymbolBuild, build_symbol
from app.modules.datasets.recipe import DatasetRecipe, SplitSettings
from app.modules.datasets.regime import RegimeConfig
from app.modules.datasets.splits import SplitRole
from app.modules.labels.types import LabelOutcome, LabelResult
from app.modules.setups.types import DetectedSetup, market_direction
from app.modules.smc.multi_timeframe import combine_bias
from app.modules.smc.types import Bar
from tests.fixtures.as_of import regime_as_of, trend_as_of
from tests.fixtures.bars import BAR_START, aggregate_bars, random_walk_bars
from tests.fixtures.setups import make_definition

pytestmark = pytest.mark.leakage

M5, M15, H1 = Timeframe.M5, Timeframe.M15, Timeframe.H1
SYMBOL = "TEST-USDT"
FIVE_MINUTE_BARS = 12_000  # 4000 根 15 分鐘 K 線，約 41 天
PER_QUARTER = 3
MODELS = (
    "sweep_mss_fvg",
    "order_block_retest",
    "breaker_retest",
    "ote_entry",
    "silver_bullet",
    "judas_swing",
)
# 在第幾根 15 分鐘 K 線之後把未來截掉 / 換掉。選的都是「當下有樣本已經成立、結果還沒出來」的時刻。
# 前三個落在整點（1H K 線剛收盤），後三個落在一小時的中間：那一小時的 1H K 線還沒收盤，
# 提早看到它就是洩漏
CUTS = [1500, 2600, 3400, 1501, 2602, 3403]
EMBARGO = timedelta(hours=6)
BACKEND_ROOT = Path(__file__).resolve().parents[2]


def series(five: Sequence[Bar]) -> dict[Timeframe, list[Bar]]:
    quarter = aggregate_bars(five, M15, PER_QUARTER)
    return {M5: list(five), M15: quarter, H1: aggregate_bars(quarter, H1, 4)}


def make_recipe(**changes: Any) -> DatasetRecipe:
    settings: dict[str, Any] = {
        "exchange": "okx",
        "symbols": (SYMBOL,),
        "start": BAR_START + timedelta(days=3),
        "end": BAR_START + timedelta(days=40),
        "definitions": tuple(
            make_definition(
                model,
                bias_timeframes=["1H"],
                optional=["htf_bias_aligned"],
                stop_loss={"buffer_atr": 0.1},
            )
            for model in MODELS
        ),
        "regime": RegimeConfig(timeframe=H1),
        "label": LabelSettings(max_holding_bars=48, lower_timeframes={M15: M5}),
        "split": SplitSettings(embargo_hours=EMBARGO.total_seconds() / 3600),
        **changes,
    }
    return DatasetRecipe(**settings)


RECIPE = make_recipe()


def build(five: Sequence[Bar], recipe: DatasetRecipe = RECIPE) -> SymbolBuild:
    return build_symbol(
        SYMBOL,
        series(five),
        definitions=recipe.definitions,
        configs=recipe.smc_configs,
        regime=recipe.regime,
        label=recipe.label,
        start=recipe.start,
        end=recipe.end,
    )


def dataset_checksum(count: int) -> str:
    """固定種子的 `count` 根 5 分鐘 K 線建出來的資料集雜湊（也給另一個行程呼叫）。"""
    five = random_walk_bars(count, seed=11, timeframe=M5)
    return assemble(RECIPE, [build(five)]).checksum


def as_known_at(setup: DetectedSetup, moment: datetime) -> DetectedSetup:
    """`moment` 當下對這個 Setup 的認識：之後才發生的提前失效還不知道。"""
    if setup.invalidated_at is not None and setup.invalidated_at > moment:
        return replace(setup, invalidated_at=None, invalidation_reason=None)
    return setup


def known_at_detection(result: SymbolBuild, until: datetime) -> list[Any]:
    """`until` 之前（含）成立的樣本：成立當下就知道的全部內容。"""
    return [
        (as_known_at(sample.setup, until), sample.sessions, sample.regime, sample.features)
        for sample in result.samples
        if sample.setup.detected_at <= until
    ]


def settled_labels(result: SymbolBuild, until: datetime) -> dict[str, LabelResult]:
    """`until` 之前（含）已經有結果的標籤。"""
    return {
        sample.setup.setup_id: sample.label
        for sample in result.samples
        if sample.label is not None
        and sample.label.label_end_time is not None
        and sample.label.label_end_time <= until
    }


@pytest.fixture(scope="module")
def five() -> list[Bar]:
    return random_walk_bars(FIVE_MINUTE_BARS, seed=11, timeframe=M5)


@pytest.fixture(scope="module")
def full(five: list[Bar]) -> SymbolBuild:
    return build(five)


@pytest.fixture(scope="module")
def dataset(full: SymbolBuild) -> AssembledDataset:
    return assemble(RECIPE, [full])


class TestTheSeriesIsNotTrivial:
    def test_every_model_contributes_labelled_samples(self, full: SymbolBuild) -> None:
        counts = Counter(sample.setup.model for sample in full.samples if sample.label is not None)

        assert set(counts) == set(MODELS), f"沒有樣本的模型會讓下面的檢查失去意義：{counts}"

    def test_every_kind_of_outcome_occurs(self, full: SymbolBuild) -> None:
        outcomes = {sample.label.outcome for sample in full.samples if sample.label is not None}

        assert {
            LabelOutcome.TP_FIRST,
            LabelOutcome.SL_FIRST,
            LabelOutcome.CANCELLED,
        } <= outcomes

    def test_lower_timeframe_decided_some_labels(self, full: SymbolBuild) -> None:
        resolutions = Counter(
            sample.label.resolution.value for sample in full.samples if sample.label is not None
        )

        assert resolutions["lower_timeframe"] > 0

    def test_all_three_segments_and_some_purged_samples_exist(
        self, dataset: AssembledDataset
    ) -> None:
        roles = Counter(item.role for item in dataset.samples)

        assert dataset.split_problem is None
        assert min(roles[SplitRole.TRAIN], roles[SplitRole.VALIDATION], roles[SplitRole.TEST]) > 0
        assert roles[SplitRole.PURGED] > 0


class TestHigherTimeframeAsOfDetection:
    """1H 的方向與市場狀態只能來自 Setup 成立當下已經收盤的 1H K 線。

    截斷未來的檢查只有在截斷點附近剛好有樣本時才抓得到「大週期 K 線提早可見」；
    這裡對每一筆樣本，直接與只用當下已收盤的 1H K 線算出來的結果比較。
    """

    def test_cut_points_include_moments_inside_an_hour(self, five: list[Bar]) -> None:
        aligned = [H1.is_aligned(five[cut * PER_QUARTER - 1].close_time) for cut in CUTS]

        assert aligned.count(True) >= 3 and aligned.count(False) >= 3

    def test_htf_bias_and_trend_feature_use_only_hourly_bars_closed_by_then(
        self, five: list[Bar], full: SymbolBuild
    ) -> None:
        trend_at = trend_as_of(series(five)[H1], RECIPE.smc_configs[H1])
        inside_an_hour = with_features = 0
        trends: Counter[Any] = Counter()

        for sample in full.samples:
            setup = sample.setup
            trend = trend_at(setup.detected_at)
            assert setup.htf_bias == combine_bias([trend]), (setup.setup_id, setup.detected_at)
            inside_an_hour += not H1.is_aligned(setup.detected_at)
            trends[trend] += 1
            if sample.features is None:
                continue
            with_features += 1
            market = market_direction(setup.direction)
            expected = 0.0 if trend is None else (1.0 if trend is market else -1.0)
            assert sample.features["htf_trend_1H"] == expected, setup.setup_id
            assert sample.features["htf_bias"] == expected, setup.setup_id

        # 這個檢查有意義的前提：多數樣本成立在一小時的中間，而且方向確實有變化
        assert inside_an_hour > 100 and with_features > 100
        assert len([trend for trend in trends if trend is not None]) == 2, trends

    def test_regime_uses_only_hourly_bars_closed_by_then(
        self, five: list[Bar], full: SymbolBuild
    ) -> None:
        regime_at = regime_as_of(series(five)[H1], RECIPE.regime)

        for sample in full.samples:
            assert sample.regime == regime_at(sample.setup.detected_at), sample.setup.setup_id

        assert len({sample.regime for sample in full.samples}) > 2


class TestTruncatedFuture:
    @pytest.mark.parametrize("cut", CUTS)
    def test_what_was_known_at_detection_does_not_change(
        self, five: list[Bar], full: SymbolBuild, cut: int
    ) -> None:
        truncated = build(five[: cut * PER_QUARTER])
        until = five[cut * PER_QUARTER - 1].close_time

        assert known_at_detection(truncated, until) == known_at_detection(full, until)

    @pytest.mark.parametrize("cut", CUTS)
    def test_labels_that_were_already_settled_do_not_change(
        self, five: list[Bar], full: SymbolBuild, cut: int
    ) -> None:
        truncated = build(five[: cut * PER_QUARTER])
        until = five[cut * PER_QUARTER - 1].close_time

        settled = settled_labels(full, until)
        assert settled_labels(truncated, until) == settled
        assert len(settled) > 20

    @pytest.mark.parametrize("cut", CUTS)
    def test_label_that_needs_missing_future_bars_is_incomplete_not_guessed(
        self, five: list[Bar], full: SymbolBuild, cut: int
    ) -> None:
        truncated = build(five[: cut * PER_QUARTER])
        until = five[cut * PER_QUARTER - 1].close_time
        later = {
            sample.setup.setup_id
            for sample in full.samples
            if sample.label is not None
            and sample.label.label_end_time is not None
            and sample.label.label_end_time > until
        }

        unsettled = [
            sample.label.outcome
            for sample in truncated.samples
            if sample.setup.setup_id in later and sample.label is not None
        ]

        assert unsettled
        assert set(unsettled) == {LabelOutcome.INCOMPLETE}


class TestChangedFuture:
    @pytest.mark.parametrize("cut", CUTS)
    def test_a_different_future_changes_nothing_that_was_already_known(
        self, five: list[Bar], full: SymbolBuild, cut: int
    ) -> None:
        kept = five[: cut * PER_QUARTER]
        other_future = random_walk_bars(
            FIVE_MINUTE_BARS - len(kept), seed=99, timeframe=M5, start=kept[-1].close_time
        )
        changed = build([*kept, *other_future])
        until = kept[-1].close_time

        assert known_at_detection(changed, until) == known_at_detection(full, until)
        assert settled_labels(changed, until) == settled_labels(full, until)
        # 未來確實不一樣：之後的樣本不同，這個檢查才有意義
        assert known_at_detection(changed, changed.samples[-1].setup.detected_at) != (
            known_at_detection(full, full.samples[-1].setup.detected_at)
        )


class TestLabelsStayInTheirLane:
    def test_label_never_uses_prices_before_the_setup_was_detected(self, full: SymbolBuild) -> None:
        for sample in full.samples:
            label = sample.label
            if label is None:
                continue
            assert label.entry_time is None or label.entry_time > sample.setup.detected_at
            assert label.label_end_time is None or label.label_end_time > sample.setup.detected_at

    def test_label_settings_cannot_change_setups_or_features(
        self, five: list[Bar], full: SymbolBuild
    ) -> None:
        other = make_recipe(
            label=LabelSettings(fill_rule="touch", cost_per_side_pct=0.5, max_holding_bars=5)
        )
        relabelled = build(five, other)
        end = full.samples[-1].setup.detected_at

        assert known_at_detection(relabelled, end) == known_at_detection(full, end)
        assert [s.label for s in relabelled.samples] != [s.label for s in full.samples]

    def test_running_to_the_target_only_cancels_plans_whose_target_was_ahead(
        self, full: SymbolBuild
    ) -> None:
        """成立時價格已經越過停利的計畫，不會因為「沒成交就先到停利」被取消。"""
        ran_away = already_passed = 0
        for sample in full.samples:
            if sample.label is None:
                continue
            setup = sample.setup
            target_is_ahead = (setup.take_profit - setup.reference_price) * setup.direction.sign > 0
            already_passed += not target_is_ahead
            if sample.label.resolution.value == "target_before_entry":
                ran_away += 1
                assert target_is_ahead, setup.setup_id

        assert ran_away > 0
        assert already_passed > 0

    def test_only_valid_setups_have_features_and_labels(self, full: SymbolBuild) -> None:
        for sample in full.samples:
            is_valid = sample.setup.status.value == "valid"
            assert (sample.features is not None) == is_valid
            assert (sample.label is not None) == is_valid


class TestSplitBoundaries:
    def test_no_leak_is_reported(self, dataset: AssembledDataset) -> None:
        assert dataset.leaks == ()

    def test_earlier_segment_ends_an_embargo_before_the_next_one_starts(
        self, dataset: AssembledDataset
    ) -> None:
        starts = {
            role: min(item.setup.detected_at for item in dataset.samples if item.role is role)
            for role in (SplitRole.VALIDATION, SplitRole.TEST)
        }
        following = {SplitRole.TRAIN: SplitRole.VALIDATION, SplitRole.VALIDATION: SplitRole.TEST}

        for item in dataset.samples:
            if item.role in following:
                assert item.label is not None and item.label.label_end_time is not None
                assert item.label.label_end_time + EMBARGO <= starts[following[item.role]]

    def test_segments_do_not_interleave_in_time(self, dataset: AssembledDataset) -> None:
        order = [SplitRole.TRAIN, SplitRole.VALIDATION, SplitRole.TEST]
        kept = [item.role for item in dataset.samples if item.role in order]

        assert kept == sorted(kept, key=order.index)

    def test_samples_whose_outcome_is_unknown_are_left_out(self, dataset: AssembledDataset) -> None:
        for item in dataset.samples:
            if item.label is None or item.label.label_end_time is None:
                assert item.role is None


class TestReproducibility:
    def test_same_input_gives_the_same_checksum(
        self, five: list[Bar], dataset: AssembledDataset
    ) -> None:
        again = assemble(RECIPE, [build(five)])

        assert again.checksum == dataset.checksum
        assert again.samples == dataset.samples

    def test_different_prices_give_a_different_checksum(self, dataset: AssembledDataset) -> None:
        other = random_walk_bars(FIVE_MINUTE_BARS, seed=12, timeframe=M5)

        assert assemble(RECIPE, [build(other)]).checksum != dataset.checksum

    def test_checksum_is_the_same_in_another_process_with_another_hash_seed(self) -> None:
        # 集合與字典的走訪順序如果影響了結果，換一個雜湊種子就會露出來
        script = (
            "from tests.leakage.test_dataset_leakage import dataset_checksum;"
            "print(dataset_checksum(4500))"
        )
        checksums = set()
        for seed in ("1", "2"):
            done = subprocess.run(
                [sys.executable, "-c", script],
                cwd=BACKEND_ROOT,
                env={**os.environ, "PYTHONHASHSEED": seed},
                capture_output=True,
                text=True,
                check=True,
                timeout=120,
            )
            checksums.add(done.stdout.strip())

        assert checksums == {dataset_checksum(4500)}
