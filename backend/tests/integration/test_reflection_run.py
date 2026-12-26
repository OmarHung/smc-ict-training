"""反思的背景工作：草稿、失敗時的用量、重試的預算，以及 Celery task。"""

from typing import Any

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import MemoryEpisode, MemoryReflection
from app.modules.llm.provider import LLMError
from app.modules.llm.types import StopReason, TokenPrices, Usage
from app.services import reflection_run
from app.services.job_runner import reopen
from app.services.reflection_jobs import (
    REFLECTION_JOB,
    RUN_REFLECTION_TASK,
    ReflectionConflictError,
    ReflectionJobError,
)
from app.services.reflection_run import STOPPED_MESSAGE
from app.workers import reflection_tasks
from app.workers.celery_app import celery_app
from tests.fixtures.agents import ScriptedProvider
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.memory import (
    SCRIPTED,
    episodes_of,
    execute_reflection,
    new_reflection,
)
from tests.fixtures.review_db import execute_review, new_review, store_bitcoin

pytestmark = pytest.mark.integration
PRICES = TokenPrices(4.0, 20.0, 0.2, 5.0)


@pytest.fixture
def case(db_session: Session, settings: Settings) -> MemoryEpisode:
    store_bitcoin(db_session, settings)
    execute_review(db_session, new_review(db_session))
    return episodes_of(db_session)[0]


