"""Expected R 模型的訓練：學得到已知的關係、沒有關係時如實回報，以及只用訓練集配適。"""

import json
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from app.modules.training.regressor import PRIMARY_TARGET, RegressorResult, train_regressor
from app.modules.training.samples import (
    REGRESSION_TARGETS,
    SPLIT_ORDER,
    TrainingDataError,
    TrainingSample,
    prepare,
)
from app.modules.training.spec import (
    Algorithm,
    CalibrationMethod,
    ClassWeight,
    TrainingSpec,
    TrainingTask,
)
from tests.fixtures.training import FEATURE_NAMES, make_samples, require_algorithm

pytestmark = pytest.mark.unit

REGRESSION = TrainingTask.REGRESSION
ALGORITHMS = [Algorithm.RANDOM_FOREST, Algorithm.XGBOOST, Algorithm.LIGHTGBM]
FAST_PARAMS = {"n_estimators": 60}
PROBE = np.random.default_rng(99).normal(size=(40, len(FEATURE_NAMES)))


def spec_for(algorithm: Algorithm, **overrides: Any) -> TrainingSpec:
    require_algorithm(algorithm)
    settings = {
        "params": FAST_PARAMS,
        "calibration": CalibrationMethod.NONE,
        "class_weight": ClassWeight.NONE,
        **overrides,
    }
    return TrainingSpec(REGRESSION, algorithm, **settings)


def train(algorithm: Algorithm, samples: list[TrainingSample], **overrides: Any) -> RegressorResult:
    return train_regressor(spec_for(algorithm, **overrides), prepare(samples, FEATURE_NAMES))


def with_noise_targets(samples: list[TrainingSample], seed: int) -> list[TrainingSample]:
    """把四個目標都換成與特徵無關的亂數。"""
    rng = np.random.default_rng(seed)
    return [
        replace(
            sample,
            realized_r_net=float(rng.normal()),
            mfe_r=float(rng.random()),
            mae_r=float(rng.random()),
            bars_held=int(rng.integers(1, 40)),
        )
        for sample in samples
    ]


def with_changed(samples: list[TrainingSample], split: str, **changes: Any) -> list[TrainingSample]:
    return [replace(s, **changes) if s.split == split else s for s in samples]


@pytest.fixture(scope="module")
def informative() -> list[TrainingSample]:
    return make_samples(1500, seed=1, signal=1.5)


@pytest.fixture(scope="module")
def uninformative() -> list[TrainingSample]:
    return with_noise_targets(make_samples(1500, seed=2, signal=0.0), seed=3)


@pytest.fixture(scope="module")
def result(informative: list[TrainingSample]) -> RegressorResult:
    return train(Algorithm.RANDOM_FOREST, informative)


class TestLearning:
    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_a_real_relationship_is_learned_and_reported_as_better_than_the_mean(
        self, algorithm: Algorithm, informative: list[TrainingSample]
    ) -> None:
        report = train(algorithm, informative).report

        test = report["splits"]["test"][PRIMARY_TARGET]
        assert report["verdict"]["beats_baseline"] is True
        assert test["comparison"]["squared_error_improvement"]["low"] > 0
        assert test["model"]["rmse"] < test["baseline"]["rmse"]
        assert test["model"]["spearman"] > 0.3
        assert "不代表它可以獲利" in report["verdict"]["summary"]

    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_targets_unrelated_to_the_features_are_not_reported_as_learned(
        self, algorithm: Algorithm, uninformative: list[TrainingSample]
    ) -> None:
        report = train(algorithm, uninformative).report

        assert report["verdict"]["beats_baseline"] is False
        assert "不代表它可以獲利" not in report["verdict"]["summary"]
        assert any(phrase in report["verdict"]["summary"] for phrase in ("沒有證據", "不應該使用"))

    def test_a_target_that_is_pure_noise_is_not_better_even_when_others_are(
        self, informative: list[TrainingSample]
    ) -> None:
        # 合成資料的 bars_held 與特徵無關
        report = train(Algorithm.RANDOM_FOREST, informative).report

        change = report["splits"]["test"]["bars_held"]["comparison"]
        assert change["squared_error_improvement"]["is_better"] is False

    def test_a_model_worse_than_the_mean_is_called_unusable(self) -> None:
        # 訓練集的關係在測試集反過來：模型會比「回答平均值」差
        samples = make_samples(1500, seed=4, signal=2.0)
        flipped = [
            (
                replace(s, features={**s.features, "signal_0": -s.features["signal_0"] * 3})
                if s.split == "test"
                else s
            )
            for s in samples
        ]
        flipped = [
            (
                replace(s, features={**s.features, "signal_1": -s.features["signal_1"] * 3})
                if s.split == "test"
                else s
            )
            for s in flipped
        ]

        report = train(Algorithm.RANDOM_FOREST, flipped).report

        assert report["verdict"]["beats_baseline"] is False
        assert "不應該使用" in report["verdict"]["summary"]


