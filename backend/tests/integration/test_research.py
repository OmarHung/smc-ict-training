"""策略研究的登記、執行與開封：不能改、不能重複、封存資料只能打開一次。"""

import uuid
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.jobs import JobStatus
from app.core.timeframes import Timeframe
from app.models import AuditLog, ResearchExperiment, ResearchHoldoutRun
from app.modules.research.catalog import DEVELOPMENT, HOLDOUT, POLICY
from app.services import research_jobs, research_run
from app.services.research_jobs import (
    RUN_EXPERIMENT_TASK,
    RUN_HOLDOUT_TASK,
    ResearchJobError,
    fail_interrupted_research,
)
from app.services.research_run import run_experiment, run_holdout
from app.workers import research_tasks
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.research import BASE, WEAK, coin, strong_bodies_work, synthetic

pytestmark = pytest.mark.integration
ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
ROOT = "/api/v1/research"
EXPERIMENTS = f"{ROOT}/experiments"
NOWHERE = Path("/nonexistent")


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """不讀檔案，改用合成的觀察；回傳每次讀的是哪一份資料。"""
    read: list[str] = []

    def observations(data_dir: Path, window: Any, *_: Any) -> Any:
        read.append(window.key)
        return synthetic(strong_bodies_work)

    monkeypatch.setattr(research_run, "_observations", observations)
    return read


async def register(api_client: AsyncClient, **changes: Any) -> Any:
    return await api_client.post(EXPERIMENTS, json={**BASE, **changes}, headers=ADMIN)


async def execute(db: AsyncSession, run: Any, job_id: str) -> Any:
    record = await db.run_sync(lambda session: run(session, uuid.UUID(job_id), data_dir=NOWHERE))
    await db.commit()
    return record


async def finished(api_client: AsyncClient, db: AsyncSession, **changes: Any) -> str:
    response = await register(api_client, **changes)
    assert response.status_code == 202, response.text
    job_id = str(response.json()["data"]["id"])
    await execute(db, run_experiment, job_id)
    return job_id


async def send(api_client: AsyncClient, *ids: str, **changes: Any) -> Any:
    body = {"experiment_ids": list(ids), "confirm": True, **changes}
    return await api_client.post(f"{ROOT}/holdout", json=body, headers=ADMIN)


