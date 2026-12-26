"""啟用門檻：只有測試過、比基準好、機率經過校準的模型才可以啟用。"""

import copy
from typing import Any

import pytest

from app.modules.training.classifier import train_classifier
from app.modules.training.gates import (
    GATE_BEATS_BASELINE,
    GATE_CALIBRATED,
    GATE_CALIBRATION_ERROR,
    GATE_SCORE_DIRECTION,
    GATE_TEST_SAMPLES,
    MAX_CALIBRATION_ERROR,
    MIN_TEST_SAMPLES,
    evaluate_gates,
)
from app.modules.training.regressor import train_regressor
from app.modules.training.samples import prepare
from app.modules.training.spec import (
    Algorithm,
    CalibrationMethod,
    ClassWeight,
    TrainingSpec,
    TrainingTask,
)
from tests.fixtures.training import FEATURE_NAMES, make_samples

pytestmark = pytest.mark.unit

ECE = "expected_calibration_error_tp"


def classification_report(**changes: Any) -> dict[str, Any]:
    """一份通過所有門檻的分類報告，再套用 `changes`（以「路徑.到.欄位」指定）。"""
    report: dict[str, Any] = {
        "task": "classification",
        "sample_counts": {"train": 1000, "validation": 250, "test": MIN_TEST_SAMPLES},
        "calibration": {
            "method": "sigmoid",
            "parameters": {"tp": {"kind": "sigmoid", "slope": 1.2, "intercept": -0.1}},
        },
        "splits": {
            "test": {
                "calibrated": {"expected_calibration_error_tp": 0.03, "calibration_noise_tp": 0.02}
            }
        },
        "verdict": {"beats_baseline": True, "summary": "測試集的 Log Loss 比基準低"},
    }
    return changed(report, changes)


def regression_report(**changes: Any) -> dict[str, Any]:
    report: dict[str, Any] = {
        "task": "regression",
        "sample_counts": {"train": 1000, "validation": 250, "test": 400},
        "verdict": {"beats_baseline": True, "summary": "平方誤差比基準小"},
    }
    return changed(report, changes)


