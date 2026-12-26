"""訓練用的樣本：哪些樣本會被使用、矩陣的內容，以及資料不足或切分有問題時的拒絕。"""

import math
from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from app.modules.training.samples import (
    CLASSES,
    MIN_EVALUATION_SAMPLES,
    MIN_TRAIN_SAMPLES,
    OutcomeClass,
    TrainingDataError,
    prepare,
)
from tests.fixtures.training import FEATURE_NAMES, make_samples, untraded

pytestmark = pytest.mark.unit


class TestPrepare:
    def test_samples_are_grouped_by_the_dataset_split(self) -> None:
        data = prepare(make_samples(200), FEATURE_NAMES)

        assert (len(data.train), len(data.validation), len(data.test)) == (140, 30, 30)
        assert data.feature_names == FEATURE_NAMES
        assert {sample.split for sample in data.train.samples} == {"train"}

    def test_rows_are_ordered_by_detection_time_whatever_the_input_order(self) -> None:
        samples = make_samples(200)

        data = prepare(list(reversed(samples)), FEATURE_NAMES)

        times = [sample.detected_at for sample in data.train.samples]
        assert times == sorted(times)
        assert np.array_equal(
            data.train.features, prepare(samples, FEATURE_NAMES).train.features, equal_nan=True
        )

    def test_matrix_holds_the_feature_values_in_the_given_column_order(self) -> None:
        samples = make_samples(200, missing_share=0.0)

        data = prepare(samples, ("risk_reward", "signal_0"))

        first = data.train.samples[0]
        assert data.train.features.shape == (140, 2)
        assert data.train.features[0].tolist() == [
            first.features["risk_reward"],
            first.features["signal_0"],
        ]

    def test_missing_value_is_nan_not_zero(self) -> None:
        data = prepare(make_samples(200), FEATURE_NAMES)

        column = data.train.features[:, FEATURE_NAMES.index("cond_a_only")]
        for sample, value in zip(data.train.samples, column, strict=True):
            assert math.isnan(value) == (sample.definition != "alpha")

    def test_feature_the_sample_does_not_have_is_nan(self) -> None:
        data = prepare(make_samples(200), (*FEATURE_NAMES, "not_in_any_sample"))

        assert np.isnan(data.train.features[:, -1]).all()

    def test_untraded_purged_and_unassigned_samples_are_not_used(self) -> None:
        samples = make_samples(200)
        samples[3] = untraded(samples[3])
        samples[5] = replace(samples[5], split="purged")
        samples[7] = replace(samples[7], split=None)

        data = prepare(samples, FEATURE_NAMES)

        used = {sample.setup_id for sample in data.train.samples}
        assert len(data.train) == 137
        assert used.isdisjoint({samples[3].setup_id, samples[5].setup_id, samples[7].setup_id})

    def test_weights_are_the_dataset_sample_weights(self) -> None:
        data = prepare(make_samples(200), FEATURE_NAMES)

        assert data.train.weights.tolist() == [s.sample_weight for s in data.train.samples]

    def test_classes_follow_the_fixed_class_order(self) -> None:
        data = prepare(make_samples(200), FEATURE_NAMES)

        expected = {"tp_first": 0, "sl_first": 1, "time_expired": 2}
        assert CLASSES == (OutcomeClass.TP, OutcomeClass.SL, OutcomeClass.TIMEOUT)
        assert data.test.classes.tolist() == [expected[s.outcome] for s in data.test.samples]

    def test_target_returns_the_label_values(self) -> None:
        data = prepare(make_samples(200), FEATURE_NAMES)

        assert data.test.target("realized_r_net").tolist() == [
            sample.realized_r_net for sample in data.test.samples
        ]
        assert data.test.target("bars_held").dtype == np.float64


@pytest.mark.leakage
class TestLabelColumnsAreNotFeatures:
    """特徵清單來自資料集的特徵紀錄；答案欄位就算混進去，也不可以變成模型的輸入。"""

    @pytest.mark.parametrize(
        "name",
        [
            *("outcome", "is_win", "realized_r", "realized_r_net", "mfe_r", "mae_r", "bars_held"),
            *("exit_price", "exit_time", "seconds_to_exit", "label_end_time", "label_anything"),
        ],
    )
    def test_a_feature_named_like_a_label_column_is_rejected(self, name: str) -> None:
        with pytest.raises(TrainingDataError, match="標籤欄位"):
            prepare(make_samples(200), (*FEATURE_NAMES, name))

    def test_every_offending_name_is_listed(self) -> None:
        with pytest.raises(TrainingDataError) as refused:
            prepare(make_samples(200), (*FEATURE_NAMES, "mfe_r", "outcome"))

        assert "mfe_r、outcome" in str(refused.value)

    def test_ordinary_feature_names_are_accepted(self) -> None:
        names = (*FEATURE_NAMES, "risk_pct", "external_swing_ahead_atr", "session_is_london")

        assert prepare(make_samples(200), names).feature_names == names


