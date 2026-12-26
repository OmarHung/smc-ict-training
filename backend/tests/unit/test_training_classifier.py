"""分類模型的訓練：學得到已知的關係、沒有關係時如實回報，以及三段資料各自的用途不混用。"""

import json
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from app.modules.training import classifier as classifier_module
from app.modules.training.algorithms import LINEAR_MODEL_STEP, NOT_CONVERGED
from app.modules.training.classifier import ClassifierResult, fit_weights, train_classifier
from app.modules.training.gates import evaluate_gates
from app.modules.training.samples import TrainingDataError, TrainingSample, prepare
from app.modules.training.spec import (
    Algorithm,
    CalibrationMethod,
    ClassWeight,
    TrainingSpec,
    TrainingTask,
)
from tests.fixtures.training import FEATURE_NAMES, make_samples, require_algorithm

pytestmark = pytest.mark.unit

CLASSIFICATION = TrainingTask.CLASSIFICATION
ALGORITHMS = list(Algorithm)
# 小一點的模型，測試才跑得快；行為與預設值相同
FAST_PARAMS: dict[Algorithm, dict[str, Any]] = {
    Algorithm.LOGISTIC_REGRESSION: {},
    Algorithm.RANDOM_FOREST: {"n_estimators": 60},
    Algorithm.XGBOOST: {"n_estimators": 60},
    Algorithm.LIGHTGBM: {"n_estimators": 60},
}
PROBE = np.random.default_rng(99).normal(size=(40, len(FEATURE_NAMES)))


def spec_for(algorithm: Algorithm, **overrides: Any) -> TrainingSpec:
    require_algorithm(algorithm)
    return TrainingSpec(CLASSIFICATION, algorithm, FAST_PARAMS[algorithm], **overrides)


def train(
    algorithm: Algorithm, samples: list[TrainingSample], **overrides: Any
) -> ClassifierResult:
    return train_classifier(spec_for(algorithm, **overrides), prepare(samples, FEATURE_NAMES))


@pytest.fixture(scope="module")
def informative() -> list[TrainingSample]:
    return make_samples(1500, seed=1, signal=1.5)


@pytest.fixture(scope="module")
def uninformative() -> list[TrainingSample]:
    return make_samples(1500, seed=2, signal=0.0)


def with_changed(samples: list[TrainingSample], split: str, **changes: Any) -> list[TrainingSample]:
    return [replace(s, **changes) if s.split == split else s for s in samples]


def flipped(sample: TrainingSample) -> str:
    return "sl_first" if sample.outcome == "tp_first" else "tp_first"


class TestLearning:
    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_model_learns_a_real_relationship(
        self, algorithm: Algorithm, informative: list[TrainingSample]
    ) -> None:
        result = train(algorithm, informative)

        test = result.report["splits"]["test"]
        assert test["calibrated"]["roc_auc_tp"] > 0.75
        assert test["comparison"]["log_loss_improvement"]["is_better"] is True
        assert result.report["verdict"]["beats_baseline"] is True
        assert "這不代表它可以獲利" in result.report["verdict"]["summary"]

    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_model_is_not_reported_as_better_when_features_carry_no_information(
        self, algorithm: Algorithm, uninformative: list[TrainingSample]
    ) -> None:
        result = train(algorithm, uninformative)

        verdict = result.report["verdict"]
        assert verdict["beats_baseline"] is False
        assert any(phrase in verdict["summary"] for phrase in ("沒有證據", "不應該使用"))

    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_a_shift_in_class_shares_does_not_make_a_noise_model_look_better(
        self, algorithm: Algorithm
    ) -> None:
        """停利的比例在訓練集之後下降、特徵全是雜訊：校準器光靠驗證集的比例不可以算成模型的功勞。"""
        seeds = range(6)

        reports = [
            train(algorithm, make_samples(2000, seed=seed, signal=0.0, train_bias=1.0)).report
            for seed in seeds
        ]

        assert sum(report["verdict"]["beats_baseline"] for report in reports) <= 1
        assert sum(evaluate_gates(report).passed for report in reports) == 0

    @pytest.mark.parametrize("algorithm", [Algorithm.LOGISTIC_REGRESSION, Algorithm.RANDOM_FOREST])
    def test_a_class_missing_from_training_does_not_make_a_noise_model_look_better(
        self, algorithm: Algorithm
    ) -> None:
        """訓練集沒有持有到期、之後才出現：基準不可以因為給它 0 的機率而輸掉。"""
        seeds = range(6)

        reports = [
            train(
                algorithm, make_samples(2000, seed=seed, signal=0.0, train_timeout_share=0.0)
            ).report
            for seed in seeds
        ]

        assert sum(report["verdict"]["beats_baseline"] for report in reports) <= 1
        assert all(report["splits"]["test"]["baseline"]["log_loss"] < 1.0 for report in reports)
        assert all(
            any("校準之後的機率只反映驗證集裡這些結果的比例" in text for text in report["warnings"])
            for report in reports
        )

    def test_a_real_relationship_still_beats_the_baseline_when_class_shares_shift(self) -> None:
        samples = make_samples(2000, seed=5, signal=1.5, train_bias=1.0)

        report = train(Algorithm.LOGISTIC_REGRESSION, samples).report

        assert report["verdict"]["beats_baseline"] is True

    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_training_twice_gives_exactly_the_same_model(
        self, algorithm: Algorithm, informative: list[TrainingSample]
    ) -> None:
        first = train(algorithm, informative)
        second = train(algorithm, informative)

        assert np.array_equal(first.model.probabilities(PROBE), second.model.probabilities(PROBE))
        assert first.report == second.report

    def test_seed_changes_a_randomised_model(self, informative: list[TrainingSample]) -> None:
        first = train(Algorithm.RANDOM_FOREST, informative, seed=1)
        second = train(Algorithm.RANDOM_FOREST, informative, seed=2)

        assert not np.array_equal(
            first.model.probabilities(PROBE), second.model.probabilities(PROBE)
        )


