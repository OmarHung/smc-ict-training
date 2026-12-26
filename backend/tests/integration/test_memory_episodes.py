"""交易記憶的寫入與載入：審查與模擬交易的案例、版本與時間界線。"""

import logging
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import AgentStepRecord, MemoryEpisode, ReviewSet, TradingPosition, TradingSymbol
from app.modules.llm.types import Usage
from app.services import memory
from app.services.job_runner import utc_now
from app.services.memory import APPROVED, REVOKED, load_memory, record_paper_episodes
from app.services.reflection_jobs import review_reflection
from app.workers import paper_tasks
from tests.fixtures.agents import ScriptedProvider
from tests.fixtures.memory import (
    SCRIPTED,
    episodes_of,
    execute_reflection,
    new_reflection,
)
from tests.fixtures.paper_db import DATA_END, seed_market, start_session, tick
from tests.fixtures.review_db import execute_review, new_review, runs_of, store_bitcoin

pytestmark = pytest.mark.integration


@pytest.fixture
def bitcoin(db_session: Session, settings: Settings) -> TradingSymbol:
    return store_bitcoin(db_session, settings)


@pytest.fixture
def reviewed(db_session: Session, bitcoin: TradingSymbol) -> ReviewSet:
    return execute_review(db_session, new_review(db_session))


@pytest.fixture
def traded(db_session: Session, settings: Settings) -> int:
    """一個跑完整段行情的模擬帳戶；回傳已出場的部位數。"""
    _, feed = seed_market(db_session, settings)
    account = start_session(db_session)
    tick(db_session, account, feed, DATA_END)
    stmt = select(func.count()).select_from(TradingPosition)
    return db_session.scalar(stmt.where(TradingPosition.status == "closed")) or 0


