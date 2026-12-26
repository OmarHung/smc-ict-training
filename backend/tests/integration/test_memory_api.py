"""交易記憶 API：案例、檢索、反思與人工審核。"""

import uuid
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.jobs import JobStatus
from app.models import AuditLog, MemoryReflection
from app.services.reflection_jobs import RUN_REFLECTION_TASK
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.memory import episodes_of, execute_reflection
from tests.fixtures.review_db import execute_review, new_review, store_bitcoin

pytestmark = pytest.mark.integration
ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
MEMORY = "/api/v1/memory"


def configure(api_client: AsyncClient, settings: Settings, **changes: Any) -> None:
    app = api_client._transport.app  # type: ignore[attr-defined]
    changed = settings.model_copy(update={"llm_provider": "offline", **changes})
    app.dependency_overrides[get_settings] = lambda: changed


@pytest_asyncio.fixture
async def cases(api_client: AsyncClient, async_db: AsyncSession, settings: Settings) -> list[str]:
    def prepare(session: Any) -> list[str]:
        store_bitcoin(session, settings)
        execute_review(session, new_review(session))
        return [str(item.id) for item in episodes_of(session)]

    found = await async_db.run_sync(prepare)
    await async_db.commit()
    configure(api_client, settings)
    return found


async def request(api_client: AsyncClient, case: str, **payload: Any) -> Any:
    return await api_client.post(
        f"{MEMORY}/episodes/{case}/reflections", json=payload, headers=ADMIN
    )


@pytest_asyncio.fixture
async def draft(api_client: AsyncClient, async_db: AsyncSession, cases: list[str]) -> str:
    reflection_id = (await request(api_client, cases[0])).json()["data"]["id"]
    await async_db.run_sync(
        lambda session: execute_reflection(
            session, session.get_one(MemoryReflection, uuid.UUID(reflection_id))
        )
    )
    await async_db.commit()
    return reflection_id


async def change(api_client: AsyncClient, reflection_id: str, action: str, **body: Any) -> Any:
    options = {} if action == "revoke" else {"json": body}
    return await api_client.post(
        f"{MEMORY}/reflections/{reflection_id}/{action}", headers=ADMIN, **options
    )


class TestEpisodes:
    async def test_list_detail_and_filters(self, api_client: AsyncClient, cases: list[str]) -> None:
        listed = (await api_client.get(f"{MEMORY}/episodes", params={"limit": 200})).json()["data"]
        assert {item["id"] for item in listed} == set(cases)
        times = [item["decision_at"] for item in listed]
        assert times == sorted(times, reverse=True)

        paper = await api_client.get(f"{MEMORY}/episodes", params={"origin": "paper"})
        other = await api_client.get(f"{MEMORY}/episodes", params={"definition": "nothing"})
        assert paper.json()["data"] == other.json()["data"] == []

        detail = (await api_client.get(f"{MEMORY}/episodes/{cases[0]}")).json()["data"]
        assert detail["original"]["setup"]["setup_id"] == detail["setup_id"]
        assert detail["reflections"] == []

    async def test_search_is_what_agents_see(
        self, api_client: AsyncClient, cases: list[str]
    ) -> None:
        params: dict[str, Any] = {"q": "sweep", "top_k": 2}
        hidden = (await api_client.get(f"{MEMORY}/search", params=params)).json()["data"]
        params["include_simulated"] = True
        shown = (await api_client.get(f"{MEMORY}/search", params=params)).json()["data"]
        params["as_of"] = "2020-01-01T00:00:00Z"
        early = (await api_client.get(f"{MEMORY}/search", params=params)).json()["data"]

        assert hidden["episodes"] == early["episodes"] == []
        assert len(shown["episodes"]) == 2
        assert shown["summary"]["matched_count"] == len(cases)

    async def test_unknown_ids(self, api_client: AsyncClient, cases: list[str]) -> None:
        for path in ("episodes", "reflections"):
            assert (await api_client.get(f"{MEMORY}/{path}/{uuid.uuid4()}")).status_code == 404
        assert (await request(api_client, str(uuid.uuid4()))).status_code == 404
        for action in ("approve", "reject", "revoke", "retry"):
            assert (await change(api_client, str(uuid.uuid4()), action)).status_code == 404


