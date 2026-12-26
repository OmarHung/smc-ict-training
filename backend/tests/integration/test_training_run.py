"""模型訓練的執行：資料集版本 → 訓練 → 登錄的模型、評估與預測（真實的測試資料庫）。"""

import dataclasses
import uuid
from typing import Any

import numpy as np
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import (
    DatasetVersion,
    DetectedSetupRecord,
    ModelArtifact,
    ModelEvaluation,
    ModelRecord,
    PredictionRecord,
    TrainingJob,
)
from app.modules.training.algorithms import AlgorithmUnavailableError
from app.modules.training.artifact import ArtifactError, deserialize, library_versions
from app.modules.training.classifier import train_classifier
from app.modules.training.samples import prepare
from app.modules.training.spec import TRAINING_VERSION
from app.services import training_run
from app.services.job_runner import INTERNAL_ERROR_MESSAGE, reopen
from app.services.training_jobs import TrainingJobError, TrainingJobNotFoundError
from app.services.training_run import STOPPED_BY_WORKER_MESSAGE, train_model
from app.services.training_source import load_source
from app.services.training_store import json_safe
from tests.fixtures.training import FEATURE_NAMES, make_samples, untraded
from tests.fixtures.training_db import (
    CHECKSUM,
    REGRESSOR_SPEC,
    pending_job,
    store_dataset,
)

pytestmark = pytest.mark.integration

MAX_SAMPLES = 10_000


class SoftLimit(Exception):
    """假的「時間到了」訊號（代替 Celery 的 SoftTimeLimitExceeded）。"""


@pytest.fixture
def version(db_session: Session, settings: Settings) -> DatasetVersion:
    return store_dataset(db_session, settings)


def run(session: Session, job: TrainingJob, **options: Any) -> TrainingJob:
    return train_model(session, job.id, max_samples=MAX_SAMPLES, **options)


def model_of(session: Session, job: TrainingJob) -> ModelRecord:
    return session.scalars(select(ModelRecord).where(ModelRecord.training_job_id == job.id)).one()


def count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def predictions_of(session: Session, model: ModelRecord) -> list[tuple[PredictionRecord, str]]:
    rows = session.execute(
        select(PredictionRecord, DetectedSetupRecord.setup_id)
        .join(DetectedSetupRecord, DetectedSetupRecord.id == PredictionRecord.setup_ref)
        .where(PredictionRecord.model_id == model.id)
        .order_by(DetectedSetupRecord.detected_at)
    )
    return [(prediction, setup_id) for prediction, setup_id in rows]


