"""實驗追蹤：內容確實記到 MLflow；MLflow 出問題時只回報、不讓訓練失敗。

MLflow 的追蹤後端用暫存目錄裡的 SQLite，不需要伺服器。
"""

import json
import logging
import math
import os
from pathlib import Path
from typing import Any

import pytest

from app.modules.training import tracking
from app.modules.training.tracking import (
    BATCH_SIZE,
    MAX_PARAM_LENGTH,
    MlflowTracker,
    NullTracker,
    TrackingRecord,
    build_tracker,
    flatten_metrics,
    redact,
)

pytestmark = pytest.mark.unit

EXPERIMENT = "unit-test"


@pytest.fixture
def store(tmp_path: Path) -> str:
    return f"sqlite:///{tmp_path / 'mlflow.db'}"


@pytest.fixture
def tracker(store: str, tmp_path: Path) -> MlflowTracker:
    return MlflowTracker(store, EXPERIMENT, artifact_location=(tmp_path / "artifacts").as_uri())


def client_for(store: str) -> Any:
    from mlflow.tracking import MlflowClient

    return MlflowClient(tracking_uri=store)


def record(**changes: Any) -> TrackingRecord:
    settings: dict[str, Any] = {
        "run_name": "classification-xgboost-v3",
        "params": {"algorithm": "xgboost", "params.max_depth": 3, "seed": 42},
        "metrics": {"test.calibrated.log_loss": 0.61, "test.log_loss_skill": 0.04},
        "tags": {"model_version": "3", "dataset_version_id": "abc", "feature_version": "1.0.0"},
        "documents": {"report.json": {"verdict": {"beats_baseline": False}, "說明": "中文"}},
        "files": {"model.joblib": b"\x00\x01model-bytes"},
        **changes,
    }
    return TrackingRecord(**settings)