class TestOutput:
    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_probabilities_cover_the_three_classes_and_sum_to_one(
        self, algorithm: Algorithm, informative: list[TrainingSample]
    ) -> None:
        result = train(algorithm, informative)

        output = result.model.probabilities(PROBE)
        assert output.shape == (40, 3)
        assert output.sum(axis=1) == pytest.approx(1.0)
        assert ((output >= 0) & (output <= 1)).all()

    def test_predictions_are_the_calibrated_output_for_each_segment(
        self, informative: list[TrainingSample]
    ) -> None:
        data = prepare(informative, FEATURE_NAMES)
        result = train(Algorithm.LOGISTIC_REGRESSION, informative)

        assert set(result.predictions) == {"train", "validation", "test"}
        assert np.array_equal(
            result.predictions["test"], result.model.probabilities(data.test.features)
        )

    def test_missing_values_are_accepted(self, informative: list[TrainingSample]) -> None:
        result = train(Algorithm.LOGISTIC_REGRESSION, informative)
        holes = PROBE.copy()
        holes[:, 2] = np.nan

        assert np.isfinite(result.model.probabilities(holes)).all()

    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_class_never_seen_in_training_gets_zero_probability_and_a_warning(
        self, algorithm: Algorithm
    ) -> None:
        samples = make_samples(600, seed=3, timeout_share=0.0)

        result = train(algorithm, samples, calibration=CalibrationMethod.NONE)

        assert result.model.present == (0, 1)
        assert (result.model.probabilities(PROBE)[:, 2] == 0).all()
        assert any("訓練集沒有 timeout 的樣本" in text for text in result.report["warnings"])

    def test_training_data_with_a_single_result_is_rejected(self) -> None:
        samples = [
            replace(s, outcome="sl_first") if s.split == "train" else s
            for s in make_samples(300, seed=3)
        ]

        with pytest.raises(TrainingDataError, match="全部是 sl"):
            train(Algorithm.LOGISTIC_REGRESSION, samples)


