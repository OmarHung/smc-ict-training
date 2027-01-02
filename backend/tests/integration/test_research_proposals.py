"""研究草案：本機模型提出、程式檢查、人工登記；登記之後不會執行。"""

import json
import uuid
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.adapters.llm.offline import OfflineProvider
from app.core.config import Settings, get_settings
from app.core.jobs import JobStatus
from app.models import AuditLog, ResearchExperiment, ResearchProposal
from app.modules.llm.provider import LLMError
from app.modules.llm.types import LLMRequest, LLMResponse
from app.services import research_proposals
from app.services.research_proposals import RUN_PROPOSAL_TASK, ProposalError, run_proposal
from app.services.review_jobs import provider_identity
from app.workers import research_proposal_tasks as tasks
from tests.conftest import TEST_ADMIN_KEY
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.research import BASE

pytestmark = pytest.mark.integration
ADMIN = {"X-API-Key": TEST_ADMIN_KEY}
ROOT = "/api/v1/research"
PROPOSALS = f"{ROOT}/proposals"


class Edited(OfflineProvider):
    """離線 provider 的草案，換掉其中幾個欄位；也可以直接失敗。"""

    def __init__(self, error: Exception | None = None, **changes: Any) -> None:
        self.error, self.changes = error, changes
        self.openings: list[str] = []

    def generate(self, request: LLMRequest, *, timeout_seconds: float) -> LLMResponse:
        self.openings.append(request.turns[0].text)  # type: ignore[union-attr]
        if self.error is not None:
            raise self.error
        response = super().generate(request, timeout_seconds=timeout_seconds)
        content = {**json.loads(response.turn.text), **self.changes}
        turn = type(response.turn)(json.dumps(content))
        return LLMResponse(response.stop, turn, response.model)


def use(api_client: AsyncClient, settings: Settings, provider: str) -> None:
    changed = settings.model_copy(update={"llm_provider": provider})
    api_client._transport.app.dependency_overrides[get_settings] = lambda: changed  # type: ignore[attr-defined]


@pytest.fixture(autouse=True)
def offline(api_client: AsyncClient, settings: Settings) -> None:
    use(api_client, settings, "offline")


async def ask(api_client: AsyncClient, **body: Any) -> Any:
    return await api_client.post(PROPOSALS, json=body, headers=ADMIN)


async def execute(db: AsyncSession, job_id: str, provider: Any = None) -> ResearchProposal:
    record = await db.run_sync(
        lambda session: run_proposal(
            session, uuid.UUID(job_id), provider=provider or OfflineProvider()
        )
    )
    await db.commit()
    return record


async def written(
    api_client: AsyncClient, db: AsyncSession, provider: Any = None, **body: Any
) -> str:
    response = await ask(api_client, **body)
    assert response.status_code == 202, response.text
    job_id = str(response.json()["data"]["id"])
    await execute(db, job_id, provider)
    return job_id


async def decide(api_client: AsyncClient, job_id: str, action: str, **body: Any) -> Any:
    return await api_client.post(f"{PROPOSALS}/{job_id}/{action}", json=body, headers=ADMIN)


