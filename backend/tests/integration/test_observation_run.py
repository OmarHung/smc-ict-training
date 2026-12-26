"""旁觀模擬交易：每個新的 Setup 在到期之前判斷一次，而且完全不影響帳戶。"""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import AgentRun, AgentStepRecord, MemoryEpisode, ReviewSet, TradingAccount
from app.modules.agents.types import EvidenceSource
from app.modules.llm.provider import LLMError
from app.modules.llm.types import TokenPrices
from app.services import observation_run
from app.services.observation_run import MAX_FAILURES, MISSED
from app.services.observation_score import observation_score
from app.services.observations import (
    ObservationConflictError,
    ObservationNotFoundError,
    resume_observation,
    stop_observation,
)
from app.services.paper_sessions import PaperStatus
from tests.fixtures.agents import ScriptedProvider
from tests.fixtures.job_locks import held_by_a_worker
from tests.fixtures.memory import SCRIPTED
from tests.fixtures.observation import DECISIVE, NOW, look, new_observation
from tests.fixtures.paper_db import ReplayFeed, at, seed_market, start_session, stored, tick
from tests.fixtures.review_db import runs_of

pytestmark = pytest.mark.integration
Market = tuple[TradingAccount, ReplayFeed]


@pytest.fixture
def market(db_session: Session, settings: Settings) -> Market:
    """帳戶處理到 `DECISIVE`：最新的 Setup 剛成立，還沒有成交。"""
    _, feed = seed_market(db_session, settings)
    account = start_session(db_session)
    tick(db_session, account, feed, DECISIVE)
    return account, feed


def judged(session: Session, record: ReviewSet) -> list[AgentRun]:
    return [run for run in runs_of(session, record) if run.reason != MISSED]