class TestReviewEpisodes:
    def test_agent_decisions_with_a_known_outcome_become_cases(
        self, db_session: Session, reviewed: ReviewSet
    ) -> None:
        runs = {run.id: run for run in runs_of(db_session, reviewed)}
        found = episodes_of(db_session)

        assert found
        for item in found:
            run = runs[item.agent_run_id]  # type: ignore[index]
            assert (item.setup_id, item.decision) == (run.setup_id, run.outcome)
            assert item.available_at > item.decision_at == run.as_of
            assert item.is_hypothetical and item.is_simulated
            assert item.versions["prompt"] == reviewed.prompt_digest
            assert item.original["failed_checks"] == []

    def test_setups_no_agent_looked_at_are_not_cases(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        record = new_review(db_session, identity=SCRIPTED, max_total_tokens=250)
        execute_review(db_session, record, ScriptedProvider(usage=Usage(100, 10)))

        asked = set(db_session.scalars(select(AgentStepRecord.run_id)))
        remembered = {item.agent_run_id for item in episodes_of(db_session)}
        assert remembered and remembered <= asked < {run.id for run in runs_of(db_session, record)}

    def test_the_original_record_does_not_contain_the_outcome(
        self, db_session: Session, reviewed: ReviewSet
    ) -> None:
        for item in episodes_of(db_session):
            assert not {"outcome", "net_r", "gross_r", "exit_time"} & set(item.original)
            assert item.outcome not in str(item.original)

    def test_offline_decisions_are_hidden_from_real_reviews(
        self, db_session: Session, reviewed: ReviewSet
    ) -> None:
        now = utc_now()
        count = len(episodes_of(db_session))
        assert len(load_memory(db_session, cutoff=now, include_simulated=True)) == count
        assert len(load_memory(db_session, cutoff=now, include_simulated=False)) == 0

    def test_a_review_does_not_see_cases_recorded_after_it_was_created(
        self, db_session: Session, reviewed: ReviewSet
    ) -> None:
        index = load_memory(db_session, cutoff=reviewed.created_at, include_simulated=True)
        assert len(index) == 0

    def test_remembered_runs_cannot_be_deleted(
        self, db_session: Session, reviewed: ReviewSet
    ) -> None:
        with pytest.raises(IntegrityError), db_session.begin_nested():
            db_session.delete(reviewed)
            db_session.flush()


class TestPaperEpisodes:
    def test_every_closed_position_is_remembered_once(
        self, db_session: Session, traded: int
    ) -> None:
        assert traded > 0
        assert record_paper_episodes(db_session) == traded
        assert record_paper_episodes(db_session) == 0

        positions = {
            item.setup_id: item
            for item in db_session.scalars(select(TradingPosition))
            if item.status == "closed"
        }
        for item in episodes_of(db_session):
            position = positions[item.setup_id]
            assert item.net_r == position.r_net
            assert (item.outcome, item.available_at) == (position.exit_reason, position.exit_time)
            assert item.decision in ("buy", "sell")
            assert item.original["failed_checks"] == []
            assert not item.is_hypothetical and not item.is_simulated
        assert len(load_memory(db_session, cutoff=utc_now(), include_simulated=False)) == traded

    def test_the_schedule_records_them(
        self, db_session: Session, traded: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(paper_tasks, "_tick", lambda *_: {"outcome": "advanced"})
        monkeypatch.setattr(paper_tasks, "get_session_factory", lambda: lambda: db_session)
        paper_tasks.tick_all_task()
        assert len(episodes_of(db_session)) == traded

    def test_a_memory_failure_does_not_fail_the_round(
        self,
        db_session: Session,
        traded: int,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        def broken(_: Session) -> int:
            raise RuntimeError("boom")

        monkeypatch.setattr(paper_tasks, "_tick", lambda *_: {"outcome": "advanced"})
        monkeypatch.setattr(paper_tasks, "get_session_factory", lambda: lambda: db_session)
        monkeypatch.setattr(paper_tasks, "record_paper_episodes", broken)
        with caplog.at_level(logging.ERROR):
            result = paper_tasks.tick_all_task()
        assert result["outcomes"] == {"advanced": 1}
        assert "寫入交易記憶失敗" in caplog.text


class TestLoadedReflections:
    @pytest.fixture
    def case(self, db_session: Session, traded: int) -> MemoryEpisode:
        record_paper_episodes(db_session)
        db_session.commit()
        return episodes_of(db_session)[0]

    def visible(self, session: Session, case: MemoryEpisode, **options: object) -> int:
        now = utc_now()
        fields = {"cutoff": now, "include_simulated": False, **options}
        index = load_memory(session, **fields)  # type: ignore[arg-type]
        found = index.search(case.symbol, as_of=now, top_k=len(index))
        wanted = [item for item in found.episodes if item.setup_id == case.setup_id]
        return len(wanted[0].reflections)

    def test_only_approved_reflections_are_retrieved_until_revoked(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        record = new_reflection(db_session, case, SCRIPTED)
        execute_reflection(db_session, record, ScriptedProvider())
        assert self.visible(db_session, case) == 0

        review_reflection(db_session, record.id, to=APPROVED, actor="human", note="補充")
        assert self.visible(db_session, case) == 1
        assert record.reviewed_at is not None
        before = record.reviewed_at - timedelta(microseconds=1)
        assert self.visible(db_session, case, cutoff=before) == 0

        review_reflection(db_session, record.id, to=REVOKED, actor="human", note=None)
        assert self.visible(db_session, case) == 0
        # 撤回之前建立的審查重試時，看到的與當時相同
        assert self.visible(db_session, case, cutoff=record.reviewed_at) == 1

    def test_offline_reflections_are_hidden_from_real_reviews(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        record = execute_reflection(db_session, new_reflection(db_session, case))
        review_reflection(db_session, record.id, to=APPROVED, actor="human", note=None)
        assert self.visible(db_session, case) == 0
        assert self.visible(db_session, case, include_simulated=True) == 1

    def test_the_reviewed_setup_can_be_left_out(
        self, db_session: Session, case: MemoryEpisode
    ) -> None:
        everything = load_memory(db_session, cutoff=utc_now(), include_simulated=True)
        others = load_memory(
            db_session, cutoff=utc_now(), include_simulated=True, exclude_setup=case.setup_id
        )
        assert len(others) == len(everything) - 1


def test_memory_keys_are_stable() -> None:
    import uuid

    key = uuid.UUID(int=1)
    assert memory.memory_key(key) == f"mem-{key}"
