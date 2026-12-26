"""LLM 評估的背景工作：逐題保存、接著做、token 用完，以及 Celery task。"""

from typing import Any

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jobs import JobStatus
from app.models import LlmEvaluation
from app.modules.llm.provider import LLMError
from app.modules.llm.types import LLMRequest, LLMResponse, TokenPrices, Usage
from app.modules.llm_evaluation.cases import SUITE
from app.services import evaluation_run
from app.services.evaluation_jobs import (
    EVALUATION_JOB,
    RUN_EVALUATION_TASK,
    EvaluationJobError,
)
from app.services.evaluation_run import STOPPED_MESSAGE
from app.services.job_runner import reopen
from app.workers import evaluation_tasks
from app.workers.celery_app import celery_app
from tests.fixtures.agents import ScriptedProvider
from tests.fixtures.evaluation import CarefulProvider, execute_evaluation, new_evaluation
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.memory import SCRIPTED

pytestmark = pytest.mark.integration
PRICES = TokenPrices(4.0, 20.0, 0.2, 5.0)


class BreaksAfter(CarefulProvider):
    """呼叫幾次之後金鑰失效。"""

    def __init__(self, calls: int) -> None:
        super().__init__()
        self._left = calls

    def generate(self, request: LLMRequest, *, timeout_seconds: float) -> LLMResponse:
        if self._left == 0:
            raise LLMError("LLM 金鑰無效", code="auth", is_fatal=True)
        self._left -= 1
        return super().generate(request, timeout_seconds=timeout_seconds)


class TestRun:
    def test_every_question_is_stored_with_its_trace(
        self, db_session: Session, migrated_database: str
    ) -> None:
        record = new_evaluation(db_session, SCRIPTED, repeats=2)
        execute_evaluation(db_session, record, CarefulProvider(), prices=PRICES)

        assert record.status == JobStatus.SUCCEEDED.value
        assert record.summary is not None and record.summary["verdict"] == "passed"
        done = [(item["repeat"], item["case"]) for item in record.results]
        assert done == [(repeat, case.key) for repeat in (1, 2) for case in SUITE]
        assert record.results[0]["steps"][0]["transcript"] and record.results[0]["tool_calls"]
        assert record.prompt_digest and record.tool_version
        assert record.input_tokens == sum(1 for _ in record.results) * 200
        assert record.estimated_cost_usd == pytest.approx((4000 * 4 + 400 * 20) / 1e6)

    def test_offline_rules_fail_and_cost_nothing(
        self, db_session: Session, migrated_database: str
    ) -> None:
        record = execute_evaluation(db_session, new_evaluation(db_session), prices=PRICES)
        assert record.summary is not None and record.summary["verdict"] == "failed"
        assert (record.is_simulated, record.estimated_cost_usd) == (True, None)

    def test_a_retry_continues_without_asking_again(
        self, db_session: Session, migrated_database: str
    ) -> None:
        record = new_evaluation(db_session, SCRIPTED)
        with pytest.raises(EvaluationJobError, match="修正之後可以重試"):
            execute_evaluation(db_session, record, BreaksAfter(calls=6))
        db_session.refresh(record)
        kept = [item["case"] for item in record.results]
        assert (record.status, len(kept)) == (JobStatus.FAILED.value, 3)

        reopen(record)
        db_session.commit()
        provider = CarefulProvider()
        execute_evaluation(db_session, record, provider)

        assert [item["case"] for item in record.results] == [case.key for case in SUITE]
        assert len(provider.requests) == 2 * (len(SUITE) - 3)

    @pytest.mark.parametrize("budget", [660, 700])
    def test_running_out_of_tokens_is_incomplete_not_wrong(
        self, db_session: Session, migrated_database: str, budget: int
    ) -> None:
        """每題 220 tokens。做到一半用完的那一題不計分。"""
        record = new_evaluation(db_session, SCRIPTED, max_total_tokens=budget)
        execute_evaluation(db_session, record, CarefulProvider())

        assert record.summary is not None
        assert (record.summary["verdict"], record.summary["completed"]) == ("incomplete", 3)
        assert record.summary["usable_rate"] == 1.0
        assert record.input_tokens + record.output_tokens >= budget

    def test_changed_versions_are_not_mixed(
        self, db_session: Session, migrated_database: str
    ) -> None:
        record = new_evaluation(db_session)
        record.suite_digest = "0" * 64
        db_session.commit()
        with pytest.raises(EvaluationJobError, match="建立新的評估"):
            execute_evaluation(db_session, record)

    def test_another_provider_is_refused_before_any_call(
        self, db_session: Session, migrated_database: str
    ) -> None:
        provider = ScriptedProvider(usage=Usage(1, 1))
        with pytest.raises(EvaluationJobError, match="建立新的評估"):
            execute_evaluation(db_session, new_evaluation(db_session), provider)
        assert provider.requests == []

    def test_its_own_time_limit_keeps_progress(
        self, db_session: Session, migrated_database: str
    ) -> None:
        record = new_evaluation(db_session)
        with pytest.raises(EvaluationJobError, match="超過時間上限"):
            execute_evaluation(db_session, record, time_limit_seconds=0.0)


