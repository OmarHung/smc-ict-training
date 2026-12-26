"""模型解釋：找得出已知有用的特徵、貢獻的加總等於模型輸出，以及失敗時不讓訓練作廢。"""

import json
import logging
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from app.modules.training import explain
from app.modules.training.classifier import ClassifierResult, train_classifier
from app.modules.training.explain import (
    METHOD_LINEAR,
    METHOD_TREE,
    NON_CAUSAL_NOTE,
    REVERSED_NOTE,
    ROW_CONTRIBUTIONS,
    TOP_FEATURES,
    UNIT_PROBABILITY,
    UNIT_RAW_SCORE,
    UNIT_TARGET,
    Explanation,
    contributions,
    explain_classifier,
    explain_regressor,
)
from app.modules.training.regressor import PRIMARY_TARGET, train_regressor
from app.modules.training.samples import (
    CLASSES,
    OutcomeClass,
    TrainingData,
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

CLASSIFIERS = list(Algorithm)
REGRESSORS = [Algorithm.RANDOM_FOREST, Algorithm.XGBOOST, Algorithm.LIGHTGBM]
FAST_PARAMS: dict[Algorithm, dict[str, Any]] = {
    Algorithm.LOGISTIC_REGRESSION: {},
    Algorithm.RANDOM_FOREST: {"n_estimators": 60},
    Algorithm.XGBOOST: {"n_estimators": 60},
    Algorithm.LIGHTGBM: {"n_estimators": 60},
}
SIGNALS = {"signal_0", "signal_1"}
TP = CLASSES.index(OutcomeClass.TP)


def classifier(algorithm: Algorithm, data: TrainingData) -> ClassifierResult:
    require_algorithm(algorithm)
    spec = TrainingSpec(TrainingTask.CLASSIFICATION, algorithm, FAST_PARAMS[algorithm])
    return train_classifier(spec, data)


def regressor(algorithm: Algorithm, data: TrainingData) -> Any:
    require_algorithm(algorithm)
    spec = TrainingSpec(
        TrainingTask.REGRESSION,
        algorithm,
        FAST_PARAMS[algorithm],
        calibration=CalibrationMethod.NONE,
        class_weight=ClassWeight.NONE,
    )
    return train_regressor(spec, data)


def by_name(explanation: Explanation) -> dict[str, dict[str, Any]]:
    return {row["feature"]: row for row in explanation.summary["features"]}


@pytest.fixture(scope="module")
def data() -> TrainingData:
    return prepare(make_samples(1500, seed=1, signal=1.5), FEATURE_NAMES)


@pytest.fixture(scope="module")
def two_class_data() -> TrainingData:
    """沒有持有到期的樣本：模型只有兩個類別。"""
    return prepare(make_samples(1500, seed=8, signal=1.5, timeout_share=0.0), FEATURE_NAMES)


@pytest.fixture(scope="module")
def forest(data: TrainingData) -> ClassifierResult:
    return classifier(Algorithm.RANDOM_FOREST, data)


@pytest.fixture(scope="module")
def forest_explanation(forest: ClassifierResult, data: TrainingData) -> Explanation:
    return explain_classifier(forest.model, data.test)


class TestClassifierImportance:
    @pytest.mark.parametrize("algorithm", CLASSIFIERS)
    def test_the_features_that_drive_the_outcome_rank_first(
        self, algorithm: Algorithm, data: TrainingData
    ) -> None:
        explanation = explain_classifier(classifier(algorithm, data).model, data.test)

        ranked = [row["feature"] for row in explanation.summary["features"]]
        assert explanation.summary["available"] is True
        assert set(ranked[:2]) == SIGNALS
        assert len(ranked) == len(FEATURE_NAMES)

    @pytest.mark.parametrize("algorithm", CLASSIFIERS)
    def test_direction_says_which_way_a_feature_moves_the_take_profit_score(
        self, algorithm: Algorithm, data: TrainingData
    ) -> None:
        explanation = explain_classifier(classifier(algorithm, data).model, data.test)

        rows = by_name(explanation)
        # 合成資料：signal_0 越大越容易停利、signal_1 越大越容易停損
        assert rows["signal_0"]["direction"] > 0.8
        assert rows["signal_1"]["direction"] < -0.8

    @pytest.mark.parametrize("algorithm", CLASSIFIERS)
    def test_a_model_with_only_two_classes_is_explained_with_the_right_sign(
        self, algorithm: Algorithm, two_class_data: TrainingData
    ) -> None:
        model = classifier(algorithm, two_class_data).model

        explanation = explain_classifier(model, two_class_data.test)

        rows = by_name(explanation)
        assert len(model.present) == 2
        assert rows["signal_0"]["direction"] > 0.8
        assert rows["signal_1"]["direction"] < -0.8

    def test_unrelated_features_get_a_small_share(self, forest_explanation: Explanation) -> None:
        rows = by_name(forest_explanation)

        assert rows["noise_0"]["share"] < 0.1
        assert rows["noise_1"]["share"] < 0.1
        assert sum(row["share"] for row in rows.values()) == pytest.approx(1.0)

    def test_features_are_listed_from_most_to_least_important(
        self, forest_explanation: Explanation
    ) -> None:
        magnitudes = [row["mean_abs"] for row in forest_explanation.summary["features"]]

        assert magnitudes == sorted(magnitudes, reverse=True)

    def test_the_share_of_missing_values_is_reported(
        self, forest_explanation: Explanation, data: TrainingData
    ) -> None:
        rows = by_name(forest_explanation)
        column = FEATURE_NAMES.index("cond_a_only")

        assert rows["signal_0"]["missing_share"] == 0.0
        assert rows["cond_a_only"]["missing_share"] == pytest.approx(
            float(np.isnan(data.test.features[:, column]).mean())
        )

    @pytest.mark.parametrize(
        ("algorithm", "method", "unit"),
        [
            (Algorithm.LOGISTIC_REGRESSION, METHOD_LINEAR, UNIT_RAW_SCORE),
            (Algorithm.RANDOM_FOREST, METHOD_TREE, UNIT_PROBABILITY),
            (Algorithm.XGBOOST, METHOD_TREE, UNIT_RAW_SCORE),
            (Algorithm.LIGHTGBM, METHOD_TREE, UNIT_RAW_SCORE),
        ],
    )
    def test_the_method_and_unit_are_stated(
        self, algorithm: Algorithm, method: str, unit: str, data: TrainingData
    ) -> None:
        summary = explain_classifier(classifier(algorithm, data).model, data.test).summary

        assert summary["method"] == method
        assert summary["unit"] == unit
        assert summary["explained_output"] == "tp"


class TestContributionsAddUp:
    """各特徵的貢獻加總，要等於模型輸出（差一個對所有樣本都相同的基準值）。"""

    def test_random_forest_contributions_sum_to_the_probability(
        self, forest: ClassifierResult, data: TrainingData
    ) -> None:
        features = data.test.features
        estimator = forest.model.estimator

        values, _ = contributions(estimator, features)

        total = values.sum(axis=1)
        output = estimator.predict_proba(features)
        assert np.allclose(total - total[0], output - output[0], atol=1e-9)

    def test_logistic_regression_contributions_sum_to_the_score_even_with_missing_values(
        self, data: TrainingData
    ) -> None:
        estimator = classifier(Algorithm.LOGISTIC_REGRESSION, data).model.estimator
        features = data.test.features
        assert np.isnan(features).any()

        values, _ = contributions(estimator, features)

        total = values.sum(axis=1)
        output = estimator.decision_function(features)
        assert values.shape == (len(features), len(FEATURE_NAMES), 3)
        assert np.allclose(total - total[0], output - output[0], atol=1e-9)

    def test_two_class_logistic_regression_gets_one_column_per_class(
        self, two_class_data: TrainingData
    ) -> None:
        estimator = classifier(Algorithm.LOGISTIC_REGRESSION, two_class_data).model.estimator
        features = two_class_data.test.features

        values, _ = contributions(estimator, features)

        total = values.sum(axis=1)
        output = estimator.decision_function(features)
        assert values.shape[2] == 2
        assert np.allclose(total[:, 1] - total[0, 1], output - output[0], atol=1e-9)
        assert np.allclose(values[:, :, 0], -values[:, :, 1])

    @pytest.mark.parametrize("algorithm", [Algorithm.XGBOOST, Algorithm.LIGHTGBM])
    def test_boosted_trees_contributions_sum_to_the_raw_score(
        self, algorithm: Algorithm, data: TrainingData
    ) -> None:
        estimator = classifier(algorithm, data).model.estimator
        features = data.test.features

        values, _ = contributions(estimator, features)

        total = values.sum(axis=1)
        if algorithm is Algorithm.XGBOOST:
            output = estimator.predict(features, output_margin=True)
        else:
            output = estimator.predict(features, raw_score=True)
        assert np.allclose(total - total[0], output - output[0], atol=1e-4)


class TestBreakdowns:
    def test_each_definition_gets_its_own_ranking(
        self, forest_explanation: Explanation, data: TrainingData
    ) -> None:
        groups = forest_explanation.summary["by_definition"]

        assert set(groups) == {"alpha", "beta"}
        assert sum(group["row_count"] for group in groups.values()) == len(data.test)
        for group in groups.values():
            magnitudes = [row["mean_abs"] for row in group["features"]]
            assert len(magnitudes) <= TOP_FEATURES
            assert magnitudes == sorted(magnitudes, reverse=True)

    def test_loss_section_lists_what_pushed_actual_stop_outs_towards_stop_loss(
        self, forest_explanation: Explanation, data: TrainingData
    ) -> None:
        loss = forest_explanation.summary["loss"]
        stopped = sum(sample.outcome == "sl_first" for sample in data.test.samples)

        assert loss["class"] == "sl"
        assert loss["row_count"] == stopped
        assert {row["feature"] for row in loss["features"][:2]} == SIGNALS
        assert all(row["mean"] > 0 for row in loss["features"])

    def test_every_explained_sample_lists_its_largest_contributions(
        self, forest_explanation: Explanation, data: TrainingData
    ) -> None:
        rows = forest_explanation.rows

        assert set(rows) == {sample.setup_id for sample in data.test.samples}
        for details in rows.values():
            sizes = [abs(item["contribution"]) for item in details]
            assert len(details) == ROW_CONTRIBUTIONS
            assert sizes == sorted(sizes, reverse=True)
            assert {item["feature"] for item in details} <= set(FEATURE_NAMES)

    def test_a_missing_feature_value_is_shown_as_empty(
        self, forest: ClassifierResult, data: TrainingData
    ) -> None:
        column = FEATURE_NAMES.index("signal_0")
        blanked = data.test.features.copy()
        blanked[0, column] = np.nan
        split = replace(data.test, features=blanked)

        rows = explain_classifier(forest.model, split).rows

        first = {item["feature"]: item for item in rows[split.samples[0].setup_id]}
        assert first["signal_0"]["value"] is None

    def test_notes_say_the_explanation_is_not_causal(self, forest_explanation: Explanation) -> None:
        notes = forest_explanation.summary["notes"]

        assert NON_CAUSAL_NOTE in notes
        assert "不代表這些特徵是價格變動的原因" in NON_CAUSAL_NOTE
        assert any("不是虧損的原因" in note for note in notes)

    def test_a_calibration_that_reverses_the_score_is_pointed_out(
        self, forest: ClassifierResult, data: TrainingData
    ) -> None:
        calibrator = forest.model.calibrator
        reversed_tp = replace(calibrator.per_class[TP], kind="sigmoid", slope=-0.4)
        flipped = replace(calibrator, per_class=(reversed_tp, *calibrator.per_class[1:]))
        model = replace(forest.model, calibrator=flipped)

        notes = explain_classifier(model, data.test).summary["notes"]

        assert REVERSED_NOTE in notes
        assert "方向相反" in REVERSED_NOTE

    def test_a_calibration_that_keeps_the_direction_carries_no_such_note(
        self, forest: ClassifierResult, forest_explanation: Explanation
    ) -> None:
        assert forest.model.calibrator.per_class[TP].slope > 0
        assert REVERSED_NOTE not in forest_explanation.summary["notes"]

    def test_the_result_can_be_stored_as_json(self, forest_explanation: Explanation) -> None:
        stored = {"summary": forest_explanation.summary, "rows": forest_explanation.rows}

        assert json.loads(json.dumps(stored, allow_nan=False)) == stored

    def test_explaining_twice_gives_the_same_result(
        self, forest: ClassifierResult, forest_explanation: Explanation, data: TrainingData
    ) -> None:
        again = explain_classifier(forest.model, data.test)

        assert again.summary == forest_explanation.summary
        assert again.rows == forest_explanation.rows


class TestLimits:
    def test_large_splits_are_sampled_evenly_in_time_order(
        self, forest: ClassifierResult, data: TrainingData, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(explain, "MAX_EXPLAINED_ROWS", 50)

        explanation = explain_classifier(forest.model, data.test)

        ids = [sample.setup_id for sample in data.test.samples]
        assert explanation.summary["row_count"] == 50
        assert explanation.summary["total_rows"] == len(data.test)
        assert len(explanation.rows) == 50
        assert {ids[0], ids[-1]} <= set(explanation.rows)

    def test_a_failure_is_reported_instead_of_raised(
        self, forest: ClassifierResult, data: TrainingData, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(*_: Any) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(explain, "_tree_contributions", broken)

        explanation = explain_classifier(forest.model, data.test)

        assert explanation.summary == {
            "available": False,
            "reason": "RuntimeError：模型解釋失敗，詳細內容請查看 worker 日誌",
        }
        assert explanation.rows == {}

    def test_the_failure_text_stays_in_the_log_not_in_the_result(
        self,
        forest: ClassifierResult,
        data: TrainingData,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        def broken(*_: Any) -> None:
            raise RuntimeError("/srv/internal/path secret detail")

        monkeypatch.setattr(explain, "_tree_contributions", broken)

        with caplog.at_level(logging.WARNING):
            explanation = explain_classifier(forest.model, data.test)

        assert "secret" not in explanation.summary["reason"]
        assert "secret detail" in caplog.text

    @pytest.mark.parametrize("task", ["classifier", "regressor"])
    def test_a_stop_signal_is_not_mistaken_for_a_failed_explanation(
        self,
        task: str,
        forest: ClassifierResult,
        data: TrainingData,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """worker 的時間上限是以例外的形式送進來的：它必須傳出去，不可以被當成「解釋失敗」吞掉。"""

        class StopNow(Exception):
            pass

        def interrupted(*_: Any) -> None:
            raise StopNow

        monkeypatch.setattr(explain, "_tree_contributions", interrupted)

        with pytest.raises(StopNow):
            if task == "classifier":
                explain_classifier(forest.model, data.test, stop_errors=(StopNow,))
            else:
                model = regressor(Algorithm.RANDOM_FOREST, data).model
                explain_regressor(model, data.test, stop_errors=(StopNow,))

    def test_a_long_failure_message_is_cut_short(
        self, forest: ClassifierResult, data: TrainingData, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(*_: Any) -> None:
            raise RuntimeError("x" * 5000)

        monkeypatch.setattr(explain, "_tree_contributions", broken)

        explanation = explain_classifier(forest.model, data.test)

        assert len(explanation.summary["reason"]) <= explain.REASON_LIMIT
        assert "xxx" not in explanation.summary["reason"]

    def test_an_unexpected_shape_is_reported_as_a_failure(
        self, forest: ClassifierResult, data: TrainingData, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def wrong_width(_: Any, features: np.ndarray) -> np.ndarray:
            return np.zeros((len(features), features.shape[1], 7))

        monkeypatch.setattr(explain, "_tree_contributions", wrong_width)

        explanation = explain_classifier(forest.model, data.test)

        assert explanation.summary["available"] is False
        assert "7 個類別" in explanation.summary["reason"]

    def test_a_model_that_never_saw_a_take_profit_has_nothing_to_explain(self) -> None:
        samples = [
            replace(sample, outcome="time_expired") if sample.outcome == "tp_first" else sample
            for sample in make_samples(600, seed=9)
        ]
        data = prepare(samples, FEATURE_NAMES)
        model = classifier(Algorithm.RANDOM_FOREST, data).model

        explanation = explain_classifier(model, data.test)

        assert explanation.summary["available"] is False
        assert "沒有先到停利的樣本" in explanation.summary["reason"]

    def test_no_stop_outs_in_the_split_leaves_the_loss_section_empty(
        self, forest: ClassifierResult, data: TrainingData
    ) -> None:
        keep = [index for index, s in enumerate(data.test.samples) if s.outcome != "sl_first"]
        split = replace(
            data.test,
            samples=tuple(data.test.samples[index] for index in keep),
            features=data.test.features[keep],
            weights=data.test.weights[keep],
        )

        explanation = explain_classifier(forest.model, split)

        assert explanation.summary["available"] is True
        assert explanation.summary["loss"] is None


class TestRegressor:
    @pytest.mark.parametrize("algorithm", REGRESSORS)
    def test_the_features_that_drive_net_r_rank_first(
        self, algorithm: Algorithm, data: TrainingData
    ) -> None:
        explanation = explain_regressor(regressor(algorithm, data).model, data.test)

        summary = explanation.summary
        rows = by_name(explanation)
        assert summary["available"] is True
        assert summary["method"] == METHOD_TREE
        assert summary["unit"] == UNIT_TARGET
        assert summary["explained_output"] == PRIMARY_TARGET
        assert {row["feature"] for row in summary["features"][:3]} >= SIGNALS
        assert rows["signal_0"]["direction"] > 0.8
        assert rows["signal_1"]["direction"] < -0.8

    def test_contributions_sum_to_the_prediction(self, data: TrainingData) -> None:
        estimator = regressor(Algorithm.RANDOM_FOREST, data).model.estimators[PRIMARY_TARGET]
        features = data.test.features

        values, _ = contributions(estimator, features)

        total = values.sum(axis=1)[:, 0]
        output = estimator.predict(features)
        assert values.shape == (len(features), len(FEATURE_NAMES), 1)
        assert np.allclose(total - total[0], output - output[0], atol=1e-9)

    def test_loss_section_lists_what_pulled_losing_trades_down(self, data: TrainingData) -> None:
        explanation = explain_regressor(regressor(Algorithm.RANDOM_FOREST, data).model, data.test)

        loss = explanation.summary["loss"]
        losing = sum(sample.realized_r_net < 0 for sample in data.test.samples)
        assert loss["target"] == PRIMARY_TARGET
        assert loss["row_count"] == losing
        assert {row["feature"] for row in loss["features"][:2]} == SIGNALS
        assert all(row["mean"] < 0 for row in loss["features"])

    def test_no_losing_trades_leaves_the_loss_section_empty(self, data: TrainingData) -> None:
        model = regressor(Algorithm.RANDOM_FOREST, data).model
        winners = tuple(replace(s, realized_r_net=1.0) for s in data.test.samples)
        split = replace(data.test, samples=winners)

        explanation = explain_regressor(model, split)

        assert explanation.summary["loss"] is None

    def test_a_failure_is_reported_instead_of_raised(
        self, data: TrainingData, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        model = regressor(Algorithm.RANDOM_FOREST, data).model

        def broken(*_: Any) -> None:
            raise ValueError("no trees")

        monkeypatch.setattr(explain, "_tree_contributions", broken)

        explanation = explain_regressor(model, data.test)

        assert explanation.summary == {
            "available": False,
            "reason": "ValueError：模型解釋失敗，詳細內容請查看 worker 日誌",
        }


def test_samples_fixture_is_what_these_tests_assume() -> None:
    samples: list[TrainingSample] = make_samples(200, seed=1)

    assert {sample.definition for sample in samples} == {"alpha", "beta"}
    assert all(
        (sample.features["cond_a_only"] is None) == (sample.definition == "beta")
        for sample in samples
    )