class TestLifecycle:
    async def test_registering_fixes_the_content_and_runs_nothing(
        self,
        api_client: AsyncClient,
        async_db: AsyncSession,
        dispatched_jobs: list[tuple[str, str]],
    ) -> None:
        job_id = await written(api_client, async_db, focus="區間位置")
        detail = (await api_client.get(f"{PROPOSALS}/{job_id}")).json()["data"]
        assert detail["review_status"] == "draft" and detail["problems"] == []
        assert detail["is_simulated"] is True and len(detail["transcript"]) == 2

        done = (await decide(api_client, job_id, "register", note="可以")).json()["data"]
        assert done["review_status"] == "registered" and done["reviewed_by"]
        assert len(done["registration"]["digest"]) == 64
        assert dispatched_jobs == [(RUN_PROPOSAL_TASK, job_id)]  # 登記沒有派送任何工作
        count = select(func.count()).select_from(ResearchExperiment)
        assert await async_db.scalar(count) == 0
        catalog = (await api_client.get(f"{ROOT}/catalog")).json()["data"]
        assert (catalog["used_trials"], catalog["reserved_trials"]) == (54, 1)
        for action in ("register", "reject"):
            assert (await decide(api_client, job_id, action)).status_code == 409
        actions = select(AuditLog.action).where(AuditLog.target_id == job_id)
        assert set(await async_db.scalars(actions)) == {
            "research.proposal.request",
            "research.proposal.register",
        }

    async def test_a_rejected_idea_is_kept_and_not_accepted_again(
        self, api_client: AsyncClient, async_db: AsyncSession
    ) -> None:
        first = await written(api_client, async_db)
        assert (await decide(api_client, first, "reject")).json()["data"]["registration"] is None
        second = await written(api_client, async_db)
        rows = (await api_client.get(PROPOSALS)).json()["data"]
        assert {row["id"]: row["review_status"] for row in rows} == {
            first: "rejected",
            second: "blocked",
        }
        blocked = next(row for row in rows if row["id"] == second)
        assert "相同" in blocked["problems"][0]
        assert (await decide(api_client, second, "register")).status_code == 409

    async def test_rechecked_when_registering(
        self, api_client: AsyncClient, async_db: AsyncSession
    ) -> None:
        job_id = await written(api_client, async_db)
        same = [[{"feature": "range_position", "op": "gte", "value": 0.5}]]
        body = {**BASE, "variants": same}
        made = await api_client.post(f"{ROOT}/experiments", json=body, headers=ADMIN)
        assert made.status_code == 202
        refused = await decide(api_client, job_id, "register")
        assert refused.status_code == 409 and "現在不能登記" in refused.text

    async def test_a_draft_the_catalog_no_longer_allows_cannot_be_registered(
        self, api_client: AsyncClient, async_db: AsyncSession
    ) -> None:
        job_id = await written(api_client, async_db)
        record = await async_db.get_one(ResearchProposal, uuid.UUID(job_id))
        gone = [[{"feature": "gone", "op": "gte", "value": 1}]]
        record.proposal = {**(record.proposal or {}), "variants": gone}
        await async_db.commit()
        assert "不符合目前的清單" in (await decide(api_client, job_id, "register")).text


class TestRequest:
    async def test_paid_and_disabled_providers_are_refused(
        self, api_client: AsyncClient, async_db: AsyncSession, settings: Settings
    ) -> None:
        use(api_client, settings, "anthropic")
        paid = await ask(api_client)
        assert paid.status_code == 409 and "不呼叫付費 API" in paid.text
        use(api_client, settings, "disabled")
        assert (await ask(api_client)).json()["error"]["code"] == "LLM_NOT_CONFIGURED"
        assert await async_db.scalar(select(ResearchProposal.id)) is None

    async def test_one_at_a_time_but_a_lost_job_does_not_block_forever(
        self, api_client: AsyncClient, async_db: AsyncSession
    ) -> None:
        job_id = (await ask(api_client)).json()["data"]["id"]
        assert "正在寫" in (await ask(api_client)).text
        record = await async_db.get_one(ResearchProposal, uuid.UUID(job_id))
        record.created_at -= research_proposals.STALE_AFTER + timedelta(minutes=1)
        await async_db.commit()
        assert (await ask(api_client)).status_code == 202

    async def test_needs_the_admin_key_and_known_ids(self, api_client: AsyncClient) -> None:
        missing = str(uuid.uuid4())
        assert (await api_client.post(PROPOSALS, json={})).status_code == 401
        refused = await api_client.post(f"{PROPOSALS}/{missing}/register", json={})
        assert refused.status_code == 401
        assert (await api_client.get(f"{PROPOSALS}/{missing}")).status_code == 404
        assert (await decide(api_client, missing, "reject")).status_code == 404
        assert (await decide(api_client, missing, "run")).status_code == 422