class TestExperiments:
    async def test_register_run_and_read(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        dispatched_jobs: list[tuple[str, str]],
        windows: list[str],
    ) -> None:
        job_id = await finished(api_client, async_db)
        assert dispatched_jobs == [(RUN_EXPERIMENT_TASK, job_id)]
        assert windows == [DEVELOPMENT.key]  # 實驗只讀開發資料
        detail = (await api_client.get(f"{EXPERIMENTS}/{job_id}")).json()["data"]
        assert detail["variants"] == [WEAK, []] and detail["candidate_count"] == 2
        assert [item["verdict"] for item in detail["results"]] == ["candidate", "candidate"]
        assert detail["plan"]["policy"]["max_trials"] == POLICY.max_trials
        assert [row["id"] for row in (await api_client.get(EXPERIMENTS)).json()["data"]] == [job_id]
        catalog = (await api_client.get(f"{ROOT}/catalog")).json()["data"]
        assert catalog["used_trials"] == 54 + 2 and catalog["is_holdout_used"] is False
        action = select(AuditLog.action).where(AuditLog.target_id == job_id)
        assert await async_db.scalar(action) == "research.experiment.register"
        retry = await api_client.post(f"{EXPERIMENTS}/{job_id}/retry", headers=ADMIN)
        assert retry.status_code == 409

    async def test_the_same_content_cannot_be_registered_twice(
        self, api_client: AsyncClient
    ) -> None:
        assert (await register(api_client)).status_code == 202
        again = await register(api_client, name="renamed", variants=[[], WEAK])
        assert again.json()["error"]["code"] == "EXPERIMENT_ALREADY_REGISTERED"

    async def test_the_number_of_trials_is_limited(
        self, api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert (await register(api_client)).status_code == 202
        monkeypatch.setattr(research_jobs, "used_trials", lambda _: POLICY.max_trials - 1)
        refused = await register(api_client, timeframe="1H")
        assert refused.json()["error"]["code"] == "TRIAL_BUDGET_EXCEEDED"
        assert "只剩 1 組" in refused.json()["error"]["message"]

    async def test_needs_the_admin_key_and_known_ids(self, api_client: AsyncClient) -> None:
        missing = f"{EXPERIMENTS}/{uuid.uuid4()}"
        assert (await api_client.post(EXPERIMENTS, json=BASE)).status_code == 401
        assert (await api_client.post(f"{ROOT}/holdout", json={})).status_code == 401
        assert (await api_client.get(missing)).status_code == 404
        assert (await api_client.post(f"{missing}/retry", headers=ADMIN)).status_code == 404
        retry = await api_client.post(f"{ROOT}/holdout/retry", headers=ADMIN)
        assert retry.status_code == 404

    async def test_a_failed_run_can_be_retried_without_a_new_trial(
        self, api_client: AsyncClient, async_db: AsyncSession
    ) -> None:
        job_id = (await register(api_client)).json()["data"]["id"]
        with pytest.raises(ResearchJobError, match="找不到研究資料"):
            await execute(async_db, run_experiment, job_id)
        retried = await api_client.post(f"{EXPERIMENTS}/{job_id}/retry", headers=ADMIN)
        assert retried.json()["data"]["status"] == "pending"
        catalog = (await api_client.get(f"{ROOT}/catalog")).json()["data"]
        assert catalog["used_trials"] == 54 + 2

    async def test_a_changed_plan_is_not_run(
        self, api_client: AsyncClient, async_db: AsyncSession, windows: list[str]
    ) -> None:
        job_id = (await register(api_client)).json()["data"]["id"]
        record = await async_db.get_one(ResearchExperiment, uuid.UUID(job_id))
        record.plan = {**record.plan, "rule_version": "0"}
        await async_db.commit()
        with pytest.raises(ResearchJobError, match="登記之後改變了"):
            await execute(async_db, run_experiment, job_id)
        assert windows == []


class TestHoldout:
    async def test_opens_once_with_the_candidates_frozen(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        dispatched_jobs: list[tuple[str, str]],
        windows: list[str],
    ) -> None:
        assert (await api_client.get(f"{ROOT}/holdout")).json()["data"] is None
        first = await finished(api_client, async_db)
        second = await finished(api_client, async_db, timeframe="1H", variants=[WEAK])
        assert HOLDOUT.key not in windows

        opened = await send(api_client, first, second, first)
        assert opened.status_code == 202, opened.text
        run = opened.json()["data"]
        assert [item["timeframe"] for item in run["candidates"]] == ["4H", "4H", "1H"]
        assert dispatched_jobs[-1] == (RUN_HOLDOUT_TASK, run["id"])
        await execute(async_db, run_holdout, run["id"])
        assert windows.count(HOLDOUT.key) == 2  # 同一種型態與時間框架只算一次

        stored = (await api_client.get(f"{ROOT}/holdout")).json()["data"]
        assert [item["verdict"] for item in stored["results"]] == ["supported"] * 3
        again = await send(api_client, first)
        assert again.json()["error"]["code"] == "HOLDOUT_ALREADY_USED"
        retry = await api_client.post(f"{ROOT}/holdout/retry", headers=ADMIN)
        assert retry.json()["error"]["code"] == "RESEARCH_ALREADY_SUCCEEDED"
        catalog = (await api_client.get(f"{ROOT}/catalog")).json()["data"]
        assert catalog["is_holdout_used"] is True

    async def test_only_finished_experiments_with_candidates_can_be_sent(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        monkeypatch: pytest.MonkeyPatch,
        windows: list[str],
    ) -> None:
        good = await finished(api_client, async_db)
        waiting = (await register(api_client, timeframe="1D")).json()["data"]["id"]
        monkeypatch.setattr(research_run, "_observations", lambda *_: synthetic(coin))
        useless = await finished(api_client, async_db, timeframe="1H")
        for ids, message in (
            ([waiting], "還沒有完成"),
            ([good, useless], "沒有通過的條件"),
            ([str(uuid.uuid4())], "找不到實驗"),
        ):
            assert message in (await send(api_client, *ids)).json()["error"]["message"]
        assert (await send(api_client, good, confirm=False)).status_code == 422
        record = await async_db.get_one(ResearchExperiment, uuid.UUID(good))
        record.plan = {**record.plan, "catalog_version": "0"}
        await async_db.commit()
        assert "舊版" in (await send(api_client, good)).json()["error"]["message"]
        assert await async_db.scalar(select(ResearchHoldoutRun.id)) is None

    async def test_a_failed_examination_keeps_its_candidates(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        monkeypatch: pytest.MonkeyPatch,
        windows: list[str],
    ) -> None:
        good = await finished(api_client, async_db)
        run = (await send(api_client, good)).json()["data"]
        monkeypatch.undo()
        with pytest.raises(ResearchJobError, match="找不到研究資料"):
            await execute(async_db, run_holdout, run["id"])
        retried = (await api_client.post(f"{ROOT}/holdout/retry", headers=ADMIN)).json()["data"]
        assert retried["status"] == "pending" and retried["candidates"] == run["candidates"]


class TestTasks:
    @pytest.fixture(autouse=True)
    def task_uses_the_test_transaction(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session
    ) -> None:
        monkeypatch.setattr(research_tasks, "get_session_factory", lambda: lambda: db_session)
        monkeypatch.setattr(db_session, "close", lambda: None)

    @staticmethod
    def new(session: Session) -> str:
        record = research_jobs.register_experiment(
            session,
            name="x",
            hypothesis="測試用的假設",
            pattern="displacement",
            timeframe=Timeframe.H4,
            variants=[()],
            requested_by="test",
        )
        session.commit()
        return str(record.id)

    def test_runs_and_reports_failures(
        self, db_session: Session, monkeypatch: pytest.MonkeyPatch, windows: list[str]
    ) -> None:
        job_id = self.new(db_session)
        assert research_tasks.run_experiment_task(job_id)["status"] == "succeeded"

        def too_slow(*_: Any) -> None:
            raise research_tasks.SoftTimeLimitExceeded

        monkeypatch.setattr(research_run, "_observations", too_slow)
        record = db_session.get_one(ResearchExperiment, uuid.UUID(job_id))
        record.status = JobStatus.PENDING.value
        db_session.commit()
        result = research_tasks.run_experiment_task(job_id)
        assert result["status"] == "failed" and "時間上限" in result["error"]

    def test_duplicate_delivery_is_skipped(self, db_session: Session) -> None:
        job_id = self.new(db_session)
        with held_by_a_worker(job_id):
            assert research_tasks.run_experiment_task(job_id)["status"] == "skipped"

    def test_worker_start_marks_interrupted(self, db_session: Session) -> None:
        job_id = self.new(db_session)
        db_session.get_one(ResearchExperiment, uuid.UUID(job_id)).status = JobStatus.RUNNING.value
        db_session.commit()
        research_tasks.recover_interrupted_research()
        record = db_session.get_one(ResearchExperiment, uuid.UUID(job_id))
        assert record.status == "failed" and "中斷" in (record.error_message or "")
        assert fail_interrupted_research(db_session) == []

    def test_recovery_survives_a_database_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fails(*_: Any) -> None:
            raise RuntimeError

        monkeypatch.setattr(research_tasks, "fail_interrupted_research", fails)
        research_tasks.recover_interrupted_research()
        monkeypatch.setattr(research_tasks, "get_session_factory", fails)
        research_tasks.recover_interrupted_research()
