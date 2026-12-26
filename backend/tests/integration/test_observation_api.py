"""旁觀模擬交易的 API 與 Celery 工作。"""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models import AuditLog, ReviewSet
from app.services.observations import OBSERVE_ALL_TASK
from app.workers import celery_app as celery_module
from app.workers import observation_tasks
from app.workers.celery_app import celery_app
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.observation import DECISIVE, new_observation
from tests.fixtures.paper_db import seed_market, start_session, tick
from tests.fixtures.review_db import runs_of

pytestmark = pytest.mark.integration
ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
OBSERVATIONS = "/api/v1/agents/observations"


def configure(api_client: AsyncClient, settings: Settings, **changes: Any) -> None:
    app = api_client._transport.app  # type: ignore[attr-defined]
    changed = settings.model_copy(update={"llm_provider": "offline", **changes})
    app.dependency_overrides[get_settings] = lambda: changed


async def new_account(db: AsyncSession, settings: Settings) -> str:
    def seed(session: Session) -> str:
        seed_market(session, settings)
        return str(start_session(session).id)

    return await db.run_sync(seed)


async def create(api_client: AsyncClient, account_id: str, **changes: Any) -> Any:
    payload = {"account_id": account_id, "name": "o1", **changes}
    return await api_client.post(OBSERVATIONS, json=payload, headers=ADMIN)


class TestApi:
    async def test_create_read_stop(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        configure(api_client, settings)
        account_id = await new_account(async_db, settings)

        response = await create(api_client, account_id)

        assert response.status_code == 201, response.text
        record = response.json()["data"]
        assert (record["status"], record["account_id"]) == ("observing", account_id)
        assert (record["pipeline"], record["max_total_tokens"]) == ("single_agent", 3_000_000)
        assert (await create(api_client, account_id)).json()["error"]["code"] == (
            "OBSERVATION_CONFLICT"
        )

        url = f"{OBSERVATIONS}/{record['id']}"
        listed = (await api_client.get(OBSERVATIONS)).json()["data"]
        detail = (await api_client.get(url)).json()["data"]
        assert [item["id"] for item in listed] == [record["id"]]
        assert (detail["trading"], detail["missed_count"]) == (None, 0) and detail["notes"]

        # 一般審查的操作不適用
        retry = await api_client.post(
            f"/api/v1/agents/review-sets/{record['id']}/retry", headers=ADMIN
        )
        assert retry.json()["error"]["code"] == "REVIEW_IS_OBSERVATION"

        assert (await api_client.post(f"{url}/resume", headers=ADMIN)).status_code == 409
        stopped = await api_client.post(f"{url}/stop", headers=ADMIN)
        assert stopped.json()["data"]["status"] == "stopped"
        actions = await async_db.scalars(
            select(AuditLog.action).where(AuditLog.target_id == record["id"])
        )
        assert set(actions) == {"agents.observation.request", "agents.observation.stop"}

    async def test_resume_a_failed_observation(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        configure(api_client, settings)
        record = (await create(api_client, await new_account(async_db, settings))).json()["data"]
        stored = await async_db.get_one(ReviewSet, uuid.UUID(record["id"]))
        stored.status, stored.error_message = "failed", "壞了"
        await async_db.commit()

        response = await api_client.post(f"{OBSERVATIONS}/{record['id']}/resume", headers=ADMIN)

        assert response.json()["data"]["status"] == "observing"
        assert response.json()["data"]["error_message"] is None

    async def test_invalid_requests(
        self, api_client: AsyncClient, settings: Settings, migrated_database: str
    ) -> None:
        missing = str(uuid.uuid4())
        assert (await create(api_client, missing)).json()["error"]["code"] == "LLM_NOT_CONFIGURED"
        configure(api_client, settings, review_max_total_tokens=10, review_max_setups=5)
        assert (await create(api_client, missing)).status_code == 422
        small = {"max_total_tokens": 10, "max_setups": 5}
        assert (await create(api_client, missing, **{**small, "max_setups": 6})).status_code == 422
        assert (await create(api_client, missing, unknown=1)).status_code == 422
        assert (await create(api_client, missing, **small)).status_code == 404
        assert (await api_client.get(f"{OBSERVATIONS}/{missing}")).status_code == 404
        for path in ("stop", "resume"):
            url = f"{OBSERVATIONS}/{missing}/{path}"
            assert (await api_client.post(url, headers=ADMIN)).status_code == 404
            assert (await api_client.post(url)).status_code == 401
        payload = {"account_id": missing, "name": "x"}
        assert (await api_client.post(OBSERVATIONS, json=payload)).status_code == 401


class TestTask:
    def test_schedule_uses_the_registered_task(self, settings: Settings) -> None:
        assert celery_module.OBSERVE_ALL_TASK == OBSERVE_ALL_TASK
        assert celery_app.tasks[OBSERVE_ALL_TASK].time_limit
        entry = celery_app.conf.beat_schedule["observe-paper-trading"]
        assert entry["schedule"] == settings.observation_interval_seconds
        assert entry["options"]["expires"] == settings.observation_interval_seconds

    def test_task_checks_every_observation(
        self, db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(observation_tasks, "get_session_factory", lambda: lambda: db_session)
        changed = settings.model_copy(update={"llm_provider": "offline"})
        monkeypatch.setattr(observation_tasks, "get_settings", lambda: changed)
        assert observation_tasks.observe_all_task() == {"results": {}}

        _, feed = seed_market(db_session, settings)
        account = start_session(db_session)
        tick(db_session, account, feed, DECISIVE)
        record_id = new_observation(db_session, account, since=DECISIVE).id

        # 現在的時間遠在行情之後：Setup 早就到期，只會記成錯過
        assert observation_tasks.observe_all_task() == {"results": {str(record_id): "judged"}}
        assert len(runs_of(db_session, db_session.get_one(ReviewSet, record_id))) == 1

    def test_task_builds_the_configured_provider_only_when_needed(
        self, db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(observation_tasks, "get_session_factory", lambda: lambda: db_session)
        monkeypatch.setattr(observation_tasks, "get_settings", lambda: settings)

        def capture(session: Session, observation_id: uuid.UUID, **options: Any) -> str:
            with pytest.raises(Exception, match="LLM"):
                options["provider_for"]()
            return "error"

        monkeypatch.setattr(observation_tasks, "observe", capture)
        seed_market(db_session, settings)
        record_id = new_observation(db_session, start_session(db_session)).id
        assert observation_tasks.observe_all_task() == {"results": {str(record_id): "error"}}