class TestRun:
    async def test_the_model_sees_the_conclusions_but_never_the_sealed_data(
        self, api_client: AsyncClient, async_db: AsyncSession
    ) -> None:
        await written(api_client, async_db)
        provider = Edited()
        await written(api_client, async_db, provider, focus="波動")
        opening = provider.openings[0]
        for expected in ("past-weekend", "closed_single_features", "波動", "range_position"):
            assert expected in opening
        assert "bos_displacement 4H: range_position" in opening
        assert "spot_2018" not in opening and "holdout" not in opening

    @pytest.mark.parametrize(
        ("provider", "message"),
        [
            (Edited(title="x"), "格式不正確"),
            (Edited(LLMError("無法連線到本機 Ollama", code="connection")), "無法連線"),
        ],
    )
    async def test_failures_leave_no_draft(
        self, api_client: AsyncClient, async_db: AsyncSession, provider: Any, message: str
    ) -> None:
        job_id = (await ask(api_client)).json()["data"]["id"]
        with pytest.raises(ProposalError, match=message):
            await execute(async_db, job_id, provider)
        row = (await api_client.get(f"{PROPOSALS}/{job_id}")).json()["data"]
        assert row["status"] == "failed" and row["review_status"] is None
        assert message in row["error_message"]
        assert (await ask(api_client)).status_code == 202  # 失敗的不擋住下一份

    async def test_a_changed_model_is_not_used(
        self, api_client: AsyncClient, async_db: AsyncSession
    ) -> None:
        job_id = (await ask(api_client)).json()["data"]["id"]
        other = Edited()
        other.model = "another"
        with pytest.raises(ProposalError, match="目前的設定"):
            await execute(async_db, job_id, other)


class TestTasks:
    @pytest.fixture(autouse=True)
    def task_uses_the_test_transaction(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session, settings: Settings
    ) -> None:
        monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: db_session)
        monkeypatch.setattr(db_session, "close", lambda: None)
        self.use(monkeypatch, settings, "offline")

    @staticmethod
    def use(monkeypatch: pytest.MonkeyPatch, settings: Settings, provider: str) -> None:
        changed = settings.model_copy(update={"llm_provider": provider})
        monkeypatch.setattr(tasks, "get_settings", lambda: changed)

    @staticmethod
    def new(session: Session, settings: Settings) -> str:
        identity = provider_identity(settings.model_copy(update={"llm_provider": "offline"}))
        record = research_proposals.create_proposal(
            session, identity=identity, focus=None, requested_by="test"
        )
        session.commit()
        return str(record.id)

    def test_runs(self, db_session: Session, settings: Settings) -> None:
        assert tasks.run_proposal_task(self.new(db_session, settings))["status"] == "succeeded"

    @pytest.mark.parametrize("provider", ["anthropic", "disabled"])
    def test_the_worker_also_refuses_paid_models(
        self,
        db_session: Session,
        settings: Settings,
        monkeypatch: pytest.MonkeyPatch,
        provider: str,
    ) -> None:
        job_id = self.new(db_session, settings)
        self.use(monkeypatch, settings, provider)
        monkeypatch.setattr(tasks, "create_llm_provider", lambda _: pytest.fail("不可以建立"))
        result = tasks.run_proposal_task(job_id)
        assert result["status"] == "failed" and "不呼叫付費 API" in result["error"]

    def test_time_limit_and_duplicate_delivery(
        self, db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        job_id = self.new(db_session, settings)
        with held_by_a_worker(job_id):
            assert tasks.run_proposal_task(job_id)["status"] == "skipped"
        slow = Edited(tasks.SoftTimeLimitExceeded())
        monkeypatch.setattr(tasks, "create_llm_provider", lambda _: slow)
        assert "時間上限" in tasks.run_proposal_task(job_id)["error"]

    def test_worker_start_marks_interrupted(
        self, db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        job_id = uuid.UUID(self.new(db_session, settings))
        db_session.get_one(ResearchProposal, job_id).status = JobStatus.RUNNING.value
        db_session.commit()
        tasks.recover_interrupted_proposals()
        assert db_session.get_one(ResearchProposal, job_id).status == "failed"

        def fails(*_: Any) -> None:
            raise RuntimeError

        monkeypatch.setattr(tasks, "fail_interrupted_proposals", fails)
        tasks.recover_interrupted_proposals()
        monkeypatch.setattr(tasks, "get_session_factory", fails)
        tasks.recover_interrupted_proposals()
