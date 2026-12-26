"""模型訓練的 Celery task 與追蹤伺服器的記錄：直接呼叫 task 函式，不需要 broker。"""

import logging
import uuid
from typing import Any

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import DatasetVersion, ModelRecord, TrainingJob
from app.modules.training.tracking import NullTracker, TrackingRecord, TrackingResult
from app.services import training_run
from app.services.job_runner import reopen
from app.services.training_jobs import INTERRUPTED_MESSAGE, TRAIN_MODEL_TASK
from app.services.training_run import STOPPED_BY_WORKER_MESSAGE, train_model
from app.services.training_tracking import log_model
from app.workers import training_tasks
from app.workers.celery_app import celery_app
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.training import make_samples
from tests.fixtures.training_db import REGRESSOR_SPEC, pending_job, store_dataset

pytestmark = pytest.mark.integration

MAX_SAMPLES = 10_000


class RecordingTracker:
    """假的追蹤伺服器：記下收到的內容，回傳指定的結果。"""

    def __init__(self, result: TrackingResult | None = None) -> None:
        self.records: list[TrackingRecord] = []
        self._result = result or TrackingResult(run_id="run-1")

    def log(self, record: TrackingRecord) -> TrackingResult:
        self.records.append(record)
        return self._result


@pytest.fixture
def version(db_session: Session, settings: Settings) -> DatasetVersion:
    return store_dataset(db_session, settings)


