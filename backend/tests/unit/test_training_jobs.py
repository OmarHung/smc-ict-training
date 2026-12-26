"""訓練工作：資料集版本能不能拿來訓練、建立工作之前的檢查。"""

import uuid
from typing import Any

import pytest

from app.core.jobs import JobStatus
from app.models import DatasetVersion
from app.modules.training.spec_io import spec_from_dict
from app.services.training_jobs import create_training_job, dataset_problem, feature_names_of

pytestmark = pytest.mark.unit

SPEC = {"task": "classification", "algorithm": "logistic_regression"}
FEATURES = {"features": {"names": ["atr_pct", "risk_reward"]}}


def _version(**overrides: Any) -> DatasetVersion:
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "status": JobStatus.SUCCEEDED.value,
        "quality_status": "pass",
        "content_checksum": "a" * 64,
        "statistics": FEATURES,
    }
    return DatasetVersion(**{**values, **overrides})


class TestFeatureNames:
    def test_the_names_recorded_at_build_time_are_returned_in_order(self) -> None:
        assert feature_names_of(_version()) == ("atr_pct", "risk_reward")

    @pytest.mark.parametrize(
        "statistics",
        [
            None,
            {},
            {"features": ["atr_pct"]},
            {"features": {}},
            {"features": {"names": "atr_pct"}},
            {"features": {"names": ["atr_pct", 3]}},
        ],
    )
    def test_missing_or_malformed_statistics_give_no_names(self, statistics: Any) -> None:
        assert feature_names_of(_version(statistics=statistics)) == ()


class TestDatasetProblem:
    def test_a_finished_version_with_checksum_and_features_can_be_trained_on(self) -> None:
        assert dataset_problem(_version()) is None

    def test_a_version_with_quality_warnings_can_still_be_trained_on(self) -> None:
        assert dataset_problem(_version(quality_status="warn")) is None

    @pytest.mark.parametrize(
        ("overrides", "expected"),
        [
            ({"status": JobStatus.RUNNING.value}, "狀態是 running"),
            ({"quality_status": "fail"}, "沒有通過品質檢查"),
            ({"content_checksum": None}, "沒有內容雜湊"),
            ({"content_checksum": ""}, "沒有內容雜湊"),
            ({"statistics": {}}, "沒有記錄特徵清單"),
        ],
    )
    def test_each_reason_a_version_cannot_be_trained_on_is_named(
        self, overrides: dict[str, Any], expected: str
    ) -> None:
        problem = dataset_problem(_version(**overrides))

        assert problem is not None
        assert expected in problem


class TestCreateTrainingJob:
    """這兩種情況都在碰到資料庫之前就拒絕，所以不需要 session。"""

    @pytest.mark.parametrize("name", ["", "-leading-dash", "has space", "名稱", "a" * 65, "a/b"])
    def test_a_model_name_outside_the_allowed_characters_is_refused(self, name: str) -> None:
        with pytest.raises(ValueError, match="模型名稱只能用"):
            create_training_job(
                None,  # type: ignore[arg-type]
                name=name,
                version=_version(),
                spec=spec_from_dict(SPEC),
                requested_by="test",
            )

    def test_a_version_that_cannot_be_trained_on_is_refused_with_its_reason(self) -> None:
        with pytest.raises(ValueError, match="沒有通過品質檢查"):
            create_training_job(
                None,  # type: ignore[arg-type]
                name="tp-model",
                version=_version(quality_status="fail"),
                spec=spec_from_dict(SPEC),
                requested_by="test",
            )
