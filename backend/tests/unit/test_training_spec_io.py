"""訓練設定的載入：嚴格檢查外部輸入，不默默忽略或轉換。"""

from typing import Any

import pytest

from app.modules.training.spec import (
    TRAINING_VERSION,
    Algorithm,
    CalibrationMethod,
    ClassWeight,
    TrainingSpec,
    TrainingTask,
)
from app.modules.training.spec_io import spec_from_dict

pytestmark = pytest.mark.unit

MINIMAL = {"task": "classification", "algorithm": "xgboost"}


class TestDefaults:
    def test_classification_defaults_to_sigmoid_calibration(self) -> None:
        spec = spec_from_dict(MINIMAL)

        assert spec == TrainingSpec(TrainingTask.CLASSIFICATION, Algorithm.XGBOOST)
        assert spec.calibration is CalibrationMethod.SIGMOID

    def test_regression_defaults_to_no_calibration(self) -> None:
        spec = spec_from_dict({"task": "regression", "algorithm": "lightgbm"})

        assert spec.calibration is CalibrationMethod.NONE
        assert spec.class_weight is ClassWeight.NONE

    def test_every_field_can_be_set(self) -> None:
        spec = spec_from_dict(
            {
                "task": "classification",
                "algorithm": "random_forest",
                "params": {"n_estimators": 50, "max_features": 0.3},
                "calibration": "isotonic",
                "class_weight": "balanced",
                "use_sample_weight": False,
                "seed": 7,
            }
        )

        assert spec.algorithm is Algorithm.RANDOM_FOREST
        assert spec.params["n_estimators"] == 50
        assert spec.params["max_features"] == 0.3
        assert spec.calibration is CalibrationMethod.ISOTONIC
        assert spec.class_weight is ClassWeight.BALANCED
        assert spec.use_sample_weight is False
        assert spec.seed == 7


class TestRoundTrip:
    @pytest.mark.parametrize(
        "spec",
        [
            TrainingSpec(TrainingTask.CLASSIFICATION, Algorithm.LOGISTIC_REGRESSION),
            TrainingSpec(TrainingTask.CLASSIFICATION, Algorithm.LIGHTGBM, {"num_leaves": 15}),
            TrainingSpec(
                TrainingTask.REGRESSION, Algorithm.XGBOOST, calibration=CalibrationMethod.NONE
            ),
        ],
    )
    def test_a_stored_spec_loads_back_to_the_same_spec(self, spec: TrainingSpec) -> None:
        loaded = spec_from_dict(spec.to_dict())

        assert loaded == spec
        assert loaded.fingerprint() == spec.fingerprint()

    def test_a_spec_from_another_training_version_is_refused(self) -> None:
        stored = {**MINIMAL, "training_version": "0.0.1"}

        with pytest.raises(ValueError, match=f"訓練版本不符.*0.0.1.*{TRAINING_VERSION}"):
            spec_from_dict(stored)


class TestRejections:
    @pytest.mark.parametrize("value", [None, [], "classification", 3])
    def test_the_spec_must_be_an_object(self, value: Any) -> None:
        with pytest.raises(ValueError, match="訓練設定必須是物件"):
            spec_from_dict(value)

    def test_unknown_fields_are_refused(self) -> None:
        with pytest.raises(ValueError, match="未知的欄位：shuffle"):
            spec_from_dict({**MINIMAL, "shuffle": True})

    @pytest.mark.parametrize("missing", ["task", "algorithm"])
    def test_required_fields_must_be_present(self, missing: str) -> None:
        data = {key: value for key, value in MINIMAL.items() if key != missing}

        with pytest.raises(ValueError, match=f"缺少必要的欄位：{missing}"):
            spec_from_dict(data)

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            ("task", "ranking"),
            ("task", 1),
            ("algorithm", "svm"),
            ("algorithm", None),
            ("calibration", "platt"),
            ("calibration", True),
            ("class_weight", "auto"),
        ],
    )
    def test_choices_outside_the_list_are_refused(self, key: str, value: Any) -> None:
        with pytest.raises(ValueError, match=f"{key} 必須是其中之一"):
            spec_from_dict({**MINIMAL, key: value})

    @pytest.mark.parametrize("value", [[], "x", 3, None])
    def test_params_must_be_an_object(self, value: Any) -> None:
        with pytest.raises(ValueError, match="params 必須是物件"):
            spec_from_dict({**MINIMAL, "params": value})

    @pytest.mark.parametrize("seed", ["42", 4.2, True, -1, 2**31])
    def test_seed_is_not_converted_from_other_types(self, seed: Any) -> None:
        with pytest.raises(ValueError, match="seed 必須是"):
            spec_from_dict({**MINIMAL, "seed": seed})

    @pytest.mark.parametrize("value", ["true", 1, None])
    def test_use_sample_weight_must_be_a_boolean(self, value: Any) -> None:
        with pytest.raises(ValueError, match="use_sample_weight 必須是布林值"):
            spec_from_dict({**MINIMAL, "use_sample_weight": value})

    def test_unknown_hyperparameters_are_refused(self) -> None:
        with pytest.raises(ValueError, match="xgboost 沒有這些超參數：gamma"):
            spec_from_dict({**MINIMAL, "params": {"gamma": 1}})

    def test_hyperparameters_are_not_converted_from_strings(self) -> None:
        with pytest.raises(ValueError, match="max_depth"):
            spec_from_dict({**MINIMAL, "params": {"max_depth": "3"}})

    def test_logistic_regression_cannot_be_used_for_regression(self) -> None:
        with pytest.raises(ValueError, match="regression 不支援 logistic_regression"):
            spec_from_dict({"task": "regression", "algorithm": "logistic_regression"})

    def test_regression_cannot_ask_for_calibration(self) -> None:
        data = {"task": "regression", "algorithm": "xgboost", "calibration": "sigmoid"}

        with pytest.raises(ValueError, match="regression 沒有機率校準"):
            spec_from_dict(data)

    def test_text_that_cannot_be_stored_is_refused(self) -> None:
        with pytest.raises(ValueError, match="NUL"):
            spec_from_dict({**MINIMAL, "params": {"max\x00depth": 3}})

    def test_deeply_nested_input_is_refused_before_validation(self) -> None:
        nested: Any = 1
        for _ in range(40):
            nested = {"a": nested}

        with pytest.raises(ValueError, match="巢狀層數過多"):
            spec_from_dict({**MINIMAL, "params": nested})

    def test_a_long_list_of_unknown_fields_is_cut_short(self) -> None:
        data = {**MINIMAL, **{f"field_{index:03d}": 1 for index in range(60)}}

        with pytest.raises(ValueError) as caught:
            spec_from_dict(data)

        assert len(str(caught.value)) < 250
