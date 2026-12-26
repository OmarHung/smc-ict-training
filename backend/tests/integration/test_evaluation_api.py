"""LLM 評估與審查比較的 API。"""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.jobs import JobStatus
from app.models import AgentRun, AuditLog, LlmEvaluation, MemoryEpisode, ReviewSet
from app.modules.agents.types import EvidenceSource
from app.services.evaluation_jobs import RUN_EVALUATION_TASK
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.agents import ScriptedProvider
from tests.fixtures.backtest_db import make_backtest_spec
from tests.fixtures.evaluation import always, execute_evaluation
from tests.fixtures.memory import SCRIPTED
from tests.fixtures.review_db import execute_review, new_review, store_bitcoin

pytestmark = pytest.mark.integration
ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
EVALUATIONS = "/api/v1/agents/evaluations"
COMPARE = "/api/v1/agents/review-sets/compare"


def configure(api_client: AsyncClient, settings: Settings, **changes: Any) -> None:
    app = api_client._transport.app  # type: ignore[attr-defined]
    changed = settings.model_copy(update={"llm_provider": "offline", **changes})
    app.dependency_overrides[get_settings] = lambda: changed


async def create(api_client: AsyncClient, **changes: Any) -> Any:
    return await api_client.post(EVALUATIONS, json={"name": "e1", **changes}, headers=ADMIN)