class TestOutput:
    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_every_target_gets_one_finite_prediction_per_row(
        self, algorithm: Algorithm, informative: list[TrainingSample]
    ) -> None:
        model = train(algorithm, informative).model

        predicted = model.predict(PROBE)

        assert tuple(predicted) == REGRESSION_TARGETS
        for values in predicted.values():
            assert values.shape == (len(PROBE),)
            assert np.isfinite(values).all()

    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_rows_with_missing_features_still_get_predictions(
        self, algorithm: Algorithm, informative: list[TrainingSample]
    ) -> None:
        model = train(algorithm, informative).model
        gaps = PROBE.copy()
        gaps[::3, 2] = np.nan
        gaps[::2, 5] = np.nan

        predicted = model.predict(gaps)

        assert all(np.isfinite(values).all() for values in predicted.values())

    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_training_twice_with_the_same_spec_gives_the_same_model(
        self, algorithm: Algorithm, informative: list[TrainingSample]
    ) -> None:
        first = train(algorithm, informative)
        second = train(algorithm, informative)

        for target in REGRESSION_TARGETS:
            assert np.array_equal(
                first.model.predict(PROBE)[target], second.model.predict(PROBE)[target]
            )
        assert first.report == second.report

    def test_stored_predictions_match_the_rows_of_each_split(
        self, informative: list[TrainingSample]
    ) -> None:
        data = prepare(informative, FEATURE_NAMES)
        result = train_regressor(spec_for(Algorithm.RANDOM_FOREST), data)

        for name in SPLIT_ORDER:
            again = result.model.predict(data.split(name).features)
            for target in REGRESSION_TARGETS:
                assert np.array_equal(result.predictions[name][target], again[target])
                assert len(result.predictions[name][target]) == len(data.split(name))


class TestReport:
    def test_the_report_can_be_stored_as_json(self, result: RegressorResult) -> None:
        text = json.dumps(result.report, allow_nan=False)

        assert json.loads(text) == result.report

    def test_it_names_the_task_targets_and_sample_counts(
        self, result: RegressorResult, informative: list[TrainingSample]
    ) -> None:
        report = result.report

        assert report["task"] == "regression"
        assert report["targets"] == list(REGRESSION_TARGETS)
        assert report["primary_target"] == "realized_r_net"
        assert report["feature_count"] == len(FEATURE_NAMES)
        assert report["sample_counts"] == {
            name: sum(s.split == name for s in informative) for name in SPLIT_ORDER
        }

    def test_the_baseline_is_the_mean_of_the_training_split(
        self, result: RegressorResult, informative: list[TrainingSample]
    ) -> None:
        train_rows = [s for s in informative if s.split == "train"]

        for target in REGRESSION_TARGETS:
            expected = float(np.mean([getattr(s, target) for s in train_rows]))
            assert result.report["baseline"]["values"][target] == pytest.approx(expected)
            for name in SPLIT_ORDER:
                split = result.report["splits"][name][target]
                assert split["baseline"]["mean_predicted"] == pytest.approx(expected)
                assert split["comparison"]["baseline_value"] == pytest.approx(expected)
        assert result.report["baseline"]["kind"] == "training_mean"
        assert result.report["baseline"]["fitted_on"] == "train"

    def test_the_report_is_keyed_by_split_first_like_the_classifier_report(
        self, result: RegressorResult
    ) -> None:
        assert list(result.report["splits"]) == list(SPLIT_ORDER)
        for name in SPLIT_ORDER:
            assert list(result.report["splits"][name]) == list(REGRESSION_TARGETS)

    def test_every_split_lists_the_model_the_baseline_and_their_comparison(
        self, result: RegressorResult
    ) -> None:
        for target in REGRESSION_TARGETS:
            for name in SPLIT_ORDER:
                split = result.report["splits"][name][target]
                assert set(split) == {"model", "baseline", "comparison"}
                assert split["model"]["count"] == result.report["sample_counts"][name]

    def test_the_verdict_is_about_net_r_on_the_test_split(self, result: RegressorResult) -> None:
        verdict = result.report["verdict"]
        test = result.report["splits"]["test"][PRIMARY_TARGET]

        assert verdict["target"] == "realized_r_net"
        assert verdict["metric"] == "squared_error"
        assert (
            verdict["beats_baseline"]
            is test["comparison"]["squared_error_improvement"]["is_better"]
        )

    def test_enough_samples_produce_no_sample_size_warning(self) -> None:
        result = train(Algorithm.RANDOM_FOREST, make_samples(1500, seed=1))

        assert not any("筆有成交的樣本" in warning for warning in result.report["warnings"])

    def test_small_splits_are_called_out(self) -> None:
        result = train(Algorithm.RANDOM_FOREST, make_samples(300, seed=5))

        warnings = result.report["warnings"]
        assert any(warning.startswith("訓練集只有 210 筆") for warning in warnings)
        assert any(warning.startswith("測試集只有 45 筆") for warning in warnings)

    def test_a_model_that_memorises_the_training_split_is_flagged(self) -> None:
        samples = with_noise_targets(make_samples(600, seed=6, signal=0.0), seed=7)

        result = train(
            Algorithm.RANDOM_FOREST,
            samples,
            params={"n_estimators": 60, "max_depth": 30, "min_samples_leaf": 1},
        )

        assert any("過度配適" in warning for warning in result.report["warnings"])


