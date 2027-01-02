"""新舊模型的比較：只看兩者都沒看過的樣本，三項檢查全部通過才可以替換。"""

from datetime import timedelta
from typing import Any

import numpy as np
import pytest

from app.modules.training.challenge import (
    GATE_BEATS_CHAMPION,
    GATE_NEW_SAMPLES,
    GATE_SELECTION,
    compare,
    newer_than,
)
from app.modules.training.challenge_policy import POLICY, ChallengePolicy
from app.modules.training.classifier import train_classifier
from app.modules.training.regressor import TrainedRegressor
from app.modules.training.samples import PRIMARY_TARGET, SplitData, prepare
from tests.fixtures.training import FEATURE_NAMES, T0, make_samples
from tests.fixtures.training_db import REGRESSOR_SPEC, make_spec


class Fixed:
    """永遠輸出事先給定的預測。"""

    def __init__(self, values: np.ndarray) -> None:
        self.values = values

    def predict(self, features: np.ndarray) -> np.ndarray:
        return self.values


def model(values: np.ndarray) -> TrainedRegressor:
    return TrainedRegressor(
        make_spec(REGRESSOR_SPEC), FEATURE_NAMES, {PRIMARY_TARGET: Fixed(values)}
    )


@pytest.fixture(scope="module")
def data() -> SplitData:
    return prepare(make_samples(2000), FEATURE_NAMES).test


def run(champion: np.ndarray, challenger: np.ndarray, data: SplitData, **options: Any) -> Any:
    return compare(
        model(champion),
        model(challenger),
        champion_data=data,
        challenger_data=data,
        policy=options.get("policy", POLICY),
    )


def checks(report: Any) -> dict[str, bool]:
    return {check["name"]: check["passed"] for check in report["checks"]}


def test_only_samples_from_the_given_moment_on_are_kept(data: SplitData) -> None:
    moment = data.samples[100].detected_at

    kept = newer_than(data, moment)

    assert kept.samples == data.samples[100:]
    assert len(kept.features) == len(kept.weights) == len(data) - 100
    assert len(newer_than(data, T0 + timedelta(days=9999))) == 0


def test_a_clearly_better_model_may_replace_the_old_one(data: SplitData) -> None:
    actual = data.target(PRIMARY_TARGET)

    report = run(np.linspace(0, 0.1, len(data)), actual * 0.5, data)

    assert report["passed"] is True
    assert all(checks(report).values())
    assert report["samples"] == len(data)
    assert report["models"]["challenger"]["loss"] < report["models"]["champion"]["loss"]


def test_the_same_predictions_are_not_an_improvement(data: SplitData) -> None:
    values = data.target(PRIMARY_TARGET) * 0.5

    report = run(values, values, data)

    assert report["passed"] is False
    assert checks(report) == {
        GATE_NEW_SAMPLES: True,
        GATE_BEATS_CHAMPION: False,
        GATE_SELECTION: True,
    }


def test_better_predictions_that_pick_worse_setups_do_not_pass(data: SplitData) -> None:
    """預測的誤差比較小，但照它的分數挑，挑到的反而比較差。"""
    actual = data.target(PRIMARY_TARGET)
    champion = actual * 10

    report = run(champion, -actual * 0.01, data)

    assert checks(report)[GATE_BEATS_CHAMPION] is True
    assert checks(report)[GATE_SELECTION] is False
    assert report["passed"] is False


def test_constant_scores_cannot_be_ranked(data: SplitData) -> None:
    report = run(data.target(PRIMARY_TARGET) * 0.5, np.zeros(len(data)), data)

    assert checks(report)[GATE_SELECTION] is False
    assert report["models"]["challenger"]["selected_r"] is None


def test_with_too_few_samples_no_score_is_shown(data: SplitData) -> None:
    policy = ChallengePolicy(min_new_samples=len(data) + 1)

    report = run(data.target(PRIMARY_TARGET), data.target(PRIMARY_TARGET), data, policy=policy)

    assert report["passed"] is False
    assert checks(report) == {GATE_NEW_SAMPLES: False}
    assert report["models"] is None


def test_classifiers_are_compared_on_the_probability_of_what_happened() -> None:
    trained = [
        train_classifier(make_spec(), prepare(make_samples(600, signal=signal), FEATURE_NAMES))
        for signal in (0.0, 1.5)
    ]
    newer = prepare(make_samples(2000, seed=7), FEATURE_NAMES).test

    report = compare(
        trained[0].model,
        trained[1].model,
        champion_data=newer,
        challenger_data=newer,
        policy=POLICY,
    )

    assert report["passed"] is True


def test_policy_survives_being_stored() -> None:
    assert ChallengePolicy.from_dict(POLICY.to_dict()) == POLICY