class TestTask:
    @pytest.fixture(autouse=True)
    def task_uses_the_test_transaction(
        self, db_session: Session, migrated_database: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(evaluation_tasks, "get_session_factory", lambda: lambda: db_session)

    @staticmethod
    def use(monkeypatch: pytest.MonkeyPatch, settings: Settings, **changes: Any) -> None:
        changed = settings.model_copy(update=changes)
        monkeypatch.setattr(evaluation_tasks, "get_settings", lambda: changed)

    def test_registered_with_limits_after_its_own(self, settings: Settings) -> None:
        task = celery_app.tasks[RUN_EVALUATION_TASK]
        assert settings.review_time_limit_seconds < task.soft_time_limit < task.time_limit

    def test_runs(
        self, db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.use(monkeypatch, settings, llm_provider="offline")
        record = new_evaluation(db_session)
        result = evaluation_tasks.run_evaluation_task(str(record.id))
        assert result["status"] == JobStatus.SUCCEEDED.value
        assert result["summary"]["verdict"] == "failed"

    def test_missing_configuration_and_soft_limit_fail_the_job(
        self, db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def interrupted(*_: Any, **__: Any) -> None:
            raise SoftTimeLimitExceeded

        self.use(monkeypatch, settings, llm_provider="disabled")
        refused = new_evaluation(db_session)
        assert "沒有啟用 LLM" in evaluation_tasks.run_evaluation_task(str(refused.id))["error"]

        self.use(monkeypatch, settings, llm_provider="offline")
        monkeypatch.setattr(evaluation_run, "review_setup", interrupted)
        stopped = new_evaluation(db_session)
        result = evaluation_tasks.run_evaluation_task(str(stopped.id))
        assert (result["status"], result["error"]) == ("failed", STOPPED_MESSAGE)

    def test_duplicate_delivery_is_skipped(
        self, db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.use(monkeypatch, settings, llm_provider="offline")
        record = new_evaluation(db_session)
        with held_by_a_worker(record.id):
            result = evaluation_tasks.run_evaluation_task(str(record.id))
        assert result["status"] == "skipped"

    def test_worker_start_marks_interrupted(self, db_session: Session) -> None:
        record = new_evaluation(db_session)
        record.status = JobStatus.RUNNING.value
        db_session.commit()
        evaluation_tasks.recover_interrupted_evaluations()
        saved = db_session.get_one(LlmEvaluation, record.id)
        assert saved.status == JobStatus.FAILED.value
        assert saved.error_message == EVALUATION_JOB.interrupted_message

    def test_recovery_survives_a_database_failure(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        def fails(*_: Any) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(evaluation_tasks, "fail_interrupted_evaluations", fails)
        evaluation_tasks.recover_interrupted_evaluations()
        assert "檢查中斷的評估時發生錯誤" in caplog.text
        monkeypatch.setattr(evaluation_tasks, "get_session_factory", fails)
        evaluation_tasks.recover_interrupted_evaluations()
        assert "無法檢查中斷的評估" in caplog.text