class TestJudging:
    def test_each_new_setup_is_judged_once_before_it_expires(
        self, db_session: Session, market: Market
    ) -> None:
        account, _ = market
        record = new_observation(db_session, account)

        assert look(db_session, record) == "judged"
        runs = runs_of(db_session, record)
        signals = {row["setup_id"]: row for row in stored(db_session, account)["signals"]}

        assert {run.setup_id for run in runs} == set(signals)
        assert {run.as_of for run in judged(db_session, record)} == {
            at(hours=23, minutes=30),
            DECISIVE,
        }
        for run in runs:
            assert run.as_of == signals[run.setup_id]["detected_at"]
        assert record.setup_count == len(runs) == sum((record.outcome_counts or {}).values())
        assert record.prompt_digest and record.tool_version and record.knowledge_digest
        assert record.status == "observing" and record.attempts == 0

        provider = ScriptedProvider()
        assert look(db_session, record, provider=provider) == "idle"
        assert not provider.requests and len(runs_of(db_session, record)) == len(runs)

    def test_expired_setups_are_recorded_as_missed_without_asking(
        self, db_session: Session, market: Market
    ) -> None:
        record = new_observation(db_session, market[0])

        def refuse() -> ScriptedProvider:
            raise AssertionError("不應該建立 provider")

        options = observation_run.ObservationOptions(max_bars=1, clock=lambda: at(days=2))
        found = observation_run.observe(db_session, record.id, provider_for=refuse, options=options)

        assert found == "judged"
        runs = runs_of(db_session, record)
        assert runs and {(run.outcome, run.reason) for run in runs} == {("abstain", MISSED)}
        assert observation_score(db_session, record)["missed_count"] == len(runs)

    def test_setups_from_before_the_observation_are_ignored(
        self, db_session: Session, market: Market
    ) -> None:
        record = new_observation(db_session, market[0], since=DECISIVE)

        look(db_session, record)

        assert [run.as_of for run in runs_of(db_session, record)] == [DECISIVE]

    def test_the_account_is_exactly_what_it_would_have_been(
        self, db_session: Session, market: Market
    ) -> None:
        account, feed = market
        record = new_observation(db_session, account)
        before = stored(db_session, account)

        look(db_session, record)

        assert stored(db_session, account) == before
        result = tick(db_session, account, feed, at(days=1, hours=4))
        assert result.outcome.value == "advanced"  # 重算與已存的歷史一致
        # 結果由部位記進記憶，旁觀不重複記
        assert not db_session.scalar(
            select(func.count()).where(MemoryEpisode.agent_run_id.is_not(None))
        )

    def test_the_llm_sees_history_from_before_the_account_started(
        self, db_session: Session, market: Market, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = []
        original = observation_run.review_one

        def spy(reviewer, record, context, run_id):  # type: ignore[no-untyped-def]
            seen.append(context)
            return original(reviewer, record, context, run_id)

        monkeypatch.setattr(observation_run, "review_one", spy)
        account, _ = market
        look(db_session, new_observation(db_session, account, since=DECISIVE))

        (context,) = seen
        assert any(sample.setup.detected_at < account.started_at for sample in context.samples)
        assert context.as_of == DECISIVE
        assert context.snapshot.to_dict()["as_of"] == DECISIVE.isoformat()

    def test_disabled_memory_is_not_loaded(self, db_session: Session, market: Market) -> None:
        record = new_observation(
            db_session, market[0], since=DECISIVE, disabled_sources=[EvidenceSource.MEMORY]
        )
        assert look(db_session, record) == "judged"
        assert record.disabled_sources == ["memory"]


class TestStopping:
    def test_token_limit_stops_the_observation(self, db_session: Session, market: Market) -> None:
        record = new_observation(
            db_session, market[0], identity=SCRIPTED, max_total_tokens=1, since=at(hours=23)
        )
        prices = TokenPrices(1.0, 1.0, 1.0, 1.0)
        look(db_session, record, provider=ScriptedProvider(), prices=prices)

        assert record.status == "stopped" and "token" in (record.error_message or "")
        assert record.finished_at is not None and record.estimated_cost_usd
        assert len(judged(db_session, record)) == 1

    def test_setup_limit_stops_the_observation(self, db_session: Session, market: Market) -> None:
        record = new_observation(db_session, market[0], max_setups=1, since=at(hours=23))
        look(db_session, record)
        assert record.status == "stopped" and "1 個 Setup" in (record.error_message or "")
        assert len(judged(db_session, record)) == 1

    def test_stops_after_the_account_ends(self, db_session: Session, market: Market) -> None:
        account, _ = market
        record = new_observation(db_session, account, since=DECISIVE)
        account.status = PaperStatus.STOPPED.value
        account.stopped_at = NOW
        db_session.flush()

        assert look(db_session, record) == "judged"

        assert record.status == "stopped" and record.error_message is None
        assert len(runs_of(db_session, record)) == 1
        assert look(db_session, record) == "stopped"

    def test_a_setup_that_expires_while_waiting_is_left_for_the_next_look(
        self, db_session: Session, market: Market
    ) -> None:
        record = new_observation(db_session, market[0], since=DECISIVE)
        times = iter([NOW, NOW, at(days=2)])
        look(db_session, record, clock=lambda: next(times))
        assert runs_of(db_session, record) == []

        look(db_session, record, now=at(days=2))
        assert [run.reason for run in runs_of(db_session, record)] == [MISSED]

    def test_stopping_between_two_setups_takes_effect(
        self, db_session: Session, market: Market
    ) -> None:
        record = new_observation(db_session, market[0], since=at(hours=23))

        class StopsAfterFirst(ScriptedProvider):
            name, model = "offline", "offline-rules-1"

            def generate(self, request, *, timeout_seconds):  # type: ignore[no-untyped-def]
                if not self.requests:
                    stop_observation(db_session, record.id)
                return super().generate(request, timeout_seconds=timeout_seconds)

        look(db_session, record, provider=StopsAfterFirst())

        assert record.status == "stopped" and len(runs_of(db_session, record)) == 1


class TestFailures:
    def test_repeated_failures_stop_until_resumed(
        self, db_session: Session, market: Market
    ) -> None:
        account, _ = market
        record = new_observation(db_session, account, identity=SCRIPTED, since=DECISIVE)
        broken = ScriptedProvider(error=LLMError("金鑰無效", code="auth", is_fatal=True))

        for attempt in range(1, MAX_FAILURES):
            assert look(db_session, record, provider=broken) == "error"
            assert (record.status, record.attempts) == ("observing", attempt)
        look(db_session, record, provider=broken)
        assert record.status == "failed" and "金鑰無效" in (record.error_message or "")
        assert look(db_session, record, provider=broken) == "failed"

        resume_observation(db_session, record.id)
        assert look(db_session, record, provider=ScriptedProvider()) == "judged"
        assert (record.status, record.attempts, record.error_message) == ("observing", 0, None)
        with pytest.raises(ObservationConflictError, match="只有失敗"):
            resume_observation(db_session, record.id)

    def test_unexpected_errors_do_not_leak_details(
        self, db_session: Session, market: Market
    ) -> None:
        record = new_observation(db_session, market[0], identity=SCRIPTED, since=DECISIVE)

        def broken() -> ScriptedProvider:
            raise RuntimeError("secret detail")

        options = observation_run.ObservationOptions(max_bars=10**6, clock=lambda: NOW)
        observation_run.observe(db_session, record.id, provider_for=broken, options=options)

        db_session.refresh(record)
        assert "RuntimeError" in (record.error_message or "")
        assert "secret" not in (record.error_message or "")

    @pytest.mark.parametrize("column", ["model", "prompt_digest"])
    def test_changed_versions_fail_at_once(
        self, db_session: Session, market: Market, column: str
    ) -> None:
        record = new_observation(db_session, market[0], since=DECISIVE)
        setattr(record, column, "another")
        db_session.commit()

        assert look(db_session, record) == "error"

        assert record.status == "failed" and "建立新的旁觀" in (record.error_message or "")
        assert runs_of(db_session, record) == []

    def test_changed_strategy_engine_fails_at_once(
        self, db_session: Session, market: Market, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = new_observation(db_session, market[0], since=DECISIVE)

        def changed(*_: object) -> None:
            raise ValueError("版本不同")

        monkeypatch.setattr(observation_run, "account_spec", changed)
        look(db_session, record)
        assert record.status == "failed" and "版本不同" in (record.error_message or "")

    def test_setups_that_no_longer_match_the_ledger_are_not_judged(
        self, db_session: Session, market: Market, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = new_observation(db_session, market[0], identity=SCRIPTED, since=DECISIVE)
        original = observation_run.detect

        def shifted(spec, source, check, **options):  # type: ignore[no-untyped-def]
            earlier = spec.end - timedelta(hours=1)
            return original(
                observation_run.replace(spec, end=earlier),
                source,
                check,
                **{**options, "includes_end": False},
            )

        monkeypatch.setattr(observation_run, "detect", shifted)
        provider = ScriptedProvider()
        look(db_session, record, provider=provider)
        assert "不一致" in (record.error_message or "") and not provider.requests

    def test_only_one_executor(self, db_session: Session, market: Market) -> None:
        record = new_observation(db_session, market[0])
        with held_by_a_worker(record.id):
            assert look(db_session, record) == "busy"


class TestLifecycle:
    def test_one_observation_per_running_account(self, db_session: Session, market: Market) -> None:
        account, _ = market
        record = new_observation(db_session, account)
        with pytest.raises(ObservationConflictError, match="已經有"):
            new_observation(db_session, account)
        stop_observation(db_session, record.id)
        with pytest.raises(ObservationConflictError, match="已經停止"):
            stop_observation(db_session, record.id)
        new_observation(db_session, account)

        account.status = PaperStatus.STOPPED.value
        account.stopped_at = NOW
        db_session.flush()
        with pytest.raises(ObservationConflictError, match="進行中"):
            new_observation(db_session, account)
        with pytest.raises(ObservationNotFoundError):
            stop_observation(db_session, uuid.uuid4())


class TestScore:
    def test_compares_following_the_llm_with_taking_every_trade(
        self, db_session: Session, market: Market
    ) -> None:
        account, feed = market
        record = new_observation(db_session, account, since=at(hours=23))
        look(db_session, record)
        assert observation_score(db_session, record)["trading"] is None
        tick(db_session, account, feed, at(days=1, hours=2))
        closed = [p for p in stored(db_session, account)["positions"] if p["r_net"] is not None]

        # 測試的行情在過去：把判斷的時刻放回成交之前，並把其中一筆改成核准
        runs = {run.setup_id: run for run in runs_of(db_session, record)}
        for run in runs.values():
            run.outcome = "abstain"
            run.created_at = run.as_of
            if not db_session.scalar(select(func.count()).where(AgentStepRecord.run_id == run.id)):
                db_session.add(_step(run))
        wins = [p for p in closed if p["setup_id"] in runs]
        assert len(wins) == 2
        approved = max(wins, key=lambda item: item["r_net"])
        runs[approved["setup_id"]].outcome = "approve"
        db_session.flush()

        score = observation_score(db_session, record)["trading"]
        assert score["setup_count"] == 2
        assert score["reviews"][0]["approved_count"] == 1
        assert score["reviews"][0]["vs_take_none"]["mean"] == pytest.approx(approved["r_net"] / 2)
        assert score["reviews"][0]["vs_take_all"]["conclusion"] == "not_evidence"
        record.is_simulated = False
        real = observation_score(db_session, record)["trading"]["reviews"][0]
        assert real["vs_take_all"]["conclusion"] == "insufficient_data"

        # 出場之後才存下來的判斷不算
        runs[approved["setup_id"]].created_at = approved["exit_time"]
        db_session.flush()
        assert observation_score(db_session, record)["trading"]["setup_count"] == 1


def _step(run: AgentRun) -> AgentStepRecord:
    return AgentStepRecord(
        run_id=run.id,
        position=0,
        role="single",
        status="completed",
        attempts=1,
        prompt_digest="x",
        transcript=[],
        usage={},
        duration_ms=1.0,
    )