class TestReport:
    def test_report_is_plain_json_with_every_section(
        self, informative: list[TrainingSample]
    ) -> None:
        report = train(Algorithm.LOGISTIC_REGRESSION, informative).report

        restored = json.loads(json.dumps(report, allow_nan=False))
        assert restored["task"] == "classification"
        assert restored["classes"] == ["tp", "sl", "timeout"]
        assert restored["sample_counts"] == {"train": 1050, "validation": 225, "test": 225}
        assert restored["feature_count"] == len(FEATURE_NAMES)
        assert set(restored["splits"]) == {"train", "validation", "test"}
        assert set(restored["splits"]["test"]) == {
            "uncalibrated",
            "calibrated",
            "baseline",
            "comparison",
            "uncalibrated_skill",
        }

    def test_without_calibration_the_baseline_is_the_class_share_of_the_training_set(
        self, informative: list[TrainingSample]
    ) -> None:
        data = prepare(informative, FEATURE_NAMES)
        report = train(
            Algorithm.LOGISTIC_REGRESSION, informative, calibration=CalibrationMethod.NONE
        ).report

        shares = (np.bincount(data.train.classes, minlength=3) / len(data.train)).tolist()
        assert report["baseline"]["kind"] == "class_prior"
        assert report["baseline"]["fitted_on"] == "train"
        assert list(report["baseline"]["probabilities"].values()) == pytest.approx(shares)
        assert list(report["baseline"]["train_probabilities"].values()) == pytest.approx(shares)

    @pytest.mark.parametrize("method", [CalibrationMethod.SIGMOID, CalibrationMethod.ISOTONIC])
    def test_a_calibrated_model_is_compared_with_a_baseline_calibrated_the_same_way(
        self, method: CalibrationMethod
    ) -> None:
        """基準經過同樣的校準之後，回答的是驗證集的比例（校準器看到的那一份資料）。"""
        samples = make_samples(2000, seed=4, signal=0.0, train_bias=1.0)
        data = prepare(samples, FEATURE_NAMES)

        report = train(Algorithm.LOGISTIC_REGRESSION, samples, calibration=method).report

        train_shares = np.bincount(data.train.classes, minlength=3) / len(data.train)
        later_shares = np.bincount(data.validation.classes, minlength=3) / len(data.validation)
        baseline = report["baseline"]
        assert baseline["kind"] == "calibrated_class_prior"
        assert baseline["fitted_on"] == "train+validation"
        assert list(baseline["train_probabilities"].values()) == pytest.approx(train_shares)
        assert list(baseline["probabilities"].values()) == pytest.approx(later_shares, abs=0.01)
        assert sum(baseline["probabilities"].values()) == pytest.approx(1.0)
        assert abs(train_shares[0] - later_shares[0]) > 0.15  # 這份資料的比例確實改變了

    def test_without_calibration_there_is_no_calibrated_section(
        self, informative: list[TrainingSample]
    ) -> None:
        report = train(
            Algorithm.LOGISTIC_REGRESSION, informative, calibration=CalibrationMethod.NONE
        ).report

        assert report["calibration"] == {
            "method": "none",
            "fitted_on": None,
            "parameters": report["calibration"]["parameters"],
        }
        assert report["splits"]["test"]["calibrated"] is None
        assert not any("校準器" in note for note in report["notes"])

    def test_calibrated_report_says_validation_numbers_are_optimistic(
        self, informative: list[TrainingSample]
    ) -> None:
        report = train(Algorithm.XGBOOST, informative).report

        assert report["calibration"]["fitted_on"] == "validation"
        assert any("驗證集「校準後」的指標偏樂觀" in note for note in report["notes"])

    def test_small_datasets_carry_warnings(self) -> None:
        report = train(Algorithm.LOGISTIC_REGRESSION, make_samples(300, seed=4)).report

        assert any("訓練集只有 210 筆" in text for text in report["warnings"])
        assert any("測試集只有 45 筆" in text for text in report["warnings"])

    def test_large_enough_dataset_has_no_size_warning(
        self, informative: list[TrainingSample]
    ) -> None:
        report = train(Algorithm.LOGISTIC_REGRESSION, informative).report

        assert not any("只有" in text for text in report["warnings"])

    def test_a_model_that_did_not_converge_says_so_in_the_report(
        self, informative: list[TrainingSample], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real_fit = classifier_module.fit

        def not_converged(*inputs: Any) -> tuple[str, ...]:
            real_fit(*inputs)
            return (NOT_CONVERGED,)

        monkeypatch.setattr(classifier_module, "fit", not_converged)

        report = train(Algorithm.LOGISTIC_REGRESSION, informative).report

        assert NOT_CONVERGED in report["warnings"]

    def test_a_model_that_converged_has_no_such_warning(
        self, informative: list[TrainingSample]
    ) -> None:
        report = train(Algorithm.LOGISTIC_REGRESSION, informative).report

        assert NOT_CONVERGED not in report["warnings"]

    def test_overfitting_is_pointed_out(self, uninformative: list[TrainingSample]) -> None:
        require_algorithm(Algorithm.XGBOOST)
        spec = TrainingSpec(
            CLASSIFICATION,
            Algorithm.XGBOOST,
            {"n_estimators": 400, "max_depth": 8, "learning_rate": 0.3, "min_child_weight": 0.0},
        )

        report = train_classifier(spec, prepare(uninformative, FEATURE_NAMES)).report

        assert any("模型可能過度配適訓練資料" in text for text in report["warnings"])

    def test_overfitting_is_pointed_out_even_when_calibration_flattens_the_output(
        self, uninformative: list[TrainingSample]
    ) -> None:
        # 預設的 LightGBM 會記住訓練集的雜訊；校準把輸出壓平之後，
        # 「校準後」的訓練集指標看起來和測試集差不多，只有校準前的看得出來
        require_algorithm(Algorithm.LIGHTGBM)
        spec = TrainingSpec(CLASSIFICATION, Algorithm.LIGHTGBM)

        report = train_classifier(spec, prepare(uninformative, FEATURE_NAMES)).report

        train_split, test_split = report["splits"]["train"], report["splits"]["test"]
        after = (
            train_split["comparison"]["log_loss_skill"] - test_split["comparison"]["log_loss_skill"]
        )
        assert after < 0.2
        assert train_split["uncalibrated"]["log_loss"] < train_split["baseline"]["log_loss"]
        assert test_split["uncalibrated"]["log_loss"] > test_split["baseline"]["log_loss"]
        assert any(
            "校準之前" in text and "模型可能過度配適訓練資料" in text for text in report["warnings"]
        )

    def test_a_model_that_holds_up_on_the_test_split_is_not_called_overfitted(
        self, informative: list[TrainingSample]
    ) -> None:
        report = train(Algorithm.LOGISTIC_REGRESSION, informative).report

        assert not any("過度配適" in text for text in report["warnings"])

    def test_scores_that_run_against_the_outcome_on_validation_are_pointed_out(
        self, informative: list[TrainingSample]
    ) -> None:
        # 驗證集的結果與訓練集學到的關係相反：校準器只能把分數反過來用
        reversed_validation = [
            replace(sample, outcome=flipped(sample)) if sample.split == "validation" else sample
            for sample in informative
        ]

        report = train(Algorithm.LOGISTIC_REGRESSION, reversed_validation).report

        assert report["calibration"]["parameters"]["tp"]["slope"] < 0
        assert any("校準的斜率" in text and "方向相反" in text for text in report["warnings"])

    def test_scores_that_agree_with_the_outcome_carry_no_slope_warning(
        self, informative: list[TrainingSample]
    ) -> None:
        report = train(Algorithm.LOGISTIC_REGRESSION, informative).report

        assert report["calibration"]["parameters"]["tp"]["slope"] > 0
        assert not any("校準的斜率" in text for text in report["warnings"])


class TestWeights:
    def test_dataset_weights_are_used_by_default(self, informative: list[TrainingSample]) -> None:
        data = prepare(informative, FEATURE_NAMES)
        spec = TrainingSpec(CLASSIFICATION, Algorithm.LOGISTIC_REGRESSION)

        assert np.array_equal(fit_weights(spec, data.train), data.train.weights)
        assert fit_weights(spec, data.train) is not data.train.weights

    def test_weights_can_be_turned_off(self, informative: list[TrainingSample]) -> None:
        data = prepare(informative, FEATURE_NAMES)
        spec = TrainingSpec(CLASSIFICATION, Algorithm.LOGISTIC_REGRESSION, use_sample_weight=False)

        assert (fit_weights(spec, data.train) == 1.0).all()

    def test_balanced_gives_every_class_the_same_total_weight(
        self, informative: list[TrainingSample]
    ) -> None:
        data = prepare(informative, FEATURE_NAMES)
        spec = TrainingSpec(
            CLASSIFICATION,
            Algorithm.LOGISTIC_REGRESSION,
            use_sample_weight=False,
            class_weight=ClassWeight.BALANCED,
        )

        weights = fit_weights(spec, data.train)

        totals = [weights[data.train.classes == index].sum() for index in range(3)]
        assert totals == pytest.approx([len(data.train) / 3] * 3)

    def test_weights_change_the_model(self, informative: list[TrainingSample]) -> None:
        weighted = train(Algorithm.LOGISTIC_REGRESSION, informative)
        unweighted = train(Algorithm.LOGISTIC_REGRESSION, informative, use_sample_weight=False)

        assert not np.array_equal(
            weighted.model.raw_probabilities(PROBE), unweighted.model.raw_probabilities(PROBE)
        )


@pytest.mark.leakage
class TestSegmentsAreNotMixed:
    """測試集不可以影響模型與校準器；驗證集只可以影響校準器。"""

    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_test_set_changes_neither_the_model_nor_the_calibrator(
        self, algorithm: Algorithm, informative: list[TrainingSample]
    ) -> None:
        original = train(algorithm, informative)
        changed_samples = [
            (
                replace(s, outcome=flipped(s), features={**s.features, "signal_0": 99.0})
                if s.split == "test"
                else s
            )
            for s in informative
        ]

        changed = train(algorithm, changed_samples)

        assert np.array_equal(
            original.model.probabilities(PROBE), changed.model.probabilities(PROBE)
        )
        assert original.model.calibrator == changed.model.calibrator
        assert original.report["splits"]["train"] == changed.report["splits"]["train"]
        assert original.report["splits"]["test"] != changed.report["splits"]["test"]

    @pytest.mark.parametrize("algorithm", ALGORITHMS)
    def test_validation_set_changes_the_calibrator_but_not_the_model(
        self, algorithm: Algorithm, informative: list[TrainingSample]
    ) -> None:
        original = train(algorithm, informative)
        changed_samples = [
            replace(s, outcome=flipped(s)) if s.split == "validation" else s for s in informative
        ]

        changed = train(algorithm, changed_samples)

        assert np.array_equal(
            original.model.raw_probabilities(PROBE), changed.model.raw_probabilities(PROBE)
        )
        assert original.model.calibrator != changed.model.calibrator

    def test_imputation_and_scaling_use_training_statistics_only(
        self, informative: list[TrainingSample]
    ) -> None:
        original = train(Algorithm.LOGISTIC_REGRESSION, informative)
        shifted = [
            replace(s, features={**s.features, "noise_0": 1000.0}) if s.split != "train" else s
            for s in informative
        ]

        changed = train(Algorithm.LOGISTIC_REGRESSION, shifted)

        before, after = original.model.estimator, changed.model.estimator
        train_values = [
            s.features["noise_0"]
            for s in informative
            if s.split == "train" and s.features["noise_0"] is not None
        ]
        column = FEATURE_NAMES.index("noise_0")
        assert before["impute"].statistics_[column] == pytest.approx(np.median(train_values))
        assert np.array_equal(before["impute"].statistics_, after["impute"].statistics_)
        assert np.array_equal(before["scale"].mean_, after["scale"].mean_)
        assert np.array_equal(before[LINEAR_MODEL_STEP].coef_, after[LINEAR_MODEL_STEP].coef_)

    def test_purged_and_untraded_samples_have_no_influence(
        self, informative: list[TrainingSample]
    ) -> None:
        original = train(Algorithm.LOGISTIC_REGRESSION, informative)
        extra = [
            replace(s, setup_id=f"x{i}", split="purged", outcome=flipped(s))
            for i, s in enumerate(informative[:200])
        ]

        changed = train(Algorithm.LOGISTIC_REGRESSION, informative + extra)

        assert np.array_equal(
            original.model.probabilities(PROBE), changed.model.probabilities(PROBE)
        )
        assert original.report == changed.report


class TestSelection:
    def test_report_says_whether_the_top_scores_did_better_on_the_test_split(
        self, informative: list[TrainingSample]
    ) -> None:
        result = train(Algorithm.LOGISTIC_REGRESSION, informative)

        selection = result.report["selection"]
        test_rows = [s for s in informative if s.split == "test"]
        assert selection["score"] == "p_tp"
        assert selection["split"] == "test"
        assert selection["count"] == len(test_rows)
        assert selection["mean_r"] == pytest.approx(
            float(np.mean([s.realized_r_net for s in test_rows]))
        )
        assert selection["lift"]["is_positive"] is True

    def test_no_signal_means_no_lift(self, uninformative: list[TrainingSample]) -> None:
        result = train(Algorithm.LOGISTIC_REGRESSION, uninformative)

        selection = result.report["selection"]
        assert selection["lift"] is None or selection["lift"]["is_positive"] is False

    @pytest.mark.leakage
    def test_selection_uses_only_the_test_split(self, informative: list[TrainingSample]) -> None:
        changed = with_changed(informative, "train", realized_r_net=50.0)

        original = train(Algorithm.LOGISTIC_REGRESSION, informative).report["selection"]
        altered = train(Algorithm.LOGISTIC_REGRESSION, changed).report["selection"]

        assert original == altered
