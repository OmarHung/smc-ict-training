"""背景工作的共用執行流程：工作在等資料庫時被執行環境打斷，也要如實標成失敗。

這裡的工作紀錄是真的 commit 進測試資料庫的（被打斷的連線不能再用，沒辦法包在測試交易裡），
每個測試結束時刪除。
"""

import signal
import time
import uuid
from collections.abc import Iterator
from types import FrameType

import pytest
from sqlalchemy import create_engine, delete, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.jobs import JobStatus
from app.models import DatasetVersion, FeatureDataset
from app.services import job_runner
from app.services.dataset_build import (
    DATASET_JOB,
    DatasetBuildError,
    create_dataset_version,
    fail_interrupted_builds,
)
from app.services.job_runner import INTERNAL_ERROR_MESSAGE, run_job
from tests.fixtures.dataset_db import make_recipe

pytestmark = pytest.mark.integration

NAME = "zz-job-runner-test"
INTERRUPT_AFTER_SECONDS = 0.3
DATABASE_WAIT_SECONDS = 3


class StoppedByTheWorker(Exception):
    """執行環境用來中止工作的例外（Celery 的軟性時間上限就是這種形式）。"""


@pytest.fixture
def sessions(migrated_database: str) -> Iterator[sessionmaker[Session]]:
    """直接連到測試資料庫的 session（和 worker 一樣，不包在測試交易裡）。"""
    engine = create_engine(migrated_database, poolclass=NullPool)
    factory = sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        with factory() as session:
            session.execute(delete(FeatureDataset).where(FeatureDataset.name == NAME))
            session.commit()
        engine.dispose()


@pytest.fixture
def version_id(sessions: sessionmaker[Session]) -> uuid.UUID:
    with sessions() as session:
        version = create_dataset_version(
            session, name=NAME, description=None, recipe=make_recipe(), requested_by="test"
        )
        session.commit()
        return version.id


@pytest.fixture
def interrupt_soon() -> Iterator[None]:
    """過一下子就從訊號處理函式丟出例外，和 Celery 的軟性時間上限一樣。"""

    def handler(_signum: int, _frame: FrameType | None) -> None:
        raise StoppedByTheWorker

    previous = signal.signal(signal.SIGALRM, handler)
    signal.setitimer(signal.ITIMER_REAL, INTERRUPT_AFTER_SECONDS)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def stored(sessions: sessionmaker[Session], version_id: uuid.UUID) -> DatasetVersion:
    with sessions() as session:
        version = session.get(DatasetVersion, version_id)
        assert version is not None
        return version


def wait_for_the_database(session: Session) -> None:
    session.execute(text("SELECT pg_sleep(:seconds)"), {"seconds": DATABASE_WAIT_SECONDS})


def test_job_interrupted_while_waiting_for_the_database_is_marked_failed(
    sessions: sessionmaker[Session], version_id: uuid.UUID, interrupt_soon: None
) -> None:
    def execute(_: DatasetVersion, __: float) -> None:
        wait_for_the_database(session)

    started = time.monotonic()
    with sessions() as session, pytest.raises(StoppedByTheWorker):
        run_job(session, DATASET_JOB, version_id, execute)

    version = stored(sessions, version_id)
    assert time.monotonic() - started < DATABASE_WAIT_SECONDS
    assert version.status == JobStatus.FAILED
    assert version.attempts == 1
    assert version.finished_at is not None
    assert version.error_message == f"StoppedByTheWorker：{INTERNAL_ERROR_MESSAGE}"


def test_the_message_for_the_user_survives_an_interrupted_database_wait(
    sessions: sessionmaker[Session], version_id: uuid.UUID, interrupt_soon: None
) -> None:
    def execute(_: DatasetVersion, __: float) -> None:
        try:
            wait_for_the_database(session)
        except StoppedByTheWorker as exc:
            raise DatasetBuildError("超過時間上限，已被 worker 停止") from exc

    with sessions() as session, pytest.raises(DatasetBuildError):
        run_job(session, DATASET_JOB, version_id, execute)

    version = stored(sessions, version_id)
    assert version.status == JobStatus.FAILED
    assert version.error_message == "超過時間上限，已被 worker 停止"


def test_nothing_written_before_the_interruption_is_kept(
    sessions: sessionmaker[Session], version_id: uuid.UUID, interrupt_soon: None
) -> None:
    def execute(version: DatasetVersion, __: float) -> None:
        version.setup_count = 999
        session.flush()
        wait_for_the_database(session)

    with sessions() as session, pytest.raises(StoppedByTheWorker):
        run_job(session, DATASET_JOB, version_id, execute)

    assert stored(sessions, version_id).setup_count == 0


def test_the_session_can_be_used_again_after_an_interrupted_job(
    sessions: sessionmaker[Session], version_id: uuid.UUID, interrupt_soon: None
) -> None:
    def execute(_: DatasetVersion, __: float) -> None:
        wait_for_the_database(session)

    with sessions() as session:
        with pytest.raises(StoppedByTheWorker):
            run_job(session, DATASET_JOB, version_id, execute)

        assert session.scalar(text("SELECT 1")) == 1
        assert fail_interrupted_builds(session) == []


def test_job_whose_final_commit_fails_is_marked_failed(
    sessions: sessionmaker[Session], version_id: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """工作本身做完了，但最後寫入「成功」時出錯：不可以停在 running。"""
    moments = iter([None, RuntimeError("clock failed")])
    real_now = job_runner.utc_now

    def now_that_fails_once() -> object:
        # 第一次是開始時間，第二次是結束時間（這時出錯），之後恢復正常
        problem = next(moments, None)
        if problem is not None:
            raise problem
        return real_now()

    monkeypatch.setattr(job_runner, "utc_now", now_that_fails_once)

    with sessions() as session, pytest.raises(RuntimeError, match="clock failed"):
        run_job(session, DATASET_JOB, version_id, lambda *_: None)

    version = stored(sessions, version_id)
    assert version.status == JobStatus.FAILED
    assert version.error_message == f"RuntimeError：{INTERNAL_ERROR_MESSAGE}"