class TestReflection:
    async def test_creates_dispatches_and_audits(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        cases: list[str],
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        response = await request(api_client, cases[0])

        assert response.status_code == 202, response.text
        record = response.json()["data"]
        assert (record["status"], record["review_status"]) == ("pending", None)
        assert dispatched_jobs == [(RUN_REFLECTION_TASK, record["id"])]
        entry = await async_db.scalar(
            select(AuditLog).where(AuditLog.action == "memory.reflection.request")
        )
        assert entry is not None and entry.target_id == record["id"]
        again = await request(api_client, cases[0])
        assert (again.status_code, again.json()["error"]["code"]) == (409, "REFLECTION_CONFLICT")

    async def test_every_write_needs_the_admin_key(
        self, api_client: AsyncClient, cases: list[str]
    ) -> None:
        paths = [f"episodes/{cases[0]}/reflections"] + [
            f"reflections/{uuid.uuid4()}/{action}"
            for action in ("approve", "reject", "revoke", "retry")
        ]
        for path in paths:
            assert (await api_client.post(f"{MEMORY}/{path}", json={})).status_code == 401

    async def test_limits_and_disabled_llm(
        self, api_client: AsyncClient, cases: list[str], settings: Settings
    ) -> None:
        for tokens in (0, settings.reflection_max_total_tokens + 1):
            response = await request(api_client, cases[0], max_total_tokens=tokens)
            assert response.status_code == 422
        configure(api_client, settings, reflection_max_active_jobs=1)
        await request(api_client, cases[0])
        assert (await request(api_client, cases[1])).status_code == 429
        configure(api_client, settings, llm_provider="disabled")
        response = await request(api_client, cases[1])
        assert response.json()["error"]["code"] == "LLM_NOT_CONFIGURED"

    async def test_retry(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        cases: list[str],
        settings: Settings,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        first = (await request(api_client, cases[0])).json()["data"]["id"]
        stored = await async_db.get_one(MemoryReflection, uuid.UUID(first))
        stored.status = JobStatus.FAILED.value
        await async_db.commit()

        response = await change(api_client, first, "retry")
        assert response.status_code == 202, response.text
        assert response.json()["data"]["status"] == "pending"
        assert dispatched_jobs == [(RUN_REFLECTION_TASK, first)] * 2

        await async_db.refresh(stored)
        stored.status = JobStatus.FAILED.value
        await async_db.commit()
        another = await request(api_client, cases[0])  # 同一個案例另外開了一份
        assert another.status_code == 202
        assert (await change(api_client, first, "retry")).status_code == 409


class TestHumanReview:
    async def test_approve_makes_it_searchable_and_revoke_hides_it(
        self, api_client: AsyncClient, async_db: AsyncSession, draft: str
    ) -> None:
        async def reflections() -> list[Any]:
            params: dict[str, Any] = {"q": "同意", "include_simulated": True, "top_k": 20}
            found = (await api_client.get(f"{MEMORY}/search", params=params)).json()["data"]
            return [item for case in found["episodes"] for item in case["reflections"]]

        assert await reflections() == []
        approved = await change(api_client, draft, "approve", note="同意")
        assert approved.status_code == 200, approved.text
        assert approved.json()["data"]["review_status"] == "approved"
        (visible,) = await reflections()
        assert visible["reflection_id"] == f"reflection-{draft}" and "同意" in visible["text"]

        revoked = (await change(api_client, draft, "revoke")).json()["data"]
        assert revoked["review_status"] == "revoked" and revoked["reviewed_at"]
        assert await reflections() == []
        actions = set(await async_db.scalars(select(AuditLog.action)))
        assert {"memory.reflection.approve", "memory.reflection.revoke"} <= actions

    async def test_rejected_is_final(self, api_client: AsyncClient, draft: str) -> None:
        assert (await change(api_client, draft, "revoke")).status_code == 409
        assert (await change(api_client, draft, "reject")).status_code == 200
        for action in ("approve", "reject", "revoke", "retry"):
            assert (await change(api_client, draft, action)).status_code == 409

    async def test_unfinished_cannot_be_approved(
        self, api_client: AsyncClient, cases: list[str]
    ) -> None:
        pending = (await request(api_client, cases[0])).json()["data"]["id"]
        assert (await change(api_client, pending, "approve")).status_code == 409

    async def test_list_and_detail(self, api_client: AsyncClient, draft: str) -> None:
        params = {"review_status": "draft"}
        (listed,) = (await api_client.get(f"{MEMORY}/reflections", params=params)).json()["data"]
        detail = (await api_client.get(f"{MEMORY}/reflections/{draft}")).json()["data"]
        by_case = await api_client.get(
            f"{MEMORY}/reflections", params={"episode_id": listed["episode_id"]}
        )
        assert listed["id"] == detail["id"] == by_case.json()["data"][0]["id"] == draft
        assert detail["report"]["role"] == "reflection" and detail["tool_calls"]
        assert "report" not in listed
