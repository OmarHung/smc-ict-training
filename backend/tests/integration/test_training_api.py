"""Training API 的整合測試（真實測試資料庫；背景工作派送以假的派送器取代）。

`POST /training/jobs` 只建立並派送訓練；測試裡用同一個交易直接執行，等同 worker 做的事。
"""

import contextlib
import uuid
from datetime import timedelta
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.jobs import JobStatus
from app.models import AuditLog, DatasetVersion, TrainingJob
from app.modules.training.samples import TrainingSample
from app.schemas.training import TrainingJobRequest
from app.services import training_api
from app.services.training_jobs import TRAIN_MODEL_TASK, TrainingJobError
from app.services.training_run import train_model
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.training import make_samples
from tests.fixtures.training_db import CLASSIFIER_SPEC, REGRESSOR_SPEC, store_dataset

pytestmark = pytest.mark.integration

ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
JOBS = "/api/v1/training/jobs"
MAX_SAMPLES = 10_000
NAMES = ("alpha", "beta")


async def store(
    async_db: AsyncSession,
    settings: Settings,
    samples: list[TrainingSample] | None = None,
    **options: Any,
) -> str:
    """寫入一個資料集版本，回傳它的 id。"""

    def arrange(session: Session) -> str:
        return str(store_dataset(session, settings, samples, **options).id)

    version_id = await async_db.run_sync(arrange)
    await async_db.commit()
    return version_id


def job_payload(
    version_id: str, *, name: str = "tp-model", spec: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "name": name,
        "dataset_version_id": version_id,
        "spec": CLASSIFIER_SPEC if spec is None else spec,
    }


async def request_job(api_client: AsyncClient, version_id: str, **options: Any) -> dict[str, Any]:
    response = await api_client.post(JOBS, json=job_payload(version_id, **options), headers=ADMIN)
    assert response.status_code == 202, response.text
    return response.json()["data"]


async def execute_pending(async_db: AsyncSession, job_id: str, **options: Any) -> None:
    """做 worker 會做的事：執行已建立的訓練工作（可預期的失敗留在工作紀錄上）。"""

    def work(session: Session) -> None:
        with contextlib.suppress(TrainingJobError):
            train_model(session, uuid.UUID(job_id), max_samples=MAX_SAMPLES, **options)

    await async_db.run_sync(work)
    await async_db.commit()