def changed(report: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(report)
    for path, value in changes.items():
        *parents, last = path.split("__")
        target = result
        for key in parents:
            target = target[key]
        if value is ...:
            del target[last]
        else:
            target[last] = value
    return result


def failed(report: dict[str, Any]) -> list[str]:
    return [check.name for check in evaluate_gates(report).failures]


class TestClassification:
    def test_a_tested_calibrated_model_that_beats_the_baseline_passes(self) -> None:
        result = evaluate_gates(classification_report())

        assert result.passed is True
        assert [check.name for check in result.checks] == [
            GATE_TEST_SAMPLES,
            GATE_BEATS_BASELINE,
            GATE_CALIBRATED,
            GATE_SCORE_DIRECTION,
            GATE_CALIBRATION_ERROR,
        ]
        assert result.failures == ()

    def test_a_small_test_split_is_refused(self) -> None:
        report = classification_report(sample_counts__test=MIN_TEST_SAMPLES - 1)

        result = evaluate_gates(report)

        assert failed(report) == [GATE_TEST_SAMPLES]
        assert f"{MIN_TEST_SAMPLES - 1} 筆" in result.failures[0].detail

    def test_a_model_that_does_not_beat_the_baseline_is_refused(self) -> None:
        report = classification_report(
            verdict={"beats_baseline": False, "summary": "沒有證據顯示模型比基準好"}
        )

        result = evaluate_gates(report)

        assert failed(report) == [GATE_BEATS_BASELINE]
        assert result.failures[0].detail == "沒有證據顯示模型比基準好"

    def test_an_uncalibrated_model_is_refused(self) -> None:
        report = classification_report(
            calibration__method="none",
            calibration__parameters__tp={"kind": "identity"},
            splits__test__calibrated=None,
        )

        result = evaluate_gates(report)

        assert failed(report) == [GATE_CALIBRATED, GATE_SCORE_DIRECTION, GATE_CALIBRATION_ERROR]
        assert "不能當成勝率使用" in result.failures[0].detail

    def test_a_take_profit_score_that_was_left_uncalibrated_is_refused(self) -> None:
        """驗證集沒有停利的樣本時，停利那一類沒有辦法校準：整體的校準方式寫著 sigmoid 也不算。"""
        report = classification_report(calibration__parameters__tp={"kind": "identity"})

        result = evaluate_gates(report)

        assert GATE_CALIBRATED in failed(report)
        assert "停利機率沒有經過校準" in result.failures[0].detail

    @pytest.mark.parametrize("slope", [-0.4, 0.0])
    def test_scores_that_run_against_the_outcome_are_refused(self, slope: float) -> None:
        report = classification_report(calibration__parameters__tp__slope=slope)

        result = evaluate_gates(report)

        assert failed(report) == [GATE_SCORE_DIRECTION]
        assert "必須大於 0" in result.failures[0].detail

    def test_isotonic_calibration_cannot_reverse_the_scores(self) -> None:
        report = classification_report(
            calibration__method="isotonic", calibration__parameters__tp={"kind": "isotonic"}
        )

        assert evaluate_gates(report).passed is True

    def test_the_calibration_error_is_shown_next_to_what_sampling_noise_alone_gives(self) -> None:
        check = evaluate_gates(classification_report()).checks[-1]

        assert check.name == GATE_CALIBRATION_ERROR
        assert "0.0300" in check.detail
        assert "機率完全準確時預期約 0.0200" in check.detail

    def test_poorly_calibrated_probabilities_are_refused(self) -> None:
        error = MAX_CALIBRATION_ERROR + 0.01
        report = classification_report(
            splits__test__calibrated__expected_calibration_error_tp=error
        )

        assert failed(report) == [GATE_CALIBRATION_ERROR]

    def test_the_limits_themselves_pass(self) -> None:
        report = classification_report(
            splits__test__calibrated__expected_calibration_error_tp=MAX_CALIBRATION_ERROR
        )

        assert evaluate_gates(report).passed is True

    def test_several_problems_are_all_listed(self) -> None:
        report = classification_report(
            sample_counts__test=10,
            verdict={"beats_baseline": False, "summary": "比基準差"},
            calibration__method="none",
        )

        assert failed(report)[:3] == [GATE_TEST_SAMPLES, GATE_BEATS_BASELINE, GATE_CALIBRATED]


class TestRegression:
    def test_a_tested_model_that_beats_the_mean_passes(self) -> None:
        result = evaluate_gates(regression_report())

        assert result.passed is True
        assert [check.name for check in result.checks] == [GATE_TEST_SAMPLES, GATE_BEATS_BASELINE]

    def test_a_model_that_does_not_beat_the_mean_is_refused(self) -> None:
        report = regression_report(verdict__beats_baseline=False)

        assert failed(report) == [GATE_BEATS_BASELINE]


class TestDamagedReports:
    """報告缺少內容時不能因此放行。"""

    @pytest.mark.parametrize(
        ("change", "gate"),
        [
            ({"sample_counts": ...}, GATE_TEST_SAMPLES),
            ({"sample_counts__test": "many"}, GATE_TEST_SAMPLES),
            ({"sample_counts__test": True}, GATE_TEST_SAMPLES),
            ({"verdict": ...}, GATE_BEATS_BASELINE),
            ({"verdict__beats_baseline": "yes"}, GATE_BEATS_BASELINE),
            ({"verdict__beats_baseline": 1}, GATE_BEATS_BASELINE),
            ({"calibration": ...}, GATE_CALIBRATED),
            ({"calibration__method": "magic"}, GATE_CALIBRATED),
            ({"calibration__parameters": ...}, GATE_CALIBRATED),
            ({"calibration__parameters": ...}, GATE_SCORE_DIRECTION),
            ({"calibration__parameters__tp__kind": "magic"}, GATE_SCORE_DIRECTION),
            ({"calibration__parameters__tp__slope": "steep"}, GATE_SCORE_DIRECTION),
            ({"calibration__parameters__tp__slope": True}, GATE_SCORE_DIRECTION),
            ({"splits": ...}, GATE_CALIBRATION_ERROR),
            ({f"splits__test__calibrated__{ECE}": None}, GATE_CALIBRATION_ERROR),
        ],
    )
    def test_a_missing_or_malformed_part_fails_its_gate(
        self, change: dict[str, Any], gate: str
    ) -> None:
        report = classification_report(**change)

        assert gate in failed(report)
        assert evaluate_gates(report).passed is False

    def test_an_empty_report_passes_nothing(self) -> None:
        result = evaluate_gates({})

        assert result.passed is False
        assert len(result.failures) == len(result.checks) == 2

    def test_a_missing_summary_still_gives_a_detail(self) -> None:
        report = classification_report(verdict={"beats_baseline": False})

        assert evaluate_gates(report).failures[0].detail == "沒有說明"

    def test_the_result_can_be_shown_to_the_caller(self) -> None:
        result = evaluate_gates(classification_report(sample_counts__test=5)).to_dict()

        assert result["passed"] is False
        assert result["checks"][0] == {
            "name": GATE_TEST_SAMPLES,
            "passed": False,
            "detail": f"測試集有 5 筆有成交的樣本（至少要 {MIN_TEST_SAMPLES} 筆）",
        }


class TestWithRealReports:
    """用真的訓練結果，確認門檻讀的是報告實際的欄位。"""

    def test_a_model_trained_on_a_real_signal_passes(self) -> None:
        data = prepare(make_samples(2000, seed=1, signal=1.5), FEATURE_NAMES)
        spec = TrainingSpec(TrainingTask.CLASSIFICATION, Algorithm.LOGISTIC_REGRESSION)

        result = evaluate_gates(train_classifier(spec, data).report)

        assert result.passed is True, [check.to_dict() for check in result.failures]

    def test_a_model_trained_on_noise_is_refused(self) -> None:
        data = prepare(make_samples(2000, seed=2, signal=0.0), FEATURE_NAMES)
        spec = TrainingSpec(TrainingTask.CLASSIFICATION, Algorithm.LOGISTIC_REGRESSION)

        result = evaluate_gates(train_classifier(spec, data).report)

        assert GATE_BEATS_BASELINE in [check.name for check in result.failures]

    def test_an_uncalibrated_model_is_refused_even_when_it_beats_the_baseline(self) -> None:
        data = prepare(make_samples(2000, seed=1, signal=1.5), FEATURE_NAMES)
        spec = TrainingSpec(
            TrainingTask.CLASSIFICATION,
            Algorithm.LOGISTIC_REGRESSION,
            calibration=CalibrationMethod.NONE,
        )

        result = evaluate_gates(train_classifier(spec, data).report)

        assert [check.name for check in result.failures] == [
            GATE_CALIBRATED,
            GATE_SCORE_DIRECTION,
            GATE_CALIBRATION_ERROR,
        ]

    def test_a_regression_report_is_read_correctly(self) -> None:
        data = prepare(make_samples(2000, seed=1, signal=1.5), FEATURE_NAMES)
        spec = TrainingSpec(
            TrainingTask.REGRESSION,
            Algorithm.RANDOM_FOREST,
            {"n_estimators": 60},
            calibration=CalibrationMethod.NONE,
            class_weight=ClassWeight.NONE,
        )

        result = evaluate_gates(train_regressor(spec, data).report)

        assert result.passed is True, [check.to_dict() for check in result.failures]