class TestRejections:
    def test_too_few_training_samples(self) -> None:
        samples = make_samples(200)
        kept = [s for s in samples if s.split != "train"] + samples[: MIN_TRAIN_SAMPLES - 1]

        with pytest.raises(TrainingDataError, match=f"訓練集只有 {MIN_TRAIN_SAMPLES - 1} 筆"):
            prepare(kept, FEATURE_NAMES)

    @pytest.mark.parametrize("name", ["validation", "test"])
    def test_too_few_evaluation_samples(self, name: str) -> None:
        samples = make_samples(200)
        segment = [s for s in samples if s.split == name][: MIN_EVALUATION_SAMPLES - 1]
        kept = [s for s in samples if s.split != name] + segment

        with pytest.raises(TrainingDataError, match=f"{name} 只有 {MIN_EVALUATION_SAMPLES - 1} 筆"):
            prepare(kept, FEATURE_NAMES)

    def test_no_features(self) -> None:
        with pytest.raises(TrainingDataError, match="沒有任何特徵"):
            prepare(make_samples(200), ())

    def test_duplicate_feature_names(self) -> None:
        with pytest.raises(TrainingDataError, match="重複"):
            prepare(make_samples(200), ("signal_0", "signal_0"))

    @pytest.mark.parametrize("value", [math.nan, math.inf, "1.0", True])
    def test_feature_that_is_not_a_finite_number(self, value: object) -> None:
        samples = make_samples(200)
        samples[0] = replace(samples[0], features={**samples[0].features, "signal_0": value})

        with pytest.raises(TrainingDataError, match="signal_0 不是有限的數值"):
            prepare(samples, FEATURE_NAMES)

    @pytest.mark.parametrize("weight", [None, 0.0, -1.0, math.nan])
    def test_traded_sample_without_a_valid_weight(self, weight: float | None) -> None:
        samples = make_samples(200)
        samples[0] = replace(samples[0], sample_weight=weight)

        with pytest.raises(TrainingDataError, match="沒有有效的樣本權重"):
            prepare(samples, FEATURE_NAMES)

    def test_traded_sample_without_a_regression_target(self) -> None:
        samples = make_samples(200)
        samples[-1] = replace(samples[-1], mfe_r=None)

        with pytest.raises(TrainingDataError, match="沒有 mfe_r"):
            prepare(samples, FEATURE_NAMES).test.target("mfe_r")

    def test_unknown_regression_target(self) -> None:
        with pytest.raises(ValueError, match="沒有名為 outcome 的迴歸目標"):
            prepare(make_samples(200), FEATURE_NAMES).test.target("outcome")


@pytest.mark.leakage
class TestSplitsMustNotOverlapInTime:
    def test_training_label_decided_after_validation_starts_is_rejected(self) -> None:
        samples = make_samples(200)
        last_train = max(i for i, s in enumerate(samples) if s.split == "train")
        samples[last_train] = replace(
            samples[last_train],
            label_end_time=samples[last_train].detected_at + timedelta(hours=5),
        )

        with pytest.raises(TrainingDataError, match="切分有時間上的重疊：train"):
            prepare(samples, FEATURE_NAMES)

    def test_validation_label_decided_after_test_starts_is_rejected(self) -> None:
        samples = make_samples(200)
        last = max(i for i, s in enumerate(samples) if s.split == "validation")
        samples[last] = replace(
            samples[last], label_end_time=samples[last].detected_at + timedelta(hours=5)
        )

        with pytest.raises(TrainingDataError, match="切分有時間上的重疊：validation"):
            prepare(samples, FEATURE_NAMES)

    def test_shuffled_split_assignment_is_rejected(self) -> None:
        samples = make_samples(200)
        samples[0], samples[-1] = (
            replace(samples[0], split="test"),
            replace(samples[-1], split="train"),
        )

        with pytest.raises(TrainingDataError, match="切分有時間上的重疊"):
            prepare(samples, FEATURE_NAMES)

    def test_traded_sample_whose_label_end_time_is_unknown_is_rejected(self) -> None:
        """不知道結果是什麼時候確定的，就沒辦法確認它沒有跨到下一段。"""
        samples = make_samples(200)
        samples[10] = replace(samples[10], label_end_time=None)

        with pytest.raises(TrainingDataError, match="沒有標籤確定的時間"):
            prepare(samples, FEATURE_NAMES)

    def test_label_decided_exactly_when_the_next_segment_starts_is_allowed(self) -> None:
        samples = make_samples(200)
        last_train = max(i for i, s in enumerate(samples) if s.split == "train")
        samples[last_train] = replace(
            samples[last_train], label_end_time=samples[last_train + 1].detected_at
        )

        assert len(prepare(samples, FEATURE_NAMES).train) == 140
