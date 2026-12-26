"""訓練設定：超參數的檢查、預設值與識別碼。"""

import math
from typing import Any

import pytest

from app.modules.training.spec import (
    ALGORITHMS_BY_TASK,
    PARAM_SPECS,
    TRAINING_VERSION,
    Algorithm,
    CalibrationMethod,
    ClassWeight,
    TrainingSpec,
    TrainingTask,
    resolve_params,
)

pytestmark = pytest.mark.unit

CLASSIFICATION = TrainingTask.CLASSIFICATION
REGRESSION = TrainingTask.REGRESSION


class TestResolveParams:
    @pytest.mark.parametrize("algorithm", list(Algorithm))
    def test_missing_params_use_the_defaults(self, algorithm: Algorithm) -> None:
        resolved = resolve_params(algorithm, {})

        assert resolved == {
            name: spec.normalise(spec.default) for name, spec in PARAM_SPECS[algorithm].items()
        }

    def test_given_values_replace_the_defaults(self) -> None:
        resolved = resolve_params(Algorithm.LIGHTGBM, {"n_estimators": 50, "learning_rate": 0.1})

        assert (resolved["n_estimators"], resolved["learning_rate"]) == (50, 0.1)
        assert resolved["num_leaves"] == PARAM_SPECS[Algorithm.LIGHTGBM]["num_leaves"].default

    def test_integer_given_for_a_number_becomes_a_float(self) -> None:
        resolved = resolve_params(Algorithm.LOGISTIC_REGRESSION, {"alpha": 2})

        assert resolved["alpha"] == 2.0
        assert isinstance(resolved["alpha"], float)

    def test_unknown_param_is_rejected_and_the_known_ones_are_listed(self) -> None:
        with pytest.raises(ValueError, match="沒有這些超參數：gamma") as caught:
            resolve_params(Algorithm.XGBOOST, {"gamma": 1.0})

        assert "n_estimators" in str(caught.value)

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("n_estimators", "300"),
            ("n_estimators", True),
            ("n_estimators", 300.0),
            ("n_estimators", 9),
            ("n_estimators", 5001),
            ("n_estimators", None),
            ("learning_rate", 0.0),
            ("learning_rate", 1.5),
            ("learning_rate", math.nan),
            ("learning_rate", math.inf),
            ("learning_rate", "0.1"),
            ("learning_rate", [0.1]),
        ],
    )
    def test_wrong_type_or_out_of_range_value_is_rejected(self, name: str, value: Any) -> None:
        with pytest.raises(ValueError, match=name):
            resolve_params(Algorithm.XGBOOST, {name: value})

    @pytest.mark.parametrize("name", ["learning_rate", "n_estimators"])
    def test_an_integer_too_large_to_be_a_float_is_rejected_like_any_other(self, name: str) -> None:
        with pytest.raises(ValueError, match=name):
            resolve_params(Algorithm.XGBOOST, {name: 10**400})

    def test_long_unknown_names_are_not_echoed_in_full(self) -> None:
        with pytest.raises(ValueError) as caught:
            resolve_params(Algorithm.XGBOOST, {"x" * 5000: 1})

        assert len(str(caught.value)) < 600


class TestTrainingSpec:
    def test_params_are_completed_with_defaults(self) -> None:
        spec = TrainingSpec(CLASSIFICATION, Algorithm.RANDOM_FOREST, {"max_depth": 4})

        assert spec.params["max_depth"] == 4
        assert set(spec.params) == set(PARAM_SPECS[Algorithm.RANDOM_FOREST])

    def test_defaults(self) -> None:
        spec = TrainingSpec(CLASSIFICATION, Algorithm.LOGISTIC_REGRESSION)

        assert spec.calibration is CalibrationMethod.SIGMOID
        assert spec.class_weight is ClassWeight.NONE
        assert spec.use_sample_weight is True
        assert spec.seed == 42

    def test_logistic_regression_is_not_a_regression_algorithm(self) -> None:
        with pytest.raises(ValueError, match="regression 不支援 logistic_regression"):
            TrainingSpec(
                REGRESSION, Algorithm.LOGISTIC_REGRESSION, calibration=CalibrationMethod.NONE
            )

    @pytest.mark.parametrize("task", list(TrainingTask))
    def test_every_listed_algorithm_is_accepted(self, task: TrainingTask) -> None:
        for algorithm in ALGORITHMS_BY_TASK[task]:
            spec = TrainingSpec(task, algorithm, calibration=CalibrationMethod.NONE)

            assert spec.algorithm is algorithm

    @pytest.mark.parametrize(
        "overrides",
        [
            {"calibration": CalibrationMethod.SIGMOID},
            {"calibration": CalibrationMethod.NONE, "class_weight": ClassWeight.BALANCED},
        ],
    )
    def test_regression_has_no_calibration_or_class_weight(self, overrides: dict[str, Any]) -> None:
        with pytest.raises(ValueError, match="regression 沒有機率校準與類別權重"):
            TrainingSpec(REGRESSION, Algorithm.XGBOOST, **overrides)

    @pytest.mark.parametrize("seed", [-1, 2**31, 1.0, True, "42", None])
    def test_invalid_seed_is_rejected(self, seed: Any) -> None:
        with pytest.raises(ValueError, match="seed"):
            TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST, seed=seed)

    def test_use_sample_weight_must_be_a_boolean(self) -> None:
        with pytest.raises(ValueError, match="use_sample_weight"):
            TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST, use_sample_weight=1)  # type: ignore[arg-type]

    def test_to_dict_records_the_complete_settings_and_the_training_version(self) -> None:
        spec = TrainingSpec(CLASSIFICATION, Algorithm.LOGISTIC_REGRESSION, {"alpha": 0.5}, seed=7)

        assert spec.to_dict() == {
            "task": "classification",
            "algorithm": "logistic_regression",
            "params": {"alpha": 0.5, "max_iter": 1000},
            "calibration": "sigmoid",
            "class_weight": "none",
            "use_sample_weight": True,
            "seed": 7,
            "training_version": TRAINING_VERSION,
        }


class TestFingerprint:
    def test_same_settings_have_the_same_fingerprint(self) -> None:
        first = TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST, {"max_depth": 4, "subsample": 1})
        second = TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST, {"subsample": 1.0, "max_depth": 4})

        assert first.fingerprint() == second.fingerprint()
        assert len(first.fingerprint()) == 16

    def test_explicit_default_is_the_same_as_leaving_it_out(self) -> None:
        default = PARAM_SPECS[Algorithm.XGBOOST]["max_depth"].default

        explicit = TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST, {"max_depth": int(default)})

        assert (
            explicit.fingerprint() == TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST).fingerprint()
        )

    @pytest.mark.parametrize(
        "changed",
        [
            TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST, {"max_depth": 5}),
            TrainingSpec(CLASSIFICATION, Algorithm.LIGHTGBM),
            TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST, seed=1),
            TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST, calibration=CalibrationMethod.ISOTONIC),
            TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST, class_weight=ClassWeight.BALANCED),
            TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST, use_sample_weight=False),
            TrainingSpec(REGRESSION, Algorithm.XGBOOST, calibration=CalibrationMethod.NONE),
        ],
    )
    def test_any_change_gives_a_different_fingerprint(self, changed: TrainingSpec) -> None:
        original = TrainingSpec(CLASSIFICATION, Algorithm.XGBOOST)

        assert changed.fingerprint() != original.fingerprint()
