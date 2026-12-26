"""評估指標與機率校準：以可以手算的小例子與已知分布的合成資料驗證。"""

import inspect
import json
import math
import tracemalloc

import numpy as np
import pytest
from scipy.special import expit, logit

from app.core import bootstrap
from app.core.bootstrap import block_length, bootstrap_mean
from app.modules.training.calibration import IDENTITY, fit_calibrator
from app.modules.training.metrics import (
    calibration_bins,
    calibration_noise,
    class_prior,
    classification_comparison,
    classification_metrics,
    expected_calibration_error,
    improvement,
    per_sample_brier,
    per_sample_log_loss,
    regression_comparison,
    regression_metrics,
)
from app.modules.training.spec import CalibrationMethod

pytestmark = pytest.mark.unit

TP, SL, TIMEOUT = 0, 1, 2


def three_class(tp_probability: np.ndarray) -> np.ndarray:
    """把 P(TP) 補成三個類別的機率（沒有 timeout）。"""
    return np.column_stack([tp_probability, 1.0 - tp_probability, np.zeros_like(tp_probability)])


def overconfident_case(
    count: int = 4000, seed: int = 0
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """真實機率、實際結果，以及一個把 log-odds 放大三倍的「過度自信」模型的輸出。"""
    rng = np.random.default_rng(seed)
    truth = expit(rng.normal(0.0, 1.0, size=count))
    classes = np.where(rng.random(count) < truth, TP, SL)
    return truth, classes, three_class(expit(3.0 * logit(truth)))


class TestPerSampleLosses:
    def test_log_loss_is_minus_log_of_the_probability_given_to_what_happened(self) -> None:
        probabilities = np.array([[0.7, 0.2, 0.1], [0.5, 0.25, 0.25], [0.2, 0.3, 0.5]])

        loss = per_sample_log_loss(np.array([TP, SL, TIMEOUT]), probabilities)

        assert loss == pytest.approx([-math.log(0.7), -math.log(0.25), -math.log(0.5)])

    def test_zero_probability_for_what_happened_is_a_large_finite_loss(self) -> None:
        loss = per_sample_log_loss(np.array([TP]), np.array([[0.0, 1.0, 0.0]]))

        assert loss[0] == pytest.approx(-math.log(1e-12))

    def test_brier_sums_the_squared_errors_over_the_classes(self) -> None:
        brier = per_sample_brier(np.array([TP, SL]), np.array([[0.7, 0.2, 0.1], [0.0, 1.0, 0.0]]))

        assert brier == pytest.approx([0.3**2 + 0.2**2 + 0.1**2, 0.0])


class TestClassificationMetrics:
    def test_hand_computed_example(self) -> None:
        classes = np.array([TP, SL, SL, TIMEOUT])
        probabilities = np.array(
            [[0.6, 0.3, 0.1], [0.2, 0.7, 0.1], [0.5, 0.4, 0.1], [0.3, 0.3, 0.4]]
        )

        metrics = classification_metrics(classes, probabilities)

        assert metrics["count"] == 4
        assert metrics["class_counts"] == {"tp": 1, "sl": 2, "timeout": 1}
        assert metrics["tp_rate"] == 0.25
        assert metrics["mean_predicted_tp"] == pytest.approx(0.4)
        assert metrics["log_loss"] == pytest.approx(
            -(math.log(0.6) + math.log(0.7) + math.log(0.4) + math.log(0.4)) / 4
        )
        assert metrics["brier_tp"] == pytest.approx((0.4**2 + 0.2**2 + 0.5**2 + 0.3**2) / 4)
        assert metrics["accuracy"] == 0.75
        assert metrics["confusion_matrix"] == [[1, 0, 0], [1, 1, 0], [0, 0, 1]]
        assert metrics["roc_auc_tp"] == 1.0

    def test_perfect_predictions(self) -> None:
        classes = np.array([TP, SL, TP, SL] * 10)

        metrics = classification_metrics(classes, np.eye(3)[classes])

        assert metrics["log_loss"] == pytest.approx(0.0, abs=1e-9)
        assert metrics["brier_multiclass"] == 0.0
        assert metrics["expected_calibration_error_tp"] == 0.0
        assert (metrics["roc_auc_tp"], metrics["pr_auc_tp"]) == (1.0, 1.0)

    @pytest.mark.parametrize("only", [TP, SL])
    def test_auc_is_unknown_when_only_one_result_occurs(self, only: int) -> None:
        classes = np.full(10, only)

        metrics = classification_metrics(classes, np.full((10, 3), 1 / 3))

        assert metrics["roc_auc_tp"] is None
        assert metrics["pr_auc_tp"] is None

    def test_output_is_plain_json(self) -> None:
        _, classes, probabilities = overconfident_case(200)

        text = json.dumps(classification_metrics(classes, probabilities), allow_nan=False)

        assert "calibration_curve_tp" in text


class TestCalibrationBins:
    def test_bins_have_similar_sizes_and_cover_every_sample(self) -> None:
        predicted = np.linspace(0.0, 1.0, 103)

        bins = calibration_bins(predicted > 0.5, predicted)

        assert len(bins) == 10
        assert sum(item["count"] for item in bins) == 103
        assert {item["count"] for item in bins} == {10, 11}
        assert [item["mean_predicted"] for item in bins] == sorted(
            item["mean_predicted"] for item in bins
        )

    def test_few_samples_use_fewer_bins(self) -> None:
        predicted = np.linspace(0.1, 0.9, 12)

        assert len(calibration_bins(predicted > 0.5, predicted)) == 2

    def test_ece_is_the_weighted_gap_between_predicted_and_observed(self) -> None:
        bins = [
            {"count": 30, "mean_predicted": 0.2, "observed_rate": 0.3},
            {"count": 10, "mean_predicted": 0.8, "observed_rate": 0.6},
        ]

        assert expected_calibration_error(bins) == pytest.approx(0.75 * 0.1 + 0.25 * 0.2)

    def test_well_calibrated_probabilities_have_a_small_error(self) -> None:
        truth, classes, _ = overconfident_case()

        bins = calibration_bins(classes == TP, truth)

        assert expected_calibration_error(bins) < 0.03


class TestTiedPredictions:
    """相同的預測值一定在同一組：分組不可以依樣本的順序把它們切開。"""

    def test_a_constant_prediction_that_matches_the_observed_rate_has_no_error(self) -> None:
        positives = np.arange(200) % 10 < 3  # 30% 發生，依時間規律排列
        predicted = np.full(200, 0.3)

        bins = calibration_bins(positives, predicted)

        assert len(bins) == 1
        assert expected_calibration_error(bins) == pytest.approx(0.0)

    def test_a_few_distinct_values_get_one_bin_each(self) -> None:
        predicted = np.repeat([0.2, 0.5, 0.8], 100)
        positives = np.concatenate([np.arange(100) < 20, np.arange(100) < 50, np.arange(100) < 80])

        bins = calibration_bins(positives, predicted)

        assert [item["mean_predicted"] for item in bins] == pytest.approx([0.2, 0.5, 0.8])
        assert expected_calibration_error(bins) == pytest.approx(0.0)

    def test_a_large_tied_group_is_kept_whole_next_to_distinct_values(self) -> None:
        predicted = np.concatenate([np.linspace(0.01, 0.2, 40), np.full(120, 0.5)])
        positives = np.concatenate([np.zeros(40, dtype=bool), np.arange(120) % 2 == 0])

        bins = calibration_bins(positives, predicted)

        assert bins[-1] == {"count": 120, "mean_predicted": 0.5, "observed_rate": 0.5}
        assert sum(item["count"] for item in bins) == 160


class TestCalibrationNoise:
    """機率完全準確時，ECE 也不會是 0：樣本越少，光是抽樣的誤差就越大。"""

    def test_it_matches_what_perfectly_calibrated_probabilities_produce(self) -> None:
        rng = np.random.default_rng(3)
        predicted = rng.uniform(0.1, 0.6, size=200)
        simulated = [
            expected_calibration_error(calibration_bins(rng.random(200) < predicted, predicted))
            for _ in range(2000)
        ]

        assert calibration_noise(predicted) == pytest.approx(np.mean(simulated), rel=0.1)

    def test_more_samples_mean_less_noise(self) -> None:
        rng = np.random.default_rng(4)

        small = calibration_noise(rng.uniform(0.1, 0.6, size=200))
        large = calibration_noise(rng.uniform(0.1, 0.6, size=5000))

        assert large < small / 3

    def test_it_is_reported_next_to_the_error(self) -> None:
        truth, classes, _ = overconfident_case(count=300)

        report = classification_metrics(classes, three_class(truth))

        assert report["calibration_noise_tp"] == pytest.approx(calibration_noise(truth))


class TestBaseline:
    def test_prior_is_the_share_of_each_class(self) -> None:
        assert class_prior(np.array([TP, SL, SL, SL])).tolist() == [0.25, 0.75, 0.0]

    def test_model_that_knows_the_truth_beats_the_prior(self) -> None:
        truth, classes, _ = overconfident_case()

        comparison = classification_comparison(classes, three_class(truth), class_prior(classes))

        assert comparison["log_loss_skill"] > 0.05
        assert comparison["log_loss_improvement"]["is_better"] is True
        assert comparison["brier_improvement"]["is_better"] is True

    def test_prior_against_itself_is_not_better(self) -> None:
        _, classes, _ = overconfident_case()
        prior = class_prior(classes)

        comparison = classification_comparison(classes, np.tile(prior, (len(classes), 1)), prior)

        assert comparison["log_loss_skill"] == pytest.approx(0.0)
        assert comparison["log_loss_improvement"]["mean"] == pytest.approx(0.0)
        assert comparison["log_loss_improvement"]["is_better"] is False

    def test_random_scores_are_not_better_than_the_prior(self) -> None:
        rng = np.random.default_rng(3)
        classes = np.where(rng.random(400) < 0.3, TP, SL)
        guesses = three_class(rng.uniform(0.05, 0.95, size=400))

        comparison = classification_comparison(classes, guesses, class_prior(classes))

        assert comparison["log_loss_skill"] < 0
        assert comparison["log_loss_improvement"]["is_better"] is False


class TestBootstrap:
    def test_block_length_is_the_cube_root_rounded_up(self) -> None:
        assert [block_length(n) for n in (1, 8, 9, 1000, 1001)] == [1, 2, 3, 10, 11]

    def test_interval_contains_the_mean_and_is_reproducible(self) -> None:
        values = np.random.default_rng(0).normal(0.2, 1.0, size=500)

        first = bootstrap_mean(values)

        assert first["low"] < first["mean"] < first["high"]
        assert first["mean"] == pytest.approx(values.mean())
        assert first == bootstrap_mean(values)

    def test_the_interval_cannot_be_redrawn_with_another_seed(self) -> None:
        assert "seed" not in inspect.signature(bootstrap_mean).parameters
        assert "seed" not in inspect.signature(improvement).parameters

    def test_batching_the_rounds_does_not_change_the_interval(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        values = np.random.default_rng(2).normal(0.1, 1.0, size=700)
        in_one_go = bootstrap_mean(values)

        monkeypatch.setattr(bootstrap, "MAX_BOOTSTRAP_CELLS", 5_000)

        assert bootstrap_mean(values) == in_one_go

    def test_memory_does_not_grow_with_rounds_times_samples(self) -> None:
        values = np.random.default_rng(5).normal(size=30_000)
        tracemalloc.start()
        try:
            bootstrap_mean(values)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        assert peak < 300 * 1024 * 1024  # 一次配置「輪數 × 樣本數」時約 1 GB

    def test_more_samples_give_a_narrower_interval(self) -> None:
        rng = np.random.default_rng(0)
        small = bootstrap_mean(rng.normal(size=100))
        large = bootstrap_mean(rng.normal(size=5000))

        assert large["high"] - large["low"] < (small["high"] - small["low"]) / 3

    def test_interval_is_wider_when_neighbouring_samples_move_together(self) -> None:
        rng = np.random.default_rng(0)
        independent = rng.normal(size=900)
        clustered = np.repeat(rng.normal(size=90), 10)

        loose = bootstrap_mean(clustered)
        tight = bootstrap_mean(independent)

        assert loose["high"] - loose["low"] > 2 * (tight["high"] - tight["low"])

    def test_single_value(self) -> None:
        assert bootstrap_mean(np.array([0.5]))["low"] == 0.5

    def test_better_only_when_the_whole_interval_is_above_zero(self) -> None:
        rng = np.random.default_rng(0)
        baseline = rng.normal(1.0, 0.1, size=300)

        assert improvement(baseline, baseline - 0.5)["is_better"] is True
        assert improvement(baseline, baseline + 0.5)["is_better"] is False
        noisy = baseline + rng.normal(0, 1, size=300)
        assert improvement(baseline, noisy)["is_better"] is False


class TestCalibration:
    @pytest.mark.parametrize("method", [CalibrationMethod.SIGMOID, CalibrationMethod.ISOTONIC])
    def test_calibration_repairs_an_overconfident_model(self, method: CalibrationMethod) -> None:
        _, fit_classes, fit_raw = overconfident_case(seed=0)
        _, classes, raw = overconfident_case(seed=1)

        calibrated = fit_calibrator(method, fit_raw, fit_classes).apply(raw)

        before = classification_metrics(classes, raw)
        after = classification_metrics(classes, calibrated)
        assert after["log_loss"] < before["log_loss"]
        assert after["expected_calibration_error_tp"] < before["expected_calibration_error_tp"] / 2
        assert after["expected_calibration_error_tp"] < 0.04

    def test_sigmoid_recovers_the_distortion(self) -> None:
        _, classes, raw = overconfident_case(count=20000)

        calibrator = fit_calibrator(CalibrationMethod.SIGMOID, raw, classes)

        # 模型把 log-odds 放大了三倍，校準應該把它縮回約三分之一
        assert calibrator.per_class[TP].slope == pytest.approx(1 / 3, abs=0.03)
        assert calibrator.per_class[TP].intercept == pytest.approx(0.0, abs=0.05)

    @pytest.mark.parametrize("method", [CalibrationMethod.SIGMOID, CalibrationMethod.ISOTONIC])
    def test_rows_stay_valid_probabilities(self, method: CalibrationMethod) -> None:
        rng = np.random.default_rng(0)
        raw = rng.dirichlet([2.0, 4.0, 0.5], size=600)
        classes = np.array([rng.choice(3, p=row) for row in raw])

        calibrated = fit_calibrator(method, raw, classes).apply(raw)

        assert calibrated.sum(axis=1) == pytest.approx(1.0)
        assert ((calibrated >= 0) & (calibrated <= 1)).all()

    def test_isotonic_keeps_the_order_of_the_scores(self) -> None:
        _, classes, raw = overconfident_case()
        rule = fit_calibrator(CalibrationMethod.ISOTONIC, raw, classes).per_class[TP]

        grid = np.linspace(0.0, 1.0, 101)

        assert (np.diff(rule.apply(grid)) >= 0).all()

    def test_class_missing_from_the_calibration_data_is_left_alone(self) -> None:
        _, classes, raw = overconfident_case(count=500)

        calibrator = fit_calibrator(CalibrationMethod.SIGMOID, raw, classes)

        assert calibrator.per_class[TIMEOUT].kind == IDENTITY
        assert calibrator.notes == ("校準資料裡 timeout 只有單一結果，這個類別沒有校準",)

    def test_perfectly_separable_data_does_not_blow_up(self) -> None:
        raw = three_class(np.array([0.1] * 50 + [0.9] * 50))
        classes = np.array([SL] * 50 + [TP] * 50)

        calibrated = fit_calibrator(CalibrationMethod.SIGMOID, raw, classes).apply(raw)

        assert np.isfinite(calibrated).all()
        assert 0.0 < calibrated[0, TP] < 0.1 < 0.9 < calibrated[-1, TP] < 1.0

    def test_none_leaves_the_output_untouched(self) -> None:
        _, classes, raw = overconfident_case(count=300)

        calibrator = fit_calibrator(CalibrationMethod.NONE, raw, classes)

        assert calibrator.apply(raw) is raw
        assert {rule.kind for rule in calibrator.per_class} == {IDENTITY}

    def test_fitting_is_deterministic_and_serialisable(self) -> None:
        _, classes, raw = overconfident_case(count=800)

        first = fit_calibrator(CalibrationMethod.SIGMOID, raw, classes)

        assert first == fit_calibrator(CalibrationMethod.SIGMOID, raw, classes)
        assert json.loads(json.dumps(first.to_dict(), allow_nan=False))["method"] == "sigmoid"


class TestRegression:
    def test_hand_computed_example(self) -> None:
        actual = np.array([1.0, -1.0, 2.0, 0.0])
        predicted = np.array([0.5, -0.5, 1.0, 1.0])

        metrics = regression_metrics(actual, predicted)

        assert metrics["mae"] == pytest.approx(0.75)
        assert metrics["rmse"] == pytest.approx(math.sqrt((0.25 + 0.25 + 1.0 + 1.0) / 4))
        assert metrics["r2"] == pytest.approx(1 - 2.5 / 5.0)
        # 名次：實際 [3, 1, 4, 2]，預測 [2, 1, 3.5, 3.5]（兩個 1.0 並列）→ 3 / sqrt(5 × 4.5)
        assert metrics["spearman"] == pytest.approx(3 / math.sqrt(22.5))

    def test_constant_prediction_has_no_rank_correlation(self) -> None:
        metrics = regression_metrics(np.array([1.0, 2.0, 3.0]), np.array([2.0, 2.0, 2.0]))

        assert metrics["spearman"] is None
        assert metrics["r2"] == 0.0

    def test_constant_actual_values_have_no_r2(self) -> None:
        assert regression_metrics(np.array([1.0, 1.0]), np.array([1.0, 2.0]))["r2"] is None

    def test_comparison_with_the_training_mean(self) -> None:
        rng = np.random.default_rng(0)
        signal = rng.normal(size=600)
        actual = signal + rng.normal(0, 0.5, size=600)

        informed = regression_comparison(actual, signal, constant=0.0)
        uninformed = regression_comparison(actual, rng.normal(size=600), constant=0.0)

        assert informed["mae_improvement"]["is_better"] is True
        assert informed["mae_skill"] > 0.3
        assert uninformed["mae_improvement"]["is_better"] is False
        assert uninformed["mae_skill"] < 0
        assert json.dumps(informed, allow_nan=False)
