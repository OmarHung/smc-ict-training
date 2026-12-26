"""模擬交易的 Celery task：直接呼叫 task 函式，不需要 broker。

task 用的是真正的現在時間；測試的行情在過去，所以由假的資料來源決定「行情到哪裡了」——
帳戶只會處理到資料來源給得出來的最後一根。
"""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import TradingAccount
from app.services.paper_sessions import TICK_ALL_TASK, TICK_TASK, PaperStatus
from app.services.paper_tick import TickResult
from app.workers import paper_tasks
from app.workers.celery_app import celery_app
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.paper_db import ReplayFeed, at, seed_market, start_session

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def task_uses_the_test_transaction(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paper_tasks, "get_session_factory", lambda: lambda: db_session)


@pytest.fixture
def feed(db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> ReplayFeed:
    """task 取得的資料來源換成假的；行情先給到第 1 天。"""
    _, source = seed_market(db_session, settings)
    source.now = at(days=1)
    monkeypatch.setattr(paper_tasks, "get_provider", lambda code: source)
    return source


def account_of(session: Session, account: TradingAccount) -> TradingAccount:
    """task 結束時會關閉 session：重新把帳戶讀回來。"""
    return session.get_one(TradingAccount, account.id)


class TestRegistration:
    def test_tasks_are_registered_under_the_names_the_api_and_the_schedule_use(self) -> None:
        assert celery_app.tasks[TICK_TASK].name == "paper_trading.tick"
        assert celery_app.tasks[TICK_ALL_TASK].name == "paper_trading.tick_all"

    def test_schedule_processes_every_account_at_the_configured_interval(
        self, settings: Settings
    ) -> None:
        (entry,) = [
            item for item in celery_app.conf.beat_schedule.values() if item["task"] == TICK_ALL_TASK
        ]

        assert entry["schedule"] == settings.paper_tick_interval_seconds
        # 排不到的那一輪直接丟掉：worker 停了一陣子再起來時，不會一口氣補跑積下來的每一輪
        assert entry["options"]["expires"] == settings.paper_tick_interval_seconds

    def test_time_limits_leave_room_for_a_round_to_stop_itself(self, settings: Settings) -> None:
        budget = settings.paper_tick_time_limit_seconds
        for name in (TICK_TASK, TICK_ALL_TASK):
            task = celery_app.tasks[name]
            assert budget < task.soft_time_limit < task.time_limit


class TestTick:
    def test_task_processes_the_account_up_to_the_latest_complete_bar(
        self, db_session: Session, feed: ReplayFeed
    ) -> None:
        account = start_session(db_session)

        result = paper_tasks.tick_task(str(account.id))

        stored = account_of(db_session, account)
        assert result == {
            "account_id": str(account.id),
            "outcome": "advanced",
            "as_of": at(days=1).isoformat(),
            "detail": stored.waiting_for,
        }
        assert stored.as_of == at(days=1)
        # 現在是真正的現在，行情只到第 1 天：帳戶如實顯示在等哪一筆資料
        assert stored.waiting_for is not None and stored.waiting_for.startswith("等待 ")

    def test_account_being_processed_elsewhere_is_left_to_that_worker(
        self, db_session: Session, feed: ReplayFeed
    ) -> None:
        account = start_session(db_session)

        with held_by_a_worker(account.id):
            result = paper_tasks.tick_task(str(account.id))

        assert result == {"account_id": str(account.id), "outcome": "busy"}
        assert account_of(db_session, account).ticks == 0

    def test_unknown_account_is_reported_without_failing_the_task(self, feed: ReplayFeed) -> None:
        missing = str(uuid.uuid4())

        assert paper_tasks.tick_task(missing) == {"account_id": missing, "outcome": "not_found"}


class TestTickAll:
    def test_round_processes_every_account_that_is_still_going(
        self, db_session: Session, feed: ReplayFeed
    ) -> None:
        running = start_session(db_session, name="running")
        stopping = start_session(db_session, name="stopping")
        stopping.status = PaperStatus.STOPPING.value
        finished = start_session(db_session, name="finished")
        finished.status = PaperStatus.STOPPED.value
        finished.stop_reason = "requested"
        db_session.commit()

        result = paper_tasks.tick_all_task()

        assert result == {"accounts": 2, "outcomes": {"advanced": 1, "stopped": 1}, "deferred": 0}
        assert account_of(db_session, running).as_of == at(days=1)
        assert account_of(db_session, stopping).status == PaperStatus.STOPPED.value
        assert account_of(db_session, finished).ticks == 0

    def test_round_with_nothing_to_do_makes_no_requests(
        self, db_session: Session, feed: ReplayFeed
    ) -> None:
        assert paper_tasks.tick_all_task() == {"accounts": 0, "outcomes": {}, "deferred": 0}
        assert feed.requests == []

    def test_one_account_failing_does_not_stop_the_others(
        self, db_session: Session, feed: ReplayFeed, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        broken = start_session(db_session, name="broken")
        healthy = start_session(db_session, name="healthy")
        tick_account = paper_tasks.tick_account

        def failing_for_one(session: Session, account_id: uuid.UUID, **options: Any) -> TickResult:
            if account_id == broken.id:
                raise RuntimeError("password=hunter2")
            return tick_account(session, account_id, **options)

        monkeypatch.setattr(paper_tasks, "tick_account", failing_for_one)

        result = paper_tasks.tick_all_task()

        assert result["outcomes"] == {"crashed": 1, "advanced": 1}
        assert account_of(db_session, healthy).as_of == at(days=1)
        assert account_of(db_session, broken).as_of is None

    def test_account_being_processed_elsewhere_is_skipped_this_round(
        self, db_session: Session, feed: ReplayFeed
    ) -> None:
        busy = start_session(db_session, name="busy")
        free = start_session(db_session, name="free")

        with held_by_a_worker(busy.id):
            result = paper_tasks.tick_all_task()

        assert result["outcomes"] == {"busy": 1, "advanced": 1}
        assert account_of(db_session, free).as_of == at(days=1)

    def test_round_that_runs_out_of_time_leaves_the_rest_for_the_next_round(
        self, db_session: Session, feed: ReplayFeed, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first = start_session(db_session, name="first")
        second = start_session(db_session, name="second")
        # 測試在同一個資料庫交易裡建立兩個帳戶，建立時間會一樣：這裡讓它們有先後
        second.created_at = first.created_at + timedelta(seconds=1)
        db_session.commit()
        # 開始、處理第一個帳戶之前、處理第二個帳戶之前各看一次時鐘：第三次時已經超過一輪的時間
        clock = iter([0.0, 1.0, 1_000_000.0] * 2)
        monkeypatch.setattr(paper_tasks, "_clock", lambda: next(clock))

        result = paper_tasks.tick_all_task()

        assert result == {"accounts": 2, "outcomes": {"advanced": 1}, "deferred": 1}
        assert account_of(db_session, first).as_of == at(days=1)
        assert account_of(db_session, second).ticks == 0

        paper_tasks.tick_all_task()

        # 上一輪沒輪到的排在最前面：時間不夠時不會每一輪都是同一個帳戶被擠掉
        assert account_of(db_session, second).as_of == at(days=1)
        assert account_of(db_session, first).ticks == 1