@pytest.fixture(autouse=True)
def task_uses_the_test_transaction(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(training_tasks, "get_session_factory", lambda: lambda: db_session)


@pytest.fixture
def tracker(monkeypatch: pytest.MonkeyPatch) -> RecordingTracker:
    """讓 task 使用假的追蹤伺服器。"""
    recording = RecordingTracker()
    monkeypatch.setattr(training_tasks, "build_tracker", lambda *_: recording)
    return recording


def model_of(session: Session, job: TrainingJob) -> ModelRecord:
    return session.scalars(select(ModelRecord).where(ModelRecord.training_job_id == job.id)).one()


def trained(session: Session, version: DatasetVersion, spec: dict[str, Any] | None = None) -> Any:
    job = pending_job(session, version, spec)
    train_model(session, job.id, max_samples=MAX_SAMPLES)
    return job


class TestTask:
    def test_task_is_registered_under_the_name_the_api_dispatches(self) -> None:
        assert TRAIN_MODEL_TASK in celery_app.tasks
        assert celery_app.tasks[TRAIN_MODEL_TASK].name == "training.train"

    def test_task_trains_the_model_and_reports_what_was_registered(
        self, db_session: Session, version: DatasetVersion, tracker: RecordingTracker
    ) -> None:
        job = pending_job(db_session, version)

        result = training_tasks.train_model_task(str(job.id))

        model = model_of(db_session, job)
        assert result == {
            "training_job_id": str(job.id),
            "status": JobStatus.SUCCEEDED.value,
            "model_id": str(model.id),
            "model": "tp-model v1",
            "beats_baseline": True,
            "gates_passed": model.gates["passed"],
            "mlflow_run_id": "run-1",
        }
        assert len(tracker.records) == 1

    def test_expected_failure_is_returned_not_raised(
        self, db_session: Session, settings: Settings, tracker: RecordingTracker
    ) -> None:
        small = store_dataset(db_session, settings, make_samples(count=40), name="small-set")
        job = pending_job(db_session, small)

        result = training_tasks.train_model_task(str(job.id))

        assert result["status"] == "failed"
        assert "至少需要" in result["error"]
        assert db_session.get_one(TrainingJob, job.id).status == JobStatus.FAILED.value
        assert tracker.records == []

    def test_job_that_is_already_running_elsewhere_is_skipped(
        self, db_session: Session, version: DatasetVersion, tracker: RecordingTracker
    ) -> None:
        job = pending_job(db_session, version)
        db_session.commit()  # task 結束時會關閉這個 session：還沒 commit 的內容會消失

        with held_by_a_worker(job.id):
            result = training_tasks.train_model_task(str(job.id))

        assert result == {"training_job_id": str(job.id), "status": "skipped"}
        assert db_session.get_one(TrainingJob, job.id).status == JobStatus.PENDING.value

    def test_soft_time_limit_becomes_a_clear_failure(
        self,
        db_session: Session,
        version: DatasetVersion,
        tracker: RecordingTracker,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def interrupted(*_: Any) -> None:
            raise SoftTimeLimitExceeded

        monkeypatch.setattr(training_run, "_train", interrupted)
        job = pending_job(db_session, version)

        result = training_tasks.train_model_task(str(job.id))

        assert result == {
            "training_job_id": str(job.id),
            "status": "failed",
            "error": STOPPED_BY_WORKER_MESSAGE,
        }

    def test_unexpected_error_fails_the_task(
        self,
        db_session: Session,
        version: DatasetVersion,
        tracker: RecordingTracker,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def broken(*_: Any) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(training_run, "_train", broken)
        job = pending_job(db_session, version)

        with pytest.raises(RuntimeError):
            training_tasks.train_model_task(str(job.id))

        assert db_session.get_one(TrainingJob, job.id).status == JobStatus.FAILED.value

    def test_message_for_a_failed_job_does_not_run_it_again(
        self, db_session: Session, settings: Settings, tracker: RecordingTracker
    ) -> None:
        small = store_dataset(db_session, settings, make_samples(count=40), name="small-set")
        job = pending_job(db_session, small)
        training_tasks.train_model_task(str(job.id))

        result = training_tasks.train_model_task(str(job.id))

        assert result == {"training_job_id": str(job.id), "status": "failed"}
        assert db_session.get_one(TrainingJob, job.id).attempts == 1

    def test_tracking_problem_does_not_turn_a_trained_model_into_a_failure(
        self, db_session: Session, version: DatasetVersion, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(*_: Any) -> None:
            raise RuntimeError("tracking is down")

        monkeypatch.setattr(training_tasks, "build_tracker", broken)
        job = pending_job(db_session, version)

        result = training_tasks.train_model_task(str(job.id))

        assert result["status"] == JobStatus.SUCCEEDED.value
        assert result["mlflow_run_id"] is None
        assert model_of(db_session, job).mlflow_run_id is None

    def test_without_a_tracking_server_nothing_is_logged(
        self, db_session: Session, version: DatasetVersion, settings: Settings
    ) -> None:
        assert settings.mlflow_uri is None
        job = pending_job(db_session, version)

        result = training_tasks.train_model_task(str(job.id))

        model = model_of(db_session, job)
        assert result["mlflow_run_id"] is None
        assert model.mlflow_run_id is None and model.tracking_error is None


class TestRecovery:
    def test_training_interrupted_by_a_worker_restart_is_marked_failed(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)
        job.status = JobStatus.RUNNING.value
        db_session.commit()

        training_tasks.recover_interrupted_training()

        found = db_session.get_one(TrainingJob, job.id)
        assert found.status == JobStatus.FAILED.value
        assert found.error_message == INTERRUPTED_MESSAGE

    def test_training_that_is_still_running_is_left_alone(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)
        job.status = JobStatus.RUNNING.value
        db_session.commit()

        with held_by_a_worker(job.id):
            training_tasks.recover_interrupted_training()

        assert db_session.get_one(TrainingJob, job.id).status == JobStatus.RUNNING.value

    def test_recovery_runs_when_the_worker_starts(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[str] = []
        monkeypatch.setattr(
            training_tasks, "recover_interrupted_training", lambda: calls.append("recovered")
        )

        worker_ready.send(sender="test-worker")

        assert calls == ["recovered"]

    def test_recovery_problem_does_not_stop_the_worker(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def no_database() -> None:
            raise RuntimeError("database is down")

        monkeypatch.setattr(training_tasks, "get_session_factory", lambda: no_database)

        training_tasks.recover_interrupted_training()

    def test_recovery_that_fails_half_way_is_logged_and_closes_its_connection(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        closed: list[bool] = []

        class Connection:
            def close(self) -> None:
                closed.append(True)

        def broken(_: object) -> None:
            raise RuntimeError("lock timeout")

        monkeypatch.setattr(training_tasks, "get_session_factory", lambda: Connection)
        monkeypatch.setattr(training_tasks, "fail_interrupted_training", broken)

        with caplog.at_level(logging.ERROR):
            training_tasks.recover_interrupted_training()

        assert closed == [True]
        assert "檢查中斷的訓練時發生錯誤" in caplog.text

    def test_retry_made_while_the_worker_was_down_is_not_lost(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = pending_job(db_session, version)
        job.status = JobStatus.RUNNING.value
        db_session.commit()
        reopen(job)  # 使用者在 worker 停機期間要求重試
        db_session.commit()

        training_tasks.recover_interrupted_training()
        result = training_tasks.train_model_task(str(job.id))

        assert result["status"] == JobStatus.SUCCEEDED.value


class TestTracking:
    def test_model_is_logged_with_its_settings_metrics_report_and_file(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = trained(db_session, version)
        tracker = RecordingTracker()

        log_model(db_session, job.id, tracker)

        model = model_of(db_session, job)
        record = tracker.records[0]
        assert record.run_name == "tp-model-v1"
        assert record.params["algorithm"] == "logistic_regression"
        assert record.params["params.alpha"] == 1.0
        assert record.params["dataset"] == "train-set v1"
        assert record.params["dataset_checksum"] == model.dataset_checksum
        assert record.params["feature_version"] == model.feature_version
        assert record.tags["model_id"] == str(model.id)
        assert record.tags["model_version"] == "1"
        assert record.tags["training_job_id"] == str(job.id)
        assert record.tags["beats_baseline"] == "true"
        assert record.metrics["test.calibrated.log_loss"] > 0
        assert "test.comparison.log_loss_improvement.low" in record.metrics
        assert set(record.documents) == {"report.json", "explanation.json", "gates.json"}
        assert set(record.documents["report.json"]["splits"]) == {"train", "validation", "test"}
        assert record.documents["report.json"]["verdict"] == model.report["verdict"]
        assert len(record.files["model.joblib"]) == model.artifact_size

    def test_run_id_is_stored_on_the_model(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = trained(db_session, version)

        log_model(db_session, job.id, RecordingTracker(TrackingResult(run_id="abc123")))

        model = model_of(db_session, job)
        assert model.mlflow_run_id == "abc123"
        assert model.tracking_error is None

    def test_tracking_failure_is_stored_on_the_model(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = trained(db_session, version)
        failing = RecordingTracker(TrackingResult(run_id=None, error="MLflow 記錄失敗"))

        log_model(db_session, job.id, failing)

        model = model_of(db_session, job)
        assert model.mlflow_run_id is None
        assert model.tracking_error == "MLflow 記錄失敗"

    def test_model_that_was_already_logged_is_not_logged_twice(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = trained(db_session, version)
        tracker = RecordingTracker()

        log_model(db_session, job.id, tracker)
        log_model(db_session, job.id, tracker)

        assert len(tracker.records) == 1

    def test_model_being_logged_by_another_worker_is_not_logged_a_second_time(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        """同一個工作的訊息被重複投遞、第一個 worker 還在上傳時，第二個不可以再記一筆。"""
        job = trained(db_session, version)
        tracker = RecordingTracker()

        with held_by_a_worker(job.id):
            log_model(db_session, job.id, tracker)

        assert tracker.records == []
        assert model_of(db_session, job).mlflow_run_id is None

    def test_failed_logging_is_tried_again_by_the_next_message(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = trained(db_session, version)
        log_model(db_session, job.id, RecordingTracker(TrackingResult(run_id=None, error="down")))
        tracker = RecordingTracker()

        log_model(db_session, job.id, tracker)

        model = model_of(db_session, job)
        assert model.mlflow_run_id == "run-1"
        assert model.tracking_error is None

    def test_nothing_is_read_or_logged_without_a_tracking_server(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = trained(db_session, version)

        log_model(db_session, job.id, NullTracker())

        assert model_of(db_session, job).mlflow_run_id is None

    def test_job_without_a_model_is_ignored(self, db_session: Session) -> None:
        tracker = RecordingTracker()

        log_model(db_session, uuid.uuid4(), tracker)

        assert tracker.records == []

    def test_regression_metrics_are_logged_per_target(
        self, db_session: Session, version: DatasetVersion
    ) -> None:
        job = trained(db_session, version, REGRESSOR_SPEC)
        tracker = RecordingTracker()

        log_model(db_session, job.id, tracker)

        metrics = tracker.records[0].metrics
        assert "test.realized_r_net.model.mae" in metrics
        assert "test.bars_held.comparison.baseline_mae" in metrics
