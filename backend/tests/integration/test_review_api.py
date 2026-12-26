"""Agent 審查 API 的整合測試：建立、重試、查詢，以及由回測引用。"""

import uuid
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.jobs import JobStatus
from app.models import AuditLog, ReviewSet
from app.services.backtest_run import run_backtest
from app.services.review_jobs import RUN_REVIEW_TASK
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.backtest_db import MAX_BARS, make_backtest_spec
from tests.fixtures.review_db import execute_review, store_bitcoin

pytestmark = pytest.mark.integration
ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
REVIEWS = "/api/v1/agents/review-sets"
BACKTESTS = "/api/v1/backtests"


def configure(api_client: AsyncClient, settings: Settings, **changes: Any) -> None:
    app = api_client._transport.app  # type: ignore[attr-defined]
    changed = settings.model_copy(update={"llm_provider": "offline", **changes})
    app.dependency_overrides[get_settings] = lambda: changed


def payload(**changes: Any) -> dict[str, Any]:
    return {"name": "r1", "spec": make_backtest_spec().to_dict(), "max_setups": 200, **changes}


@pytest_asyncio.fixture
async def market(api_client: AsyncClient, async_db: AsyncSession, settings: Settings) -> None:
    await async_db.run_sync(lambda session: store_bitcoin(session, settings))
    await async_db.commit()
    configure(api_client, settings)


async def create(api_client: AsyncClient, **changes: Any) -> dict[str, Any]:
    response = await api_client.post(REVIEWS, json=payload(**changes), headers=ADMIN)
    assert response.status_code == 202, response.text
    return response.json()["data"]


async def run(async_db: AsyncSession, review_id: str) -> None:
    await async_db.run_sync(
        lambda session: execute_review(session, session.get_one(ReviewSet, uuid.UUID(review_id)))
    )
    await async_db.commit()


@pytest_asyncio.fixture
async def finished(api_client: AsyncClient, async_db: AsyncSession, market: None) -> str:
    record = await create(api_client)
    await run(async_db, record["id"])
    return record["id"]


