"""Setup 排序：信心與風險分數的定義，以及「挑出來的有沒有比較好」的評估。"""

import json

import numpy as np
import pytest

from app.modules.training.ranking import (
    MIN_SELECTED,
    TOP_SHARE,
    confidence,
    risk_score,
    selection_report,
)

pytestmark = pytest.mark.unit


class TestConfidence:
    def test_equal_probabilities_mean_no_confidence(self) -> None:
        assert confidence(np.full((1, 3), 1 / 3))[0] == pytest.approx(0.0, abs=1e-12)

    def test_a_certain_answer_means_full_confidence(self) -> None:
        assert confidence(np.array([[1.0, 0.0, 0.0]]))[0] == pytest.approx(1.0)

    def test_sharper_probabilities_give_more_confidence(self) -> None:
        values = confidence(np.array([[0.4, 0.4, 0.2], [0.6, 0.3, 0.1], [0.9, 0.05, 0.05]]))

        assert values[0] < values[1] < values[2]
        assert ((values >= 0) & (values <= 1)).all()

    def test_which_class_is_likely_does_not_matter(self) -> None:
        values = confidence(np.array([[0.7, 0.2, 0.1], [0.1, 0.7, 0.2]]))

        assert values[0] == pytest.approx(values[1])


class TestRiskScore:
    def test_it_is_the_stop_loss_probability(self) -> None:
        probabilities = np.array([[0.5, 0.3, 0.2], [0.1, 0.8, 0.1]])

        assert risk_score(probabilities).tolist() == [0.3, 0.8]

    def test_it_does_not_share_memory_with_the_input(self) -> None:
        probabilities = np.array([[0.5, 0.3, 0.2]])

        risk_score(probabilities)[0] = 9.0

        assert probabilities[0, 1] == 0.3


class TestSelectionReport:
    def test_a_score_that_tracks_the_result_selects_better_setups(self) -> None:
        rng = np.random.default_rng(0)
        realized = rng.normal(-0.1, 1.0, size=1000)
        score = realized + rng.normal(0, 0.5, size=1000)

        report = selection_report(score, realized)

        assert report["selected_count"] == 200
        assert report["lift"]["is_positive"] is True
        assert report["selected"]["is_positive"] is True
        assert report["selected"]["mean"] > report["mean_r"]
        assert report["score_spearman"] > 0.7

    def test_a_score_unrelated_to_the_result_shows_no_lift(self) -> None:
        rng = np.random.default_rng(0)
        realized = rng.normal(-0.1, 1.0, size=1000)
        score = rng.normal(size=1000)

        report = selection_report(score, realized)

        assert report["lift"]["is_positive"] is False
        assert report["lift"]["low"] < 0 < report["lift"]["high"]
        assert report["selected"]["is_positive"] is False

    def test_better_than_the_rest_is_not_the_same_as_profitable(self) -> None:
        # 全部都虧，只是分數高的虧得比較少
        rng = np.random.default_rng(0)
        score = rng.normal(size=1000)
        realized = -1.0 + 0.2 * score + rng.normal(0, 0.05, size=1000)

        report = selection_report(score, realized)

        assert report["lift"]["is_positive"] is True
        assert report["selected"]["is_positive"] is False
        assert report["selected"]["high"] < 0

    def test_lift_is_exactly_selected_mean_minus_overall_mean(self) -> None:
        rng = np.random.default_rng(3)
        realized = rng.normal(size=333)
        score = rng.normal(size=333)

        report = selection_report(score, realized)

        top = np.argsort(-score, kind="stable")[: report["selected_count"]]
        assert report["selected_count"] == 67
        assert report["selected"]["mean"] == pytest.approx(realized[top].mean())
        assert report["lift"]["mean"] == pytest.approx(realized[top].mean() - realized.mean())
        assert report["mean_r"] == pytest.approx(realized.mean())

    def test_ties_go_to_the_earlier_sample(self) -> None:
        score = np.array([1.0] * 100 + [0.0] * 100)
        score[150] = 1.0
        realized = np.arange(200, dtype=float)

        report = selection_report(score, realized)

        # 分數最高的有 101 筆，取前 40 筆：依時間是第 0 ~ 39 筆
        assert report["selected_count"] == 40
        assert report["selected"]["mean"] == pytest.approx(19.5)

    def test_too_few_selected_samples_are_not_evaluated(self) -> None:
        count = int((MIN_SELECTED - 1) / TOP_SHARE)
        rng = np.random.default_rng(0)

        report = selection_report(rng.normal(size=count), rng.normal(size=count))

        assert report["selected_count"] == MIN_SELECTED - 1
        assert report["selected"] is None
        assert report["lift"] is None
        assert "沒有評估" in report["note"]

    def test_a_constant_score_cannot_rank_anything(self) -> None:
        rng = np.random.default_rng(0)

        report = selection_report(np.full(500, 0.4), rng.normal(size=500))

        assert report["selected"] is None
        assert report["score_spearman"] is None
        assert "分數都相同" in report["note"]

    def test_the_report_can_be_stored_as_json(self) -> None:
        rng = np.random.default_rng(0)

        report = selection_report(rng.normal(size=300), rng.normal(size=300))

        assert json.loads(json.dumps(report, allow_nan=False)) == report

    def test_the_same_input_gives_the_same_interval(self) -> None:
        rng = np.random.default_rng(0)
        score, realized = rng.normal(size=300), rng.normal(size=300)

        assert selection_report(score, realized) == selection_report(score, realized)

    @pytest.mark.parametrize("shift", [-2.0, 2.0, 50.0])
    def test_the_lift_interval_does_not_depend_on_the_level_of_the_results(
        self, shift: float
    ) -> None:
        """淨 R 全部加上同一個數字，「挑出來的 − 全部的」不變，它的區間也不應該變。"""
        rng = np.random.default_rng(6)
        score = rng.normal(size=400)
        realized = 0.5 * score + rng.normal(size=400)

        lift = selection_report(score, realized)["lift"]
        moved = selection_report(score, realized + shift)["lift"]

        assert moved["mean"] == pytest.approx(lift["mean"])
        assert moved["low"] == pytest.approx(lift["low"])
        assert moved["high"] == pytest.approx(lift["high"])

    def test_the_lift_interval_covers_zero_about_as_often_as_it_claims(self) -> None:
        """分數與結果無關時，95% 區間不含 0 的比例應該接近 5%，不是接近 0。"""
        rng = np.random.default_rng(7)
        misses = 0
        for _ in range(60):
            lift = selection_report(rng.normal(size=300), rng.normal(-1.2, 1.0, size=300))["lift"]
            misses += lift["low"] > 0 or lift["high"] < 0

        assert 1 <= misses <= 9