class TestSuccessfulTraining:
    def test_job_succeeds_and_registers_a_model_that_is_not_in_use(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)

        run(db_session, job)

        assert job.status == JobStatus.SUCCEEDED.value
        assert job.attempts == 1
        assert job.error_message is None
        assert job.started_at is not None and job.finished_at is not None
        model = model_of(db_session, job)
        assert (model.name, model.version) == ("tp-model", 1)
        assert (model.task, model.algorithm) == ("classification", "logistic_regression")
        assert model.is_active is False
        assert model.activated_at is None
        assert model.created_by == "test"

    def test_model_records_where_it_came_from(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)

        run(db_session, job)

        model = model_of(db_session, job)
        assert model.dataset_version_id == version.id
        assert model.dataset_checksum == CHECKSUM
        assert model.feature_version == version.feature_version
        assert model.dataset_versions == {
            "rule": version.rule_version,
            "setup": version.setup_version,
            "feature": version.feature_version,
            "label": version.label_version,
            "dataset": version.dataset_version,
        }
        assert model.feature_names == list(FEATURE_NAMES)
        assert model.spec == job.spec
        assert model.spec_fingerprint == job.spec_fingerprint
        assert model.training_version == TRAINING_VERSION
        assert model.library_versions == library_versions()

    def test_each_split_has_its_own_evaluation_with_the_baseline_alongside(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)

        run(db_session, job)

        model = model_of(db_session, job)
        rows = db_session.scalars(
            select(ModelEvaluation).where(ModelEvaluation.model_id == model.id)
        ).all()
        by_split = {row.split: row for row in rows}
        assert set(by_split) == {"train", "validation", "test"}
        assert {name: row.sample_count for name, row in by_split.items()} == (
            model.report["sample_counts"]
        )
        for row in rows:
            assert set(row.metrics) == {
                "uncalibrated",
                "calibrated",
                "baseline",
                "comparison",
                "uncalibrated_skill",
            }
            assert row.metrics["calibrated"]["count"] == row.sample_count
        # 各段的指標只存在 model_evaluations，模型上的報告是不分切分的部分
        assert "splits" not in model.report
        assert {"baseline", "calibration", "selection", "verdict", "warnings"} <= set(model.report)

    def test_model_trained_on_informative_features_beats_the_baseline(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)

        run(db_session, job)

        model = model_of(db_session, job)
        assert model.beats_baseline is True
        assert model.summary == model.report["verdict"]["summary"]
        assert "不代表它可以獲利" in model.summary

    def test_model_trained_on_noise_is_registered_as_not_better_than_the_baseline(
        self, db_session: Session, settings: Settings
    ) -> None:
        noise = store_dataset(db_session, settings, make_samples(signal=0.0), name="noise-set")
        job = pending_job(db_session, noise)

        run(db_session, job)

        model = model_of(db_session, job)
        assert job.status == JobStatus.SUCCEEDED.value
        assert model.beats_baseline is False
        assert model.gates["passed"] is False
        failed = {check["name"] for check in model.gates["checks"] if not check["passed"]}
        assert "beats_baseline" in failed

    def test_every_traded_sample_gets_one_prediction_linked_to_its_setup(
        self, db_session: Session, settings: Settings
    ) -> None:
        samples = make_samples()
        skipped = {samples[5].setup_id, samples[450].setup_id, samples[590].setup_id}
        mixed = [untraded(s) if s.setup_id in skipped else s for s in samples]
        version = store_dataset(db_session, settings, mixed)
        job = pending_job(db_session, version)

        run(db_session, job)

        predictions = predictions_of(db_session, model_of(db_session, job))
        predicted = [setup_id for _, setup_id in predictions]
        assert len(predicted) == len(set(predicted)) == len(samples) - len(skipped)
        assert skipped.isdisjoint(predicted)
        split_of = {sample.setup_id: sample.split for sample in samples}
        assert all(row.split == split_of[setup_id] for row, setup_id in predictions)

    def test_classifier_predictions_are_calibrated_probabilities_with_scores(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)

        run(db_session, job)

        for row, _ in predictions_of(db_session, model_of(db_session, job)):
            total = row.probability_tp + row.probability_sl + row.probability_timeout
            assert total == pytest.approx(1.0)
            assert row.setup_score == row.probability_tp
            assert row.risk_score == row.probability_sl
            assert 0.0 <= row.confidence <= 1.0
            assert row.expected_r is None and row.expected_bars_held is None

    def test_stored_model_file_reproduces_the_stored_predictions(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)
        run(db_session, job)
        model = model_of(db_session, job)
        artifact = db_session.get_one(ModelArtifact, model.id)
        source = load_source(db_session, version, max_samples=MAX_SAMPLES)
        test = prepare(source.samples, source.feature_names).test

        loaded = deserialize(artifact.content, model.artifact_checksum, model.library_versions)

        assert model.artifact_size == len(artifact.content)
        stored = {
            setup_id: row.probability_tp
            for row, setup_id in predictions_of(db_session, model)
            if row.split == "test"
        }
        recomputed = loaded.probabilities(test.features)[:, 0]
        assert [stored[sample.setup_id] for sample in test.samples] == pytest.approx(
            recomputed.tolist()
        )

    def test_only_test_predictions_carry_feature_contributions(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)

        run(db_session, job)

        model = model_of(db_session, job)
        assert model.explanation["available"] is True
        for row, _ in predictions_of(db_session, model):
            if row.split == "test":
                assert row.contributions
                assert {"feature", "value", "contribution"} == set(row.contributions[0])
                assert row.contributions[0]["feature"] in FEATURE_NAMES
            else:
                assert row.contributions is None

    def test_regression_model_stores_expected_values_instead_of_probabilities(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version, REGRESSOR_SPEC, name="r-model")

        run(db_session, job)

        model = model_of(db_session, job)
        assert model.task == "regression"
        assert model.report["primary_target"] == "realized_r_net"
        evaluation = db_session.scalars(
            select(ModelEvaluation).where(
                ModelEvaluation.model_id == model.id, ModelEvaluation.split == "test"
            )
        ).one()
        assert set(evaluation.metrics) == {"realized_r_net", "mfe_r", "mae_r", "bars_held"}
        for row, _ in predictions_of(db_session, model):
            assert row.setup_score == row.expected_r
            assert row.expected_mfe_r is not None and row.expected_mae_r is not None
            assert row.expected_bars_held is not None
            assert row.probability_tp is None and row.risk_score is None
            assert row.confidence is None

    def test_models_with_the_same_name_are_numbered_in_order(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        first = pending_job(db_session, version)
        second = pending_job(db_session, version)
        other = pending_job(db_session, version, name="another")

        for job in (first, second, other):
            run(db_session, job)

        assert model_of(db_session, first).version == 1
        assert model_of(db_session, second).version == 2
        assert model_of(db_session, other).version == 1

    def test_same_data_and_settings_give_the_same_model(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        first = pending_job(db_session, version)
        second = pending_job(db_session, version)

        run(db_session, first)
        run(db_session, second)

        one = [
            row.setup_score for row, _ in predictions_of(db_session, model_of(db_session, first))
        ]
        two = [
            row.setup_score for row, _ in predictions_of(db_session, model_of(db_session, second))
        ]
        assert one == two

    def test_finished_job_is_not_run_again_by_another_message(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)
        run(db_session, job)

        run(db_session, job)

        assert job.attempts == 1
        assert count(db_session, ModelRecord) == 1


class TestFailedTraining:
    def assert_nothing_registered(self, session: Session) -> None:
        for table in (ModelRecord, ModelArtifact, ModelEvaluation, PredictionRecord):
            assert count(session, table) == 0

    def test_unknown_job_is_reported(self, db_session: Session) -> None:
        with pytest.raises(TrainingJobNotFoundError):
            train_model(db_session, uuid.uuid4(), max_samples=MAX_SAMPLES)

    def test_too_few_samples_fails_with_the_reason_and_registers_nothing(
        self, db_session: Session, settings: Settings
    ) -> None:
        small = store_dataset(db_session, settings, make_samples(count=40), name="small-set")
        job = pending_job(db_session, small)

        with pytest.raises(TrainingJobError, match="至少需要"):
            run(db_session, job)

        assert job.status == JobStatus.FAILED.value
        assert "至少需要" in job.error_message
        assert job.stage == "loading"
        assert job.finished_at is not None
        self.assert_nothing_registered(db_session)

    def test_dataset_that_stopped_being_usable_is_refused(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)
        version.quality_status = "fail"
        db_session.flush()

        with pytest.raises(TrainingJobError, match="品質檢查"):
            run(db_session, job)

        assert job.status == JobStatus.FAILED.value
        self.assert_nothing_registered(db_session)

    def test_dataset_over_the_sample_limit_is_refused(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)

        with pytest.raises(TrainingJobError, match="超過訓練的上限 100 筆"):
            train_model(db_session, job.id, max_samples=100)

        assert job.status == JobStatus.FAILED.value

    def test_settings_changed_after_creation_are_refused(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)
        job.spec = {**job.spec, "seed": 7}
        db_session.flush()

        with pytest.raises(TrainingJobError, match="識別碼不符"):
            run(db_session, job)

        self.assert_nothing_registered(db_session)

    def test_settings_that_can_no_longer_be_read_are_refused(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)
        job.spec = {**job.spec, "training_version": "0.0.1"}
        db_session.flush()

        with pytest.raises(TrainingJobError, match="訓練設定無法使用"):
            run(db_session, job)

    def test_time_limit_stops_the_job_between_stages(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)

        with pytest.raises(TrainingJobError, match="超過時間上限（0 秒）"):
            run(db_session, job, time_limit_seconds=0)

        assert job.status == JobStatus.FAILED.value
        self.assert_nothing_registered(db_session)

    def test_stop_signal_from_the_worker_leaves_a_clear_message(
        self, db_session: Session, version: DatasetVersion, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def interrupted(*_: Any) -> None:
            raise SoftLimit

        monkeypatch.setattr(training_run, "_train", interrupted)
        job = pending_job(db_session, version)

        with pytest.raises(TrainingJobError):
            run(db_session, job, stop_errors=(SoftLimit,))

        assert job.status == JobStatus.FAILED.value
        assert job.error_message == STOPPED_BY_WORKER_MESSAGE
        assert job.stage == "training"

    def test_algorithm_that_cannot_be_loaded_fails_with_the_reason(
        self, db_session: Session, version: DatasetVersion, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def unavailable(*_: Any) -> None:
            raise AlgorithmUnavailableError("這個環境無法載入 lightgbm")

        monkeypatch.setattr(training_run, "train_classifier", unavailable)
        job = pending_job(db_session, version)

        with pytest.raises(TrainingJobError, match="無法載入 lightgbm"):
            run(db_session, job)

        assert job.status == JobStatus.FAILED.value
        assert job.error_message == "這個環境無法載入 lightgbm"
        assert job.stage == "training"
        self.assert_nothing_registered(db_session)

    def test_model_file_over_the_size_limit_fails_with_the_reason(
        self, db_session: Session, version: DatasetVersion, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def too_large(*_: Any) -> bytes:
            raise ArtifactError("模型檔超過大小上限，請減少樹的數量或深度")

        monkeypatch.setattr(training_run, "serialize", too_large)
        job = pending_job(db_session, version)

        with pytest.raises(TrainingJobError, match="超過大小上限"):
            run(db_session, job)

        assert job.status == JobStatus.FAILED.value
        assert job.stage == "saving"
        self.assert_nothing_registered(db_session)

    def test_model_whose_output_is_not_a_number_is_not_registered(
        self, db_session: Session, version: DatasetVersion, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def with_broken_output(*inputs: Any) -> Any:
            result = train_classifier(*inputs)
            broken = {
                name: np.full_like(values, np.nan) for name, values in result.predictions.items()
            }
            return dataclasses.replace(result, predictions=broken)

        monkeypatch.setattr(training_run, "train_classifier", with_broken_output)
        job = pending_job(db_session, version)

        with pytest.raises(TrainingJobError, match="不是有限數值"):
            run(db_session, job)

        assert job.status == JobStatus.FAILED.value
        assert job.stage == "saving"
        self.assert_nothing_registered(db_session)

    def test_dataset_version_that_no_longer_exists_is_reported(
        self, db_session: Session, version: DatasetVersion, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        job = pending_job(db_session, version)
        real_get = db_session.get

        def without_the_version(entity: type, identity: Any, **options: Any) -> Any:
            return None if entity is DatasetVersion else real_get(entity, identity, **options)

        monkeypatch.setattr(db_session, "get", without_the_version)

        with pytest.raises(TrainingJobError, match="找不到這次訓練使用的資料集版本"):
            run(db_session, job)

        assert job.status == JobStatus.FAILED.value
        self.assert_nothing_registered(db_session)

    def test_unexpected_error_hides_its_details_and_registers_nothing(
        self, db_session: Session, version: DatasetVersion, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(*_: Any, **__: Any) -> None:
            raise RuntimeError("secret internal detail")

        monkeypatch.setattr(training_run, "store_model", broken)
        job = pending_job(db_session, version)

        with pytest.raises(RuntimeError):
            run(db_session, job)

        assert job.status == JobStatus.FAILED.value
        assert job.error_message == f"RuntimeError：{INTERNAL_ERROR_MESSAGE}"
        assert "secret" not in job.error_message
        assert job.stage == "saving"
        self.assert_nothing_registered(db_session)

    def test_failure_while_saving_leaves_no_partial_model(
        self, db_session: Session, version: DatasetVersion, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(*_: Any, **__: Any) -> None:
            raise RuntimeError("cannot write predictions")

        monkeypatch.setattr("app.services.training_store.write_predictions", broken)
        job = pending_job(db_session, version)

        with pytest.raises(RuntimeError):
            run(db_session, job)

        self.assert_nothing_registered(db_session)

    def test_failed_job_runs_again_only_after_it_is_reopened(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)
        with pytest.raises(TrainingJobError):
            run(db_session, job, time_limit_seconds=0)

        run(db_session, job)
        assert job.status == JobStatus.FAILED.value
        assert job.attempts == 1

        reopen(job)
        db_session.commit()
        run(db_session, job)

        assert job.status == JobStatus.SUCCEEDED.value
        assert job.attempts == 2
        assert model_of(db_session, job).version == 1


class TestDatabaseRules:
    """服務以外的最後一道防線：資料庫本身不接受的狀態。"""

    def trained_models(self, session: Session, version: DatasetVersion, count: int) -> list[Any]:
        models = []
        for _ in range(count):
            job = pending_job(session, version)
            run(session, job)
            models.append(model_of(session, job))
        return models

    def test_two_models_of_the_same_kind_cannot_both_be_in_use(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        first, second = self.trained_models(db_session, version, 2)
        first.is_active = True
        db_session.flush()

        second.is_active = True
        with pytest.raises(IntegrityError, match="uq_model_registry_active_task"):
            db_session.flush()

    def test_one_training_job_cannot_have_two_models(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        (model,) = self.trained_models(db_session, version, 1)
        copied = {
            column.name: getattr(model, column.name)
            for column in ModelRecord.__table__.columns
            if column.name not in {"id", "version", "created_at"}
        }
        db_session.add(ModelRecord(**copied, id=uuid.uuid4(), version=99))

        with pytest.raises(IntegrityError, match="uq_model_registry_training_job"):
            db_session.flush()

    def test_dataset_version_used_by_a_model_cannot_be_deleted(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        self.trained_models(db_session, version, 1)

        with pytest.raises(IntegrityError):
            db_session.execute(delete(DatasetVersion).where(DatasetVersion.id == version.id))


class TestJsonSafe:
    def test_numpy_values_become_plain_python_values(self) -> None:
        value = {"a": np.float64(1.5), "b": np.int64(3), "c": np.array([1.0, 2.0]), 4: (1, 2)}

        cleaned = json_safe(value)

        assert cleaned == {"a": 1.5, "b": 3, "c": [1.0, 2.0], "4": [1, 2]}
        assert type(cleaned["a"]) is float and type(cleaned["b"]) is int

    def test_values_that_json_cannot_hold_become_null(self) -> None:
        value = {"nan": float("nan"), "inf": np.float64("inf"), "nested": [float("-inf"), 1.0]}

        assert json_safe(value) == {"nan": None, "inf": None, "nested": [None, 1.0]}

    def test_other_values_are_kept(self) -> None:
        value = {"text": "ok", "flag": True, "none": None, "count": 2}

        assert json_safe(value) == value
