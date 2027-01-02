"""模型比較的 Celery task：直接呼叫 task 函式，不需要 broker。"""

import uuid
from typing import Any

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import ModelChallenge, ModelRecord
from app.services import model_challenge_run
from app.services.model_challenges import RUN_CHALLENGE_TASK, create_challenge
from app.services.training_run import train_model
from app.workers import challenge_tasks as tasks
from app.workers.celery_app import celery_app
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.training import make_samples
from tests.fixtures.training_db import pending_job, store_dataset

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def task_uses_the_test_transaction(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tasks, "get_session_factory", lambda: lambda: db_session)


@pytest.fixture
def challenge(db_session: Session, settings: Settings) -> ModelChallenge:
    """兩個已經訓練好的模型，等著比較。"""
    models = []
    for name, count in (("old", 400), ("new", 800)):
        version = store_dataset(db_session, settings, make_samples(count), name=name)
        job = pending_job(db_session, version)
        train_model(db_session, job.id, max_samples=10_000)
        stmt = select(ModelRecord.id).where(ModelRecord.training_job_id == job.id)
        models.append(db_session.scalars(stmt).one())
    record = create_challenge(db_session, models[0], challenger_id=models[1], requested_by="test")
    db_session.commit()
    return record


def test_task_is_registered_under_the_name_the_api_dispatches() -> None:
    assert RUN_CHALLENGE_TASK in celery_app.tasks


def test_task_reports_the_result_and_tracks_a_retrained_model(
    challenge: ModelChallenge, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracked: list[uuid.UUID] = []
    monkeypatch.setattr(tasks, "record_tracking", lambda _s, job_id, _c: tracked.append(job_id))
    rival = db_session.get_one(ModelRecord, challenge.challenger_id)
    challenge.training_job_id = rival.training_job_id
    db_session.commit()
    key = str(challenge.id)

    # 只有 120 筆新樣本：完成了，但樣本不足所以沒有通過
    assert tasks.run_challenge_task(key) == {"id": key, "status": "succeeded", "passed": False}
    assert tracked == [rival.training_job_id]


def test_timeout_is_returned_not_raised(
    challenge: ModelChallenge, monkeypatch: pytest.MonkeyPatch
) -> None:
    def too_slow(*args: Any, **options: Any) -> None:
        raise SoftTimeLimitExceeded

    monkeypatch.setattr(model_challenge_run, "compare", too_slow)

    assert "時間上限" in tasks.run_challenge_task(str(challenge.id))["error"]


def test_challenge_running_elsewhere_is_skipped(
    challenge: ModelChallenge, db_session: Session
) -> None:
    with held_by_a_worker(challenge.id):
        assert tasks.run_challenge_task(str(challenge.id))["status"] == "skipped"


def test_worker_start_marks_interrupted_ones(
    challenge: ModelChallenge, db_session: Session
) -> None:
    challenge.status = "running"
    db_session.commit()

    tasks.recover_interrupted_challenges()

    assert db_session.get_one(ModelChallenge, challenge.id).status == "failed"


@pytest.mark.parametrize("broken", ["get_session_factory", "fail_interrupted_challenges"])
def test_recovery_problems_never_stop_the_worker(
    broken: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: Any) -> None:
        raise RuntimeError("資料庫沒有回應")

    monkeypatch.setattr(tasks, broken, fail)

    tasks.recover_interrupted_challenges()