class TestWeights:
    def test_dataset_weights_change_the_model_when_they_are_used(
        self, informative: list[TrainingSample]
    ) -> None:
        reweighted = [
            replace(s, sample_weight=0.05 if index % 2 else 5.0)
            for index, s in enumerate(informative)
        ]

        original = train(Algorithm.RANDOM_FOREST, informative).model.predict(PROBE)
        changed = train(Algorithm.RANDOM_FOREST, reweighted).model.predict(PROBE)

        assert not np.array_equal(original[PRIMARY_TARGET], changed[PRIMARY_TARGET])

    def test_dataset_weights_are_ignored_when_switched_off(
        self, informative: list[TrainingSample]
    ) -> None:
        reweighted = [
            replace(s, sample_weight=0.05 if index % 2 else 5.0)
            for index, s in enumerate(informative)
        ]

        original = train(Algorithm.RANDOM_FOREST, informative, use_sample_weight=False)
        changed = train(Algorithm.RANDOM_FOREST, reweighted, use_sample_weight=False)

        assert np.array_equal(
            original.model.predict(PROBE)[PRIMARY_TARGET],
            changed.model.predict(PROBE)[PRIMARY_TARGET],
        )


class TestInput:
    def test_a_traded_sample_without_a_target_is_refused(
        self, informative: list[TrainingSample]
    ) -> None:
        broken = [replace(informative[0], mfe_r=None), *informative[1:]]

        with pytest.raises(TrainingDataError, match="沒有 mfe_r"):
            train(Algorithm.RANDOM_FOREST, broken)


@pytest.mark.leakage
class TestOnlyTheTrainingSplitIsFitted:
    """驗證集與測試集的內容不能影響模型與基準。"""

    @pytest.mark.parametrize("split", ["validation", "test"])
    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_changing_later_targets_does_not_change_the_model(
        self, algorithm: Algorithm, split: str, informative: list[TrainingSample]
    ) -> None:
        changed = with_changed(
            informative, split, realized_r_net=9.0, mfe_r=9.0, mae_r=9.0, bars_held=1
        )

        original = train(algorithm, informative)
        altered = train(algorithm, changed)

        for target in REGRESSION_TARGETS:
            assert np.array_equal(
                original.model.predict(PROBE)[target], altered.model.predict(PROBE)[target]
            )
            assert (
                original.report["baseline"]["values"][target]
                == altered.report["baseline"]["values"][target]
            )

    @pytest.mark.parametrize("split", ["validation", "test"])
    def test_changing_later_features_does_not_change_the_model(
        self, split: str, informative: list[TrainingSample]
    ) -> None:
        changed = [
            replace(s, features={**s.features, "signal_0": 100.0}) if s.split == split else s
            for s in informative
        ]

        original = train(Algorithm.RANDOM_FOREST, informative)
        altered = train(Algorithm.RANDOM_FOREST, changed)

        for target in REGRESSION_TARGETS:
            assert np.array_equal(
                original.model.predict(PROBE)[target], altered.model.predict(PROBE)[target]
            )
            assert (
                original.report["splits"]["train"][target]
                == altered.report["splits"]["train"][target]
            )

    def test_changing_training_targets_does_change_the_model(
        self, informative: list[TrainingSample]
    ) -> None:
        # 對照組：確認上面的測試不是因為模型根本不看資料才通過
        changed = with_changed(informative, "train", realized_r_net=9.0)

        original = train(Algorithm.RANDOM_FOREST, informative).model.predict(PROBE)
        altered = train(Algorithm.RANDOM_FOREST, changed).model.predict(PROBE)

        assert not np.array_equal(original[PRIMARY_TARGET], altered[PRIMARY_TARGET])


class TestSelection:
    def test_report_says_whether_the_top_predictions_did_better_on_the_test_split(
        self, result: RegressorResult, informative: list[TrainingSample]
    ) -> None:
        selection = result.report["selection"]
        test_rows = [s for s in informative if s.split == "test"]

        assert selection["score"] == "expected_r"
        assert selection["split"] == "test"
        assert selection["count"] == len(test_rows)
        assert selection["lift"]["is_positive"] is True

    def test_noise_targets_show_no_lift(self, uninformative: list[TrainingSample]) -> None:
        selection = train(Algorithm.RANDOM_FOREST, uninformative).report["selection"]

        assert selection["lift"] is None or selection["lift"]["is_positive"] is False