class TestEvaluations:
    async def test_create_run_and_read(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        settings: Settings,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        configure(api_client, settings)
        response = await create(api_client, repeats=1)
        assert response.status_code == 202, response.text
        record = response.json()["data"]
        assert dispatched_jobs == [(RUN_EVALUATION_TASK, record["id"])]
        action = await async_db.scalar(
            select(AuditLog.action).where(AuditLog.target_id == record["id"])
        )
        assert action == "agents.evaluation.request"

        assert (await create(api_client)).status_code == 429
        await async_db.run_sync(
            lambda session: execute_evaluation(
                session, session.get_one(LlmEvaluation, uuid.UUID(record["id"]))
            )
        )
        await async_db.commit()

        listed = (await api_client.get(EVALUATIONS)).json()["data"]
        detail = (await api_client.get(f"{EVALUATIONS}/{record['id']}")).json()["data"]
        assert [item["id"] for item in listed] == [record["id"]]
        assert "results" not in listed[0]
        assert detail["summary"]["verdict"] == "failed" and len(detail["results"]) == 10
        retry = await api_client.post(f"{EVALUATIONS}/{record['id']}/retry", headers=ADMIN)
        assert retry.status_code == 409

    async def test_invalid_requests(
        self, api_client: AsyncClient, settings: Settings, migrated_database: str
    ) -> None:
        configure(api_client, settings, evaluation_max_total_tokens=1000)
        assert (await create(api_client, max_total_tokens=1001)).status_code == 422
        assert (await create(api_client, repeats=6)).status_code == 422
        assert (await create(api_client, unknown=1)).status_code == 422
        configure(api_client, settings, llm_provider="disabled")
        assert (await create(api_client)).status_code == 409
        missing = f"{EVALUATIONS}/{uuid.uuid4()}"
        assert (await api_client.get(missing)).status_code == 404
        assert (await api_client.post(f"{missing}/retry", headers=ADMIN)).status_code == 404
        assert (await api_client.post(EVALUATIONS, json={"name": "x"})).status_code == 401
        assert (await api_client.post(f"{missing}/retry")).status_code == 401

    async def test_retry_after_a_failure(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        settings: Settings,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        configure(api_client, settings)
        first = (await create(api_client)).json()["data"]["id"]
        record = await async_db.get(LlmEvaluation, uuid.UUID(first))
        assert record is not None
        await async_db.refresh(record)
        record.status = JobStatus.FAILED.value
        await async_db.commit()

        response = await api_client.post(f"{EVALUATIONS}/{first}/retry", headers=ADMIN)
        assert response.status_code == 202, response.text
        assert response.json()["data"]["status"] == JobStatus.PENDING.value
        assert dispatched_jobs == [(RUN_EVALUATION_TASK, first)] * 2


class TestCompare:
    @staticmethod
    async def reviews(async_db: AsyncSession, settings: Settings, **changes: Any) -> list[str]:
        """兩份「不是離線」的審查：全部照規則做，與全部不做（而且關掉記憶）。"""

        def prepare(session: Any) -> list[str]:
            store_bitcoin(session, settings)
            follow = new_review(session, identity=SCRIPTED)
            execute_review(session, follow, ScriptedProvider())
            decline = new_review(
                session, identity=SCRIPTED, disabled_sources=[EvidenceSource.MEMORY]
            )
            execute_review(session, decline, ScriptedProvider(edit=always("WAIT")))
            for record in (follow, decline):
                for name, value in changes.items():
                    setattr(record, name, value)
            session.commit()
            return [str(follow.id), str(decline.id)]

        found = await async_db.run_sync(prepare)
        await async_db.commit()
        return found

    async def test_quality_and_trading_are_separate(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        start = make_backtest_spec().start - timedelta(days=1)
        ids = await self.reviews(async_db, settings, knowledge_cutoff=start)

        response = await api_client.get(COMPARE, params={"ids": ids})
        assert response.status_code == 200, response.text
        data = response.json()["data"]

        assert data["differing_conditions"] == ["disabled_sources"]
        assert [item["usable_rate"] for item in data["quality"]] == [1.0, 1.0]
        assert data["quality"][0]["analysed_count"] > 0
        assert data["quality"][0]["tool_failure_rate"] == 0.0
        trading = data["trading"]["after_cutoff"]
        expected = list(
            await async_db.scalars(
                select(MemoryEpisode.net_r)
                .join(AgentRun, AgentRun.id == MemoryEpisode.agent_run_id)
                .where(
                    AgentRun.review_set_id == uuid.UUID(ids[0]), MemoryEpisode.net_r.is_not(None)
                )
            )
        )
        assert trading["setup_count"] == len(expected)
        assert trading["take_all"]["mean"] == pytest.approx(sum(expected) / len(expected))
        declined = trading["reviews"][1]
        assert (declined["approved_count"], declined["vs_take_none"]["mean"]) == (0, 0)
        assert declined["vs_take_all"]["mean"] == pytest.approx(-trading["take_all"]["mean"])
        assert declined["vs_first"]["conclusion"] != "not_evidence"
        assert data["trading"]["all"]["reviews"][1]["vs_first"]["conclusion"] == "not_evidence"

    async def test_without_a_cutoff_there_is_no_conclusion(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        ids = await self.reviews(async_db, settings)
        data = (await api_client.get(COMPARE, params={"ids": ids})).json()["data"]
        assert data["trading"]["after_cutoff"] is None
        assert any("知識截止日" in note for note in data["notes"])

    async def test_simulated_reviews_are_never_evidence(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        start = make_backtest_spec().start - timedelta(days=1)
        ids = await self.reviews(async_db, settings, knowledge_cutoff=start, is_simulated=True)
        data = (await api_client.get(COMPARE, params={"ids": ids})).json()["data"]
        found = data["trading"]["after_cutoff"]["reviews"][1]["vs_first"]
        assert found["conclusion"] == "not_evidence"
        assert any("離線 provider" in note for note in data["notes"])

    async def test_disabling_knowledge_counts_as_one_difference(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        ids = await self.reviews(async_db, settings)
        record = await async_db.get(ReviewSet, uuid.UUID(ids[1]))
        assert record is not None
        await async_db.refresh(record)
        record.disabled_sources, record.knowledge_digest = ["knowledge"], "f" * 64
        await async_db.commit()

        data = (await api_client.get(COMPARE, params={"ids": ids})).json()["data"]
        assert data["differing_conditions"] == ["disabled_sources"]
        assert not any("不只一項" in note for note in data["notes"])
        assert any("開著記憶" in note for note in data["notes"])

    async def test_incomparable_reviews_are_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        ids = await self.reviews(async_db, settings)

        async def ask(*wanted: str) -> Any:
            return await api_client.get(COMPARE, params={"ids": list(wanted)})

        async def change(name: str, value: Any) -> None:
            record = await async_db.get(ReviewSet, uuid.UUID(ids[1]))
            assert record is not None
            await async_db.refresh(record)
            setattr(record, name, value)
            await async_db.commit()

        assert (await ask(ids[0])).status_code == 422
        assert (await ask(ids[0], ids[0])).status_code == 409
        assert (await ask(ids[0], str(uuid.uuid4()))).status_code == 404
        await change("source_data_version", "x")
        assert "行情資料" in (await ask(*ids)).json()["error"]["message"]
        await change("spec_fingerprint", "x")
        assert "回測設定" in (await ask(*ids)).json()["error"]["message"]
        await change("status", JobStatus.FAILED.value)
        assert "已經完成" in (await ask(*ids)).json()["error"]["message"]