async def get_job(api_client: AsyncClient, job_id: str) -> dict[str, Any]:
    response = await api_client.get(f"{JOBS}/{job_id}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


@pytest_asyncio.fixture
async def dataset(async_db: AsyncSession, settings: Settings) -> str:
    """一個建好的資料集版本（600 筆有成交的樣本）。"""
    return await store(async_db, settings)


# ---- 建立 ----
class TestCreate:
    async def test_job_is_created_and_handed_to_the_worker(
        self, api_client: AsyncClient, dataset: str, dispatched_jobs: list[tuple[str, str]]
    ) -> None:
        response = await api_client.post(JOBS, json=job_payload(dataset), headers=ADMIN)

        assert response.status_code == 202
        job = response.json()["data"]
        assert job["status"] == JobStatus.PENDING.value
        assert job["stage"] is None
        assert job["model_id"] is None
        assert (job["name"], job["task"], job["algorithm"]) == (
            "tp-model",
            "classification",
            "logistic_regression",
        )
        assert job["dataset"] == {"id": dataset, "name": "train-set", "version": 1}
        assert job["requested_by"] == "admin"
        assert dispatched_jobs == [(TRAIN_MODEL_TASK, job["id"])]

    async def test_stored_settings_are_complete_with_the_defaults_filled_in(
        self, api_client: AsyncClient, dataset: str
    ) -> None:
        job = await request_job(api_client, dataset)

        assert job["spec"] == {
            "task": "classification",
            "algorithm": "logistic_regression",
            "params": {"alpha": 1.0, "max_iter": 1000},
            "calibration": "sigmoid",
            "class_weight": "none",
            "use_sample_weight": True,
            "seed": 42,
            "training_version": job["training_version"],
        }
        assert len(job["spec_fingerprint"]) == 16

    async def test_creating_a_job_requires_the_admin_key(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> None:
        response = await api_client.post(JOBS, json=job_payload(dataset))

        assert response.status_code == 401
        assert (await async_db.scalars(select(TrainingJob))).all() == []

    async def test_request_is_recorded_in_the_audit_log(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> None:
        job = await request_job(api_client, dataset)

        entry = (
            await async_db.scalars(
                select(AuditLog).where(AuditLog.action == training_api.TRAIN_AUDIT_ACTION)
            )
        ).one()
        assert entry.actor == "admin"
        assert (entry.target_type, entry.target_id) == ("training_job", job["id"])
        assert entry.detail == {
            "name": "tp-model",
            "task": "classification",
            "algorithm": "logistic_regression",
            "dataset_version_id": dataset,
            "dataset": "train-set v1",
            "spec_fingerprint": job["spec_fingerprint"],
        }

    @pytest.mark.parametrize(
        "change",
        [
            {"name": None},
            {"name": "has space"},
            {"name": "x" * 65},
            {"dataset_version_id": "not-a-uuid"},
            {"spec": "logistic"},
            {"unexpected": 1},
        ],
    )
    async def test_malformed_request_is_rejected(
        self, api_client: AsyncClient, dataset: str, change: dict[str, Any]
    ) -> None:
        payload = {**job_payload(dataset), **change}

        response = await api_client.post(JOBS, json=payload, headers=ADMIN)

        assert response.status_code == 422
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    @pytest.mark.parametrize(
        ("spec", "expected"),
        [
            ({"task": "classification"}, "缺少必要的欄位"),
            ({"task": "classification", "algorithm": "deep_net"}, "algorithm 必須是其中之一"),
            ({**CLASSIFIER_SPEC, "params": {"depth": 3}}, "沒有這些超參數"),
            ({**CLASSIFIER_SPEC, "params": {"alpha": -1}}, "alpha 必須是"),
            ({**CLASSIFIER_SPEC, "params": {"max_iter": "100"}}, "max_iter 必須是"),
            ({**CLASSIFIER_SPEC, "seed": True}, "seed 必須是"),
            ({**CLASSIFIER_SPEC, "extra": 1}, "未知的欄位"),
            ({"task": "regression", "algorithm": "logistic_regression"}, "不支援"),
            ({**REGRESSOR_SPEC, "calibration": "sigmoid"}, "calibration 與 class_weight"),
            ({**CLASSIFIER_SPEC, "training_version": "0.0.1"}, "訓練版本不符"),
        ],
    )
    async def test_invalid_settings_are_explained(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        dataset: str,
        spec: dict[str, Any],
        expected: str,
    ) -> None:
        response = await api_client.post(JOBS, json=job_payload(dataset, spec=spec), headers=ADMIN)

        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "VALIDATION_ERROR"
        assert expected in error["message"]
        assert (await async_db.scalars(select(TrainingJob))).all() == []

    async def test_unknown_dataset_version_is_not_found(self, api_client: AsyncClient) -> None:
        response = await api_client.post(JOBS, json=job_payload(str(uuid.uuid4())), headers=ADMIN)

        assert response.status_code == 404

    async def test_dataset_that_is_not_built_yet_is_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        pending = await store(async_db, settings, status=JobStatus.RUNNING.value)

        response = await api_client.post(JOBS, json=job_payload(pending), headers=ADMIN)

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "DATASET_NOT_READY"

    async def test_dataset_that_failed_its_quality_checks_is_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        poor = await store(async_db, settings, quality_status="fail")

        response = await api_client.post(JOBS, json=job_payload(poor), headers=ADMIN)

        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "DATASET_NOT_USABLE"
        assert "品質檢查" in error["message"]

    async def test_dataset_without_a_feature_list_is_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        bare = await store(async_db, settings, feature_names=())

        response = await api_client.post(JOBS, json=job_payload(bare), headers=ADMIN)

        assert response.status_code == 422
        assert "特徵清單" in response.json()["error"]["message"]

    async def test_algorithm_whose_package_is_not_installed_is_refused(
        self, api_client: AsyncClient, dataset: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(training_api, "missing_package", lambda algorithm: "lightgbm")
        spec = {"task": "classification", "algorithm": "lightgbm"}

        response = await api_client.post(JOBS, json=job_payload(dataset, spec=spec), headers=ADMIN)

        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "ALGORITHM_UNAVAILABLE"
        assert "lightgbm" in error["message"]

    async def test_queue_failure_is_reported_and_the_job_is_marked_failed(
        self, async_db: AsyncSession, dataset: str
    ) -> None:
        def broken(task_name: str, job_id: str) -> str:
            raise ConnectionError("redis://user:secret@queue:6379")

        with pytest.raises(AppError) as caught:
            await training_api.request_training(
                async_db,
                TrainingJobRequest(**job_payload(dataset)),
                actor="admin",
                request_ip=None,
                dispatch=broken,
            )

        assert caught.value.status_code == 503
        assert "secret" not in str(caught.value.message)
        job = (await async_db.scalars(select(TrainingJob))).one()
        assert job.status == JobStatus.FAILED.value
        assert job.finished_at is not None


# ---- 查詢 ----
class TestJobs:
    @pytest.mark.parametrize("newest", ["alpha", "beta"])
    async def test_list_shows_the_newest_first(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str, newest: str
    ) -> None:
        """測試裡的兩個工作在同一個交易內建立，時間相同；這裡明確指定先後再檢查順序。"""
        created = {name: await request_job(api_client, dataset, name=name) for name in NAMES}
        older = next(name for name in created if name != newest)
        await async_db.execute(
            update(TrainingJob)
            .where(TrainingJob.id == uuid.UUID(created[older]["id"]))
            .values(created_at=TrainingJob.created_at - timedelta(hours=1))
        )
        await async_db.commit()

        response = await api_client.get(JOBS)

        assert response.status_code == 200
        ids = [job["id"] for job in response.json()["data"]]
        assert ids == [created[newest]["id"], created[older]["id"]]

    async def test_list_can_be_filtered(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings, dataset: str
    ) -> None:
        other = await store(async_db, settings, name="other-set")
        done = await request_job(api_client, dataset)
        waiting = await request_job(api_client, other)
        await execute_pending(async_db, done["id"])

        by_status = await api_client.get(JOBS, params={"status": "succeeded"})
        by_dataset = await api_client.get(JOBS, params={"dataset_version_id": other})
        limited = await api_client.get(JOBS, params={"limit": 1})

        assert [job["id"] for job in by_status.json()["data"]] == [done["id"]]
        assert [job["id"] for job in by_dataset.json()["data"]] == [waiting["id"]]
        assert len(limited.json()["data"]) == 1

    @pytest.mark.parametrize(
        "params", [{"status": "done"}, {"limit": 0}, {"limit": 201}, {"dataset_version_id": "x"}]
    )
    async def test_invalid_query_is_rejected(
        self, api_client: AsyncClient, params: dict[str, Any]
    ) -> None:
        response = await api_client.get(JOBS, params=params)

        assert response.status_code == 422

    async def test_finished_job_points_to_its_model(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> None:
        job = await request_job(api_client, dataset)

        await execute_pending(async_db, job["id"])

        finished = await get_job(api_client, job["id"])
        assert finished["status"] == JobStatus.SUCCEEDED.value
        assert finished["stage"] is None
        assert finished["attempts"] == 1
        model = await api_client.get(f"/api/v1/models/{finished['model_id']}")
        assert model.status_code == 200
        assert model.json()["data"]["training_job_id"] == job["id"]

    async def test_failed_job_shows_where_it_stopped_and_why(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        small = await store(async_db, settings, make_samples(count=40))
        job = await request_job(api_client, small)

        await execute_pending(async_db, job["id"])

        failed = await get_job(api_client, job["id"])
        assert failed["status"] == JobStatus.FAILED.value
        assert failed["stage"] == "loading"
        assert "至少需要" in failed["error_message"]
        assert failed["model_id"] is None

    async def test_unknown_job_is_not_found(self, api_client: AsyncClient) -> None:
        response = await api_client.get(f"{JOBS}/{uuid.uuid4()}")

        assert response.status_code == 404

    async def test_malformed_id_is_rejected(self, api_client: AsyncClient) -> None:
        response = await api_client.get(f"{JOBS}/not-a-uuid")

        assert response.status_code == 422


# ---- 重試 ----
class TestRetry:
    async def failed_job(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> dict[str, Any]:
        job = await request_job(api_client, dataset)
        await execute_pending(async_db, job["id"], time_limit_seconds=0)
        return job

    async def test_failed_job_goes_back_to_the_queue(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        dataset: str,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        job = await self.failed_job(api_client, async_db, dataset)

        response = await api_client.post(f"{JOBS}/{job['id']}/retry", headers=ADMIN)

        assert response.status_code == 202
        retried = response.json()["data"]
        assert retried["status"] == JobStatus.PENDING.value
        assert retried["error_message"] is None
        assert retried["stage"] is None
        assert dispatched_jobs[-1] == (TRAIN_MODEL_TASK, job["id"])

    async def test_retried_job_can_finish(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> None:
        job = await self.failed_job(api_client, async_db, dataset)
        await api_client.post(f"{JOBS}/{job['id']}/retry", headers=ADMIN)

        await execute_pending(async_db, job["id"])

        finished = await get_job(api_client, job["id"])
        assert finished["status"] == JobStatus.SUCCEEDED.value
        assert finished["attempts"] == 2
        assert finished["model_id"] is not None

    async def test_retry_is_recorded_in_the_audit_log(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> None:
        job = await self.failed_job(api_client, async_db, dataset)

        await api_client.post(f"{JOBS}/{job['id']}/retry", headers=ADMIN)

        entry = (
            await async_db.scalars(
                select(AuditLog).where(AuditLog.action == training_api.RETRY_AUDIT_ACTION)
            )
        ).one()
        assert entry.target_id == job["id"]
        assert entry.detail == {"previous_status": "failed"}

    async def test_finished_job_cannot_be_retried(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> None:
        job = await request_job(api_client, dataset)
        await execute_pending(async_db, job["id"])

        response = await api_client.post(f"{JOBS}/{job['id']}/retry", headers=ADMIN)

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "TRAINING_ALREADY_SUCCEEDED"

    async def test_retry_requires_the_admin_key(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> None:
        job = await self.failed_job(api_client, async_db, dataset)

        response = await api_client.post(f"{JOBS}/{job['id']}/retry")

        assert response.status_code == 401
        assert (await get_job(api_client, job["id"]))["status"] == JobStatus.FAILED.value

    async def test_unknown_job_cannot_be_retried(self, api_client: AsyncClient) -> None:
        response = await api_client.post(f"{JOBS}/{uuid.uuid4()}/retry", headers=ADMIN)

        assert response.status_code == 404

    async def running_job(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> dict[str, Any]:
        job = await request_job(api_client, dataset)
        await async_db.execute(
            update(TrainingJob)
            .where(TrainingJob.id == uuid.UUID(job["id"]))
            .values(status=JobStatus.RUNNING.value, stage="training")
        )
        await async_db.commit()
        return job

    async def test_job_abandoned_by_a_stopped_worker_is_reopened(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> None:
        job = await self.running_job(api_client, async_db, dataset)

        response = await api_client.post(f"{JOBS}/{job['id']}/retry", headers=ADMIN)

        assert response.status_code == 202
        assert response.json()["data"]["status"] == JobStatus.PENDING.value
        entry = (
            await async_db.scalars(
                select(AuditLog).where(AuditLog.action == training_api.RETRY_AUDIT_ACTION)
            )
        ).one()
        assert entry.detail == {"previous_status": "running", "abandoned": True}

    async def test_job_that_is_really_running_is_left_running(
        self, api_client: AsyncClient, async_db: AsyncSession, dataset: str
    ) -> None:
        job = await self.running_job(api_client, async_db, dataset)

        with held_by_a_worker(job["id"]):
            response = await api_client.post(f"{JOBS}/{job['id']}/retry", headers=ADMIN)

        assert response.status_code == 202
        data = response.json()["data"]
        assert data["status"] == JobStatus.RUNNING.value
        assert data["stage"] == "training"


# ---- 可以選的設定 ----
class TestOptions:
    async def test_options_list_what_can_be_chosen(self, api_client: AsyncClient) -> None:
        response = await api_client.get("/api/v1/training/options")

        assert response.status_code == 200
        options = response.json()["data"]
        assert options["tasks"] == ["classification", "regression"]
        assert options["calibration_methods"] == ["none", "sigmoid", "isotonic"]
        assert options["class_weights"] == ["none", "balanced"]
        assert options["default_calibration"] == {
            "classification": "sigmoid",
            "regression": "none",
        }
        assert options["default_seed"] == 42
        assert options["minimum_samples"] == {"train": 50, "validation": 20, "test": 20}
        assert options["gates"] == {"min_test_samples": 200, "max_calibration_error": 0.1}

    async def test_each_algorithm_lists_its_tasks_and_parameters(
        self, api_client: AsyncClient
    ) -> None:
        response = await api_client.get("/api/v1/training/options")

        algorithms = {item["name"]: item for item in response.json()["data"]["algorithms"]}
        assert list(algorithms) == ["logistic_regression", "random_forest", "xgboost", "lightgbm"]
        assert algorithms["logistic_regression"]["tasks"] == ["classification"]
        assert algorithms["xgboost"]["tasks"] == ["classification", "regression"]
        depth = next(p for p in algorithms["xgboost"]["params"] if p["name"] == "max_depth")
        assert depth == {
            "name": "max_depth",
            "kind": "integer",
            "minimum": 1,
            "maximum": 16,
            "default": 3,
        }
        rate = next(p for p in algorithms["xgboost"]["params"] if p["name"] == "learning_rate")
        assert rate["kind"] == "number"
        assert algorithms["logistic_regression"]["is_available"] is True

    async def test_algorithm_whose_package_is_missing_is_marked_unavailable(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            training_api,
            "missing_package",
            lambda algorithm: "xgboost" if algorithm.value == "xgboost" else None,
        )

        response = await api_client.get("/api/v1/training/options")

        algorithms = {item["name"]: item for item in response.json()["data"]["algorithms"]}
        assert algorithms["xgboost"]["is_available"] is False
        assert "xgboost" in algorithms["xgboost"]["unavailable_reason"]
        assert algorithms["lightgbm"]["is_available"] is True
        assert algorithms["lightgbm"]["unavailable_reason"] is None


async def test_dataset_version_is_unchanged_by_training(
    api_client: AsyncClient, async_db: AsyncSession, dataset: str
) -> None:
    before = (await async_db.get_one(DatasetVersion, uuid.UUID(dataset))).content_checksum
    job = await request_job(api_client, dataset)

    await execute_pending(async_db, job["id"])

    version = await async_db.get_one(DatasetVersion, uuid.UUID(dataset))
    await async_db.refresh(version)
    assert version.content_checksum == before
    assert version.status == JobStatus.SUCCEEDED.value