class TestRun:
    def test_a_verified_report_becomes_a_draft(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        record = execute_reflection(db_session, new_reflection(db_session, case), prices=PRICES)

        assert (record.status, record.review_status) == (JobStatus.SUCCEEDED.value, "draft")
        assert record.report is not None and record.transcript and record.tool_calls
        assert record.report["payload"]["trade_id"] == f"mem-{case.id}"
        assert record.estimated_cost_usd is None  # 離線：沒有費用

    def test_the_agents_original_reasoning_is_shown_without_other_cases_of_the_setup(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        context = reflection_run.reflection_context(db_session, new_reflection(db_session, case))

        assert [item["role"] for item in context.decision["agent_rationale"]] == ["single_agent"]
        assert context.decision["agent_rationale"][0]["summary"]
        assert "不是實際成交" in "".join(context.limitations)
        found = context.memory.search(case.symbol, as_of=context.as_of, top_k=100)
        assert case.setup_id not in {item.setup_id for item in found.episodes}

    def test_a_failure_keeps_the_usage_and_leaves_no_draft(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        record = new_reflection(db_session, case, SCRIPTED)
        provider = ScriptedProvider(stop=StopReason.REFUSAL, usage=Usage(1000, 100))

        with pytest.raises(ReflectionJobError, match="沒有可用的報告"):
            execute_reflection(db_session, record, provider, prices=PRICES)

        db_session.refresh(record)
        assert (record.status, record.review_status) == (JobStatus.FAILED.value, None)
        assert (record.input_tokens, record.output_tokens) == (1000, 100)
        assert record.estimated_cost_usd == pytest.approx(0.006)
        assert record.transcript

    def test_insufficient_data_is_reported_without_a_draft(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        def abstain(role: str, report: dict[str, Any]) -> None:
            report.update(status="insufficient_data", summary="缺少\x00執行紀錄")

        record = new_reflection(db_session, case, SCRIPTED)
        with pytest.raises(ReflectionJobError, match="資料不足"):
            execute_reflection(db_session, record, ScriptedProvider(edit=abstain))
        assert "缺少執行紀錄" in (record.error_message or "")

    def test_a_retry_can_only_use_what_is_left_of_the_budget(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        record = new_reflection(db_session, case, SCRIPTED, max_total_tokens=1000)
        with pytest.raises(ReflectionJobError):
            execute_reflection(
                db_session,
                record,
                ScriptedProvider(stop=StopReason.REFUSAL, usage=Usage(1000, 100)),
            )
        reopen(record)
        db_session.commit()

        unused = ScriptedProvider()
        with pytest.raises(ReflectionJobError, match="預算已經用完"):
            execute_reflection(db_session, record, unused)
        assert unused.requests == []

    def test_another_provider_is_refused_before_any_call(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        provider = ScriptedProvider()
        with pytest.raises(ReflectionJobError, match="建立新的反思"):
            execute_reflection(db_session, new_reflection(db_session, case), provider)
        assert provider.requests == []

    def test_a_fatal_llm_error_can_be_retried(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        record = new_reflection(db_session, case, SCRIPTED)
        broken = ScriptedProvider(error=LLMError("LLM 金鑰無效", code="auth", is_fatal=True))
        with pytest.raises(ReflectionJobError, match="修正之後可以重試"):
            execute_reflection(db_session, record, broken)
        reopen(record)
        db_session.commit()
        execute_reflection(db_session, record, ScriptedProvider())
        assert record.review_status == "draft"

    def test_one_reflection_at_a_time_per_case(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        new_reflection(db_session, case)
        with pytest.raises(ReflectionConflictError):
            new_reflection(db_session, case)


class TestTask:
    @pytest.fixture(autouse=True)
    def task_uses_the_test_transaction(
        self, db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.use(monkeypatch, settings, llm_provider="offline")
        monkeypatch.setattr(reflection_tasks, "get_session_factory", lambda: lambda: db_session)

    def use(self, monkeypatch: pytest.MonkeyPatch, settings: Settings, **changes: Any) -> None:
        changed = settings.model_copy(update=changes)
        monkeypatch.setattr(reflection_tasks, "get_settings", lambda: changed)

    def test_registered_with_ordered_limits(self) -> None:
        task = celery_app.tasks[RUN_REFLECTION_TASK]
        assert 600 < task.soft_time_limit < task.time_limit

    def test_runs(self, db_session: Session, case: MemoryEpisode) -> None:
        record = new_reflection(db_session, case)
        result = reflection_tasks.run_reflection_task(str(record.id))
        assert result == {"reflection_id": str(record.id), "status": "succeeded"}

    def test_missing_configuration_fails_the_job(
        self,
        db_session: Session,
        case: MemoryEpisode,
        settings: Settings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        self.use(monkeypatch, settings, llm_provider="disabled")
        record = new_reflection(db_session, case)
        result = reflection_tasks.run_reflection_task(str(record.id))
        assert result["status"] == "failed" and "沒有啟用 LLM" in result["error"]

    def test_soft_time_limit(
        self, db_session: Session, case: MemoryEpisode, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def interrupted(*_: Any, **__: Any) -> None:
            raise SoftTimeLimitExceeded

        monkeypatch.setattr(reflection_run, "reflect", interrupted)
        record = new_reflection(db_session, case)
        assert reflection_tasks.run_reflection_task(str(record.id))["error"] == STOPPED_MESSAGE

    def test_duplicate_delivery_is_skipped(self, db_session: Session, case: MemoryEpisode) -> None:
        record = new_reflection(db_session, case)
        with held_by_a_worker(record.id):
            result = reflection_tasks.run_reflection_task(str(record.id))
        assert result["status"] == "skipped"

    def test_worker_start_marks_interrupted_reflections(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        record = new_reflection(db_session, case)
        record.status = JobStatus.RUNNING.value
        db_session.commit()

        reflection_tasks.recover_interrupted_reflections()

        saved = db_session.get_one(MemoryReflection, record.id)
        assert saved.status == JobStatus.FAILED.value
        assert saved.error_message == REFLECTION_JOB.interrupted_message

    def test_recovery_survives_a_database_failure(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        def fails(*_: Any) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(reflection_tasks, "fail_interrupted_reflections", fails)
        reflection_tasks.recover_interrupted_reflections()
        monkeypatch.setattr(reflection_tasks, "get_session_factory", fails)
        reflection_tasks.recover_interrupted_reflections()
        assert "無法檢查中斷的反思" in caplog.text
        assert "檢查中斷的反思時發生錯誤" in caplog.text