class TestMlflowTracker:
    def test_a_run_holds_the_params_metrics_tags_and_files(
        self, tracker: MlflowTracker, store: str, tmp_path: Path
    ) -> None:
        result = tracker.log(record())

        assert result.is_logged and result.error is None
        client = client_for(store)
        run = client.get_run(result.run_id)
        assert run.info.status == "FINISHED"
        assert run.info.run_name == "classification-xgboost-v3"
        assert run.data.params == {"algorithm": "xgboost", "params.max_depth": "3", "seed": "42"}
        assert run.data.metrics == {"test.calibrated.log_loss": 0.61, "test.log_loss_skill": 0.04}
        assert run.data.tags["model_version"] == "3"
        assert run.data.tags["dataset_version_id"] == "abc"
        assert run.data.tags["feature_version"] == "1.0.0"
        assert {item.path for item in client.list_artifacts(result.run_id)} == {
            "report.json",
            "model.joblib",
        }
        folder = Path(client.download_artifacts(result.run_id, "", str(tmp_path / "out")))
        assert (folder / "model.joblib").read_bytes() == b"\x00\x01model-bytes"
        assert json.loads((folder / "report.json").read_text(encoding="utf-8")) == {
            "verdict": {"beats_baseline": False},
            "說明": "中文",
        }

    def test_later_runs_go_into_the_same_experiment(
        self, tracker: MlflowTracker, store: str
    ) -> None:
        first = tracker.log(record(run_name="one"))
        second = tracker.log(record(run_name="two"))

        client = client_for(store)
        experiment = client.get_experiment_by_name(EXPERIMENT)
        runs = client.search_runs([experiment.experiment_id])
        assert {run.info.run_id for run in runs} == {first.run_id, second.run_id}

    def test_many_params_and_metrics_are_sent_in_batches(
        self, tracker: MlflowTracker, store: str
    ) -> None:
        count = BATCH_SIZE * 2 + 5
        params = {f"p{index}": index for index in range(count)}
        metrics = {f"m{index}": float(index) for index in range(count)}

        result = tracker.log(record(params=params, metrics=metrics))

        run = client_for(store).get_run(result.run_id)
        assert len(run.data.params) == len(run.data.metrics) == count

    def test_values_mlflow_cannot_store_are_left_out_or_cut(
        self, tracker: MlflowTracker, store: str
    ) -> None:
        result = tracker.log(
            record(
                params={"long": "x" * 5000},
                metrics={"fine": 1.0, "nan": math.nan, "inf": math.inf},
            )
        )

        run = client_for(store).get_run(result.run_id)
        assert run.data.params == {"long": "x" * MAX_PARAM_LENGTH}
        assert run.data.metrics == {"fine": 1.0}

    def test_file_names_cannot_escape_the_upload_folder(
        self, tracker: MlflowTracker, store: str
    ) -> None:
        result = tracker.log(record(files={"../../outside.joblib": b"x"}))

        client = client_for(store)
        assert "outside.joblib" in {item.path for item in client.list_artifacts(result.run_id)}

    def test_a_failure_is_reported_not_raised(
        self, tracker: MlflowTracker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def unreachable(_: TrackingRecord) -> str:
            raise ConnectionError("cannot reach the server")

        monkeypatch.setattr(tracker, "_log", unreachable)

        result = tracker.log(record())

        assert result.is_logged is False
        assert result.error == "MLflow 記錄失敗（ConnectionError），詳細內容請查看 worker 日誌"

    def test_credentials_in_the_server_address_never_reach_the_result_or_the_log(
        self,
        tracker: MlflowTracker,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        def unreachable(_: TrackingRecord) -> str:
            raise ConnectionError("failed: https://operator:hunter2@mlflow.internal/api")

        monkeypatch.setattr(tracker, "_log", unreachable)

        with caplog.at_level(logging.WARNING, logger=tracking.__name__):
            result = tracker.log(record())

        assert "hunter2" not in (result.error or "")
        assert "hunter2" not in caplog.text
        assert "mlflow.internal" in caplog.text

    def test_a_run_that_fails_half_way_is_marked_failed(
        self, tracker: MlflowTracker, store: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def disk_full(*_: Any) -> None:
            raise OSError("no space left on device")

        monkeypatch.setattr(MlflowTracker, "_write", staticmethod(disk_full))

        result = tracker.log(record())

        client = client_for(store)
        experiment = client.get_experiment_by_name(EXPERIMENT)
        (run,) = client.search_runs([experiment.experiment_id])
        assert result.is_logged is False
        assert result.error is not None
        assert run.info.status == "FAILED"

    def test_an_experiment_another_worker_created_at_the_same_moment_is_used(
        self, tracker: MlflowTracker, store: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from mlflow.tracking import MlflowClient

        original = MlflowClient.create_experiment

        def created_by_someone_else(self: Any, name: str, **settings: Any) -> str:
            original(self, name, **settings)  # 另一個 worker 搶先建好了
            raise RuntimeError("experiment already exists")

        monkeypatch.setattr(MlflowClient, "create_experiment", created_by_someone_else)

        result = tracker.log(record())

        client = client_for(store)
        experiment = client.get_experiment_by_name(EXPERIMENT)
        assert result.is_logged is True
        assert client.get_run(result.run_id).info.experiment_id == experiment.experiment_id

    def test_an_experiment_that_cannot_be_created_is_reported(
        self, tracker: MlflowTracker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from mlflow.tracking import MlflowClient

        def refuse(*_: Any, **__: Any) -> str:
            raise RuntimeError("permission denied")

        monkeypatch.setattr(MlflowClient, "create_experiment", refuse)

        result = tracker.log(record())

        assert result.is_logged is False
        assert result.error is not None

    def test_a_failed_run_that_cannot_be_closed_is_still_reported(
        self,
        tracker: MlflowTracker,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from mlflow.tracking import MlflowClient

        def fail(*_: Any, **__: Any) -> None:
            raise OSError("connection reset")

        monkeypatch.setattr(MlflowTracker, "_write", staticmethod(fail))
        monkeypatch.setattr(MlflowClient, "set_terminated", fail)

        with caplog.at_level(logging.WARNING):
            result = tracker.log(record())

        assert result.is_logged is False
        assert result.error is not None
        assert "標成 FAILED" in caplog.text

    def test_a_store_mlflow_refuses_is_reported(self, tmp_path: Path) -> None:
        refused = MlflowTracker("not-a-scheme://nowhere", EXPERIMENT)

        result = refused.log(record())

        assert result.is_logged is False
        assert result.error is not None

    def test_waits_on_an_unreachable_server_are_bounded(
        self, tracker: MlflowTracker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("MLFLOW_HTTP_REQUEST_TIMEOUT", raising=False)
        monkeypatch.delenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", raising=False)

        tracker.log(record())

        assert os.environ["MLFLOW_HTTP_REQUEST_TIMEOUT"] == tracking.HTTP_TIMEOUT_SECONDS
        assert os.environ["MLFLOW_HTTP_REQUEST_MAX_RETRIES"] == tracking.HTTP_MAX_RETRIES

    def test_an_operator_setting_for_the_wait_is_kept(
        self, tracker: MlflowTracker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("MLFLOW_HTTP_REQUEST_TIMEOUT", "77")

        tracker.log(record())

        assert os.environ["MLFLOW_HTTP_REQUEST_TIMEOUT"] == "77"


class TestNullTracker:
    def test_nothing_is_logged_and_nothing_is_wrong(self) -> None:
        result = NullTracker().log(record())

        assert (result.run_id, result.error, result.is_logged) == (None, None, False)


class TestBuildTracker:
    @pytest.mark.parametrize("uri", [None, "", "   "])
    def test_no_address_means_no_tracking(self, uri: str | None) -> None:
        assert isinstance(build_tracker(uri, EXPERIMENT), NullTracker)

    def test_an_address_means_mlflow(self) -> None:
        assert isinstance(build_tracker(" http://mlflow:5000 ", EXPERIMENT), MlflowTracker)


class TestFlattenMetrics:
    def test_nested_numbers_become_dotted_paths(self) -> None:
        tree = {
            "test": {"calibrated": {"log_loss": 0.6, "count": 200}, "skill": 0.05},
            "train": {"log_loss": 0.5},
        }

        assert flatten_metrics(tree) == {
            "test.calibrated.log_loss": 0.6,
            "test.calibrated.count": 200.0,
            "test.skill": 0.05,
            "train.log_loss": 0.5,
        }

    def test_everything_that_is_not_a_finite_number_is_skipped(self) -> None:
        tree = {
            "curve": [{"predicted": 0.1}],
            "is_better": True,
            "note": "文字",
            "missing": None,
            "nan": math.nan,
            "inf": -math.inf,
            "kept": 1,
        }

        assert flatten_metrics(tree) == {"kept": 1.0}

    def test_a_prefix_is_put_in_front(self) -> None:
        assert flatten_metrics({"a": {"b": 2}}, "splits") == {"splits.a.b": 2.0}

    def test_paths_too_long_for_mlflow_are_skipped(self) -> None:
        assert flatten_metrics({"k" * 300: 1.0, "ok": 2.0}) == {"ok": 2.0}


class TestRedact:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("https://user:secret@host/path", "https://***@host/path"),
            (
                "see postgresql://u:p@db:5432/x and http://a:b@c",
                "see postgresql://***@db:5432/x and http://***@c",
            ),
            ("http://host/path?x=1", "http://host/path?x=1"),
            ("http://user:pa/ss@host:5000/api", "http://***@host:5000/api"),
            ("http://user:p@ss@host/api", "http://***@host/api"),
            ("http://host/api?token=abc123&page=2", "http://host/api?token=***&page=2"),
            ("http://host/api?page=2&api_key=abc123", "http://host/api?page=2&api_key=***"),
            ("failed: password=hunter2 for user", "failed: password=*** for user"),
            ("no address here", "no address here"),
        ],
    )
    def test_user_and_password_in_addresses_are_hidden(self, text: str, expected: str) -> None:
        assert redact(text) == expected