class TestRequest:
    async def test_creates_dispatches_and_audits(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        market: None,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        record = await create(api_client)

        assert record["status"] == JobStatus.PENDING.value
        assert record["is_simulated"] is True
        assert record["pipeline"] == "multi_agent"
        assert dispatched_jobs == [(RUN_REVIEW_TASK, record["id"])]
        entry = await async_db.scalar(
            select(AuditLog).where(AuditLog.action == "agents.review.request")
        )
        assert entry is not None and entry.target_id == record["id"]

    async def test_disabled_sources_are_recorded_once(
        self, api_client: AsyncClient, async_db: AsyncSession, market: None
    ) -> None:
        record = await create(api_client, disabled_sources=["memory", "memory"])
        assert record["disabled_sources"] == ["memory"]
        entry = await async_db.scalar(
            select(AuditLog).where(AuditLog.action == "agents.review.request")
        )
        assert entry is not None and entry.detail["disabled_sources"] == ["memory"]

    async def test_needs_the_admin_key(self, api_client: AsyncClient, market: None) -> None:
        response = await api_client.post(REVIEWS, json=payload())
        assert response.status_code == 401

    async def test_disabled_llm_is_a_conflict(self, api_client: AsyncClient) -> None:
        response = await api_client.post(REVIEWS, json=payload(), headers=ADMIN)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "LLM_NOT_CONFIGURED"

    @pytest.mark.parametrize(
        "changes",
        [
            {"max_setups": 10_000_000},
            {"max_total_tokens": 10**12},
            {"max_setups": 0},
            {"pipeline": "free_form"},
            {"disabled_sources": ["prices"]},
            {"spec": {}},
            {
                "spec": {
                    **make_backtest_spec().to_dict(),
                    "llm_reviews": [{"review_set_id": str(uuid.uuid4())}],
                }
            },
        ],
    )
    async def test_invalid_requests(
        self,
        api_client: AsyncClient,
        market: None,
        changes: dict[str, Any],
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        response = await api_client.post(REVIEWS, json=payload(**changes), headers=ADMIN)
        assert response.status_code == 422, response.text
        assert dispatched_jobs == []

    async def test_active_limit(
        self, api_client: AsyncClient, market: None, settings: Settings
    ) -> None:
        configure(api_client, settings, review_max_active_jobs=1)
        await create(api_client)
        response = await api_client.post(REVIEWS, json=payload(), headers=ADMIN)
        assert response.status_code == 429


class TestRetry:
    async def test_failed_review_is_dispatched_again(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        market: None,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        record = await create(api_client)
        stored = await async_db.get_one(ReviewSet, uuid.UUID(record["id"]))
        stored.status = JobStatus.FAILED.value
        await async_db.commit()

        response = await api_client.post(f"{REVIEWS}/{record['id']}/retry", headers=ADMIN)

        assert response.status_code == 202, response.text
        assert response.json()["data"]["status"] == JobStatus.PENDING.value
        assert dispatched_jobs == [(RUN_REVIEW_TASK, record["id"])] * 2

    async def test_finished_review_and_unknown_id(
        self, api_client: AsyncClient, finished: str
    ) -> None:
        done = await api_client.post(f"{REVIEWS}/{finished}/retry", headers=ADMIN)
        missing = await api_client.post(f"{REVIEWS}/{uuid.uuid4()}/retry", headers=ADMIN)
        assert (done.status_code, missing.status_code) == (409, 404)


class TestQueries:
    async def test_full_trace_can_be_read_back(
        self, api_client: AsyncClient, finished: str
    ) -> None:
        detail = (await api_client.get(f"{REVIEWS}/{finished}")).json()["data"]
        assert detail["reviewed_count"] == detail["setup_count"] > 0

        listed = (await api_client.get(REVIEWS, params={"status": "succeeded"})).json()["data"]
        assert [item["id"] for item in listed] == [finished]

        runs = await api_client.get(
            f"{REVIEWS}/{finished}/runs", params={"outcome": "approve", "limit": 1}
        )
        (first,) = runs.json()["data"]
        run_detail = (await api_client.get(f"/api/v1/agents/runs/{first['id']}")).json()["data"]
        assert run_detail["snapshot"]["as_of"] == run_detail["run_context"]["as_of"]
        assert [step["position"] for step in run_detail["steps"]] == list(range(8))
        assert run_detail["tool_calls"][0]["result"]["status"] == "ok"

    async def test_unknown_ids(self, api_client: AsyncClient, migrated_database: str) -> None:
        for path in (
            f"{REVIEWS}/{uuid.uuid4()}",
            f"{REVIEWS}/{uuid.uuid4()}/runs",
            f"/api/v1/agents/runs/{uuid.uuid4()}",
        ):
            assert (await api_client.get(path)).status_code == 404

    async def test_options(self, api_client: AsyncClient, settings: Settings) -> None:
        off = (await api_client.get("/api/v1/agents/options")).json()["data"]
        configure(api_client, settings)
        on = (await api_client.get("/api/v1/agents/options")).json()["data"]
        assert (off["is_enabled"], off["model"]) == (False, None)
        assert (on["is_enabled"], on["is_simulated"]) == (True, True)
        assert "key" not in str(on)


class TestBacktestWithReview:
    async def test_backtest_replays_the_review(
        self, api_client: AsyncClient, async_db: AsyncSession, finished: str
    ) -> None:
        spec = {**make_backtest_spec().to_dict(), "llm_reviews": [{"review_set_id": finished}]}
        response = await api_client.post(
            BACKTESTS, json={"name": "hybrid", "spec": spec}, headers=ADMIN
        )
        assert response.status_code == 202, response.text
        job_id = response.json()["data"]["id"]
        await async_db.run_sync(
            lambda session: run_backtest(session, uuid.UUID(job_id), max_bars=MAX_BARS)
        )
        await async_db.commit()

        detail = (await api_client.get(f"{BACKTESTS}/{job_id}")).json()["data"]

        modes = {item["decision_mode"]: item["review_set_id"] for item in detail["results"]}
        assert modes == {"RULE_BASED": None, "LLM_HYBRID": finished}

    async def test_unusable_reviews_are_rejected(
        self, api_client: AsyncClient, market: None
    ) -> None:
        pending = (await create(api_client))["id"]
        codes = []
        for review_id in (pending, str(uuid.uuid4())):
            spec = {**make_backtest_spec().to_dict(), "llm_reviews": [{"review_set_id": review_id}]}
            response = await api_client.post(
                BACKTESTS, json={"name": "hybrid", "spec": spec}, headers=ADMIN
            )
            assert response.status_code == 422
            codes.append(response.json()["error"]["code"])
        assert codes == ["REVIEW_SET_NOT_USABLE", "REVIEW_SET_NOT_FOUND"]
