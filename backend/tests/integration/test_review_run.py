"""LLM 審查工作與回測重播：真實測試資料庫、真實的規則引擎，provider 是假的。"""

from datetime import timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import REPO_ROOT, Settings
from app.core.jobs import JobStatus
from app.core.jsonable import storable
from app.models import (
    AgentStepRecord,
    AuditLog,
    BacktestTrade,
    FundingRateRecord,
    ReviewSet,
    ToolCallRow,
    TradingSymbol,
)
from app.modules.agents.types import EvidenceSource, Outcome, Pipeline
from app.modules.llm.provider import LLMError
from app.modules.llm.types import TokenPrices, Usage
from app.services import review_run
from app.services.backtest_jobs import BASELINE_VARIANT, BacktestJobError
from app.services.job_runner import utc_now
from app.services.knowledge import approve_source, ingest_source
from app.services.review_jobs import ProviderIdentity, ReviewJobError
from app.services.review_replay import OFFLINE_NOTE, UNKNOWN_CUTOFF_NOTE
from scripts.seed_knowledge import DOCUMENTS, draft_of
from tests.fixtures.agents import ScriptedProvider
from tests.fixtures.backtest_db import execute, make_backtest_spec, new_backtest, results_of
from tests.fixtures.evaluation import READ_EVERYTHING
from tests.fixtures.review_db import (
    execute_review,
    new_review,
    runs_of,
    spec_with_review,
    store_bitcoin,
)

pytestmark = pytest.mark.integration
SCRIPTED = ProviderIdentity("scripted", "scripted-1", None, False, None)
PRICES = TokenPrices(4.0, 20.0, 0.2, 5.0)


@pytest.fixture
def bitcoin(db_session: Session, settings: Settings) -> TradingSymbol:
    return store_bitcoin(db_session, settings)


class FailsAfter(ScriptedProvider):
    """回答幾次之後金鑰就失效。"""

    def __init__(self, calls: int) -> None:
        super().__init__()
        self._left = calls

    def generate(self, request, *, timeout_seconds):  # type: ignore[no-untyped-def]
        if self._left <= 0:
            raise LLMError("LLM 金鑰無效", code="auth", is_fatal=True)
        self._left -= 1
        return super().generate(request, timeout_seconds=timeout_seconds)


class TestRun:
    def test_every_valid_setup_gets_one_complete_record(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        record = execute_review(db_session, new_review(db_session, pipeline=Pipeline.MULTI_AGENT))

        runs = runs_of(db_session, record)
        assert record.status == JobStatus.SUCCEEDED.value
        assert record.setup_count == len(runs) > 0
        assert record.outcome_counts is not None
        assert sum(record.outcome_counts.values()) == len(runs)
        assert record.outcome_counts.get(Outcome.APPROVE.value, 0) > 0
        assert None not in (
            record.prompt_digest,
            record.knowledge_digest,
            record.tool_version,
            record.source_data_version,
        )
        approved = next(run for run in runs if run.outcome == Outcome.APPROVE.value)
        steps = db_session.scalars(
            select(AgentStepRecord).where(AgentStepRecord.run_id == approved.id)
        ).all()
        calls = db_session.scalars(
            select(ToolCallRow).where(ToolCallRow.run_id == approved.id)
        ).all()
        assert len(steps) == 8
        assert calls and {call.status for call in calls} == {"ok"}

    def test_offline_run_has_no_cost(self, db_session: Session, bitcoin: TradingSymbol) -> None:
        record = execute_review(db_session, new_review(db_session), prices=PRICES)

        assert record.is_simulated
        assert record.estimated_cost_usd is None

    def test_cost_is_estimated_from_the_recorded_usage(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        record = execute_review(
            db_session,
            new_review(db_session, identity=SCRIPTED),
            ScriptedProvider(usage=Usage(1000, 100)),
            prices=PRICES,
        )

        assert record.input_tokens > 0
        expected = (record.input_tokens * 4 + record.output_tokens * 20) / 1_000_000
        assert record.estimated_cost_usd == pytest.approx(expected)

    def test_too_many_setups_stop_before_the_first_call(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        provider = ScriptedProvider()
        record = new_review(db_session, identity=SCRIPTED, max_setups=1)

        with pytest.raises(ReviewJobError, match="超過這份審查的上限"):
            execute_review(db_session, record, provider)

        assert provider.requests == []
        assert record.status == JobStatus.FAILED.value

    def test_setups_after_the_token_budget_abstain_without_a_call(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        record = new_review(db_session, identity=SCRIPTED, max_total_tokens=250)

        execute_review(db_session, record, ScriptedProvider(usage=Usage(100, 10)))

        skipped = [run for run in runs_of(db_session, record) if run.reason == "total_token_budget"]
        assert skipped
        assert {run.outcome for run in skipped} == {Outcome.ABSTAIN.value}
        assert {run.total_tokens for run in skipped} == {0}

    def test_text_the_database_cannot_store_is_cleaned(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        def edit(role: str, report: dict) -> dict:  # type: ignore[type-arg]
            return {**report, "summary": "有\x00空字元與\ud800代理字元"}

        record = new_review(db_session, identity=SCRIPTED)

        execute_review(db_session, record, ScriptedProvider(edit=edit))

        assert record.status == JobStatus.SUCCEEDED.value


class TestRetry:
    def test_fatal_error_keeps_progress_and_retry_continues(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        record = new_review(db_session, identity=SCRIPTED)
        with pytest.raises(ReviewJobError, match="金鑰無效"):
            execute_review(db_session, record, FailsAfter(4))
        kept = {run.setup_id: run.id for run in runs_of(db_session, record)}
        spent = record.input_tokens
        assert kept and spent > 0
        reopen_for_retry(db_session, record)

        execute_review(db_session, record, ScriptedProvider())

        after = {run.setup_id: run.id for run in runs_of(db_session, record)}
        assert record.status == JobStatus.SUCCEEDED.value
        assert len(after) == record.setup_count > len(kept)
        assert kept.items() <= after.items()
        assert record.input_tokens > spent

    def test_changed_prompts_refuse_to_continue(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        record = new_review(db_session, identity=SCRIPTED)
        with pytest.raises(ReviewJobError):
            execute_review(db_session, record, FailsAfter(4))
        reopen_for_retry(db_session, record)
        record.prompt_digest = "0" * 64
        db_session.commit()

        with pytest.raises(ReviewJobError, match="prompt在上次執行之後改變了"):
            execute_review(db_session, record, ScriptedProvider())

    def test_time_limit_stops_and_can_be_retried(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        record = new_review(db_session)

        with pytest.raises(ReviewJobError, match="超過時間上限"):
            execute_review(db_session, record, time_limit_seconds=0.0)

        assert record.status == JobStatus.FAILED.value

    @pytest.mark.parametrize(
        ("identity", "message"),
        [
            (ProviderIdentity("anthropic", "claude-x", "high", False, None), "claude-x"),
            (ProviderIdentity("scripted", "scripted-1", "high", False, None), "effort"),
        ],
    )
    def test_another_provider_or_effort_is_refused(
        self,
        db_session: Session,
        bitcoin: TradingSymbol,
        identity: ProviderIdentity,
        message: str,
    ) -> None:
        provider = ScriptedProvider()
        with pytest.raises(ReviewJobError, match=message):
            execute_review(db_session, new_review(db_session, identity=identity), provider)
        assert provider.requests == []


def reopen_for_retry(session: Session, record: ReviewSet) -> None:
    record.status = JobStatus.PENDING.value
    record.error_message = None
    record.finished_at = None
    session.commit()


class TestCreate:
    def test_reviewed_spec_cannot_reference_reviews(self, db_session: Session) -> None:
        record = new_review(db_session)
        with pytest.raises(ValueError, match="llm_reviews"):
            new_review(db_session, spec_with_review(record))


class TestReplay:
    def test_hybrid_only_trades_what_the_review_approved(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        review = execute_review(db_session, new_review(db_session))
        approved = {
            run.setup_id
            for run in runs_of(db_session, review)
            if run.outcome == Outcome.APPROVE.value
        }

        job = execute(db_session, new_backtest(db_session, spec_with_review(review)))

        results = {item.variant: item for item in results_of(db_session, job)}
        assert set(results) == {BASELINE_VARIANT, f"llm:{review.id}"}
        hybrid = results[f"llm:{review.id}"]
        traded = set(
            db_session.scalars(
                select(BacktestTrade.setup_id).where(BacktestTrade.result_id == hybrid.id)
            )
        )
        assert traded and traded <= approved
        assert not hybrid.is_baseline
        assert hybrid.model_id is None
        assert hybrid.review_set_id == review.id
        assert OFFLINE_NOTE in hybrid.metrics["warnings"]
        assert hybrid.comparison["verdict"] == "insufficient_data"

    def test_baseline_is_identical_with_and_without_a_review(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        review = execute_review(db_session, new_review(db_session))
        plain = execute(db_session, new_backtest(db_session))
        hybrid = execute(db_session, new_backtest(db_session, spec_with_review(review)))

        (before,) = results_of(db_session, plain)
        after = {item.variant: item for item in results_of(db_session, hybrid)}

        assert after[BASELINE_VARIANT].checksum == before.checksum

    def test_replaying_twice_gives_the_same_checksums(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        review = execute_review(db_session, new_review(db_session))
        jobs = [
            execute(db_session, new_backtest(db_session, spec_with_review(review)))
            for _ in range(2)
        ]

        first, second = (
            {item.variant: item.checksum for item in results_of(db_session, job)} for job in jobs
        )

        assert first == second

    def test_llm_without_a_declared_cutoff_gets_no_verdict(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        review = execute_review(
            db_session, new_review(db_session, identity=SCRIPTED), ScriptedProvider()
        )
        job = execute(db_session, new_backtest(db_session, spec_with_review(review)))

        hybrid = next(item for item in results_of(db_session, job) if item.review_set_id)
        assert UNKNOWN_CUTOFF_NOTE in hybrid.metrics["warnings"]
        assert hybrid.comparison["verdict"] == "insufficient_data"

    def test_changed_market_data_is_refused(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        review = execute_review(db_session, new_review(db_session))
        db_session.execute(
            update(FundingRateRecord)
            .where(FundingRateRecord.symbol_id == bitcoin.id)
            .values(funding_rate=0.0002)
        )
        db_session.commit()

        with pytest.raises(BacktestJobError, match="市場資料與現在的不同"):
            execute(db_session, new_backtest(db_session, spec_with_review(review)))

    def test_unfinished_or_different_review_is_refused(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        pending = new_review(db_session)
        with pytest.raises(BacktestJobError, match="還沒有成功完成"):
            execute(db_session, new_backtest(db_session, spec_with_review(pending)))

        done = execute_review(db_session, pending)
        other = spec_with_review(done, end=make_backtest_spec().end - timedelta(hours=1))
        with pytest.raises(BacktestJobError, match="另一份設定"):
            execute(db_session, new_backtest(db_session, other))


def test_review_never_writes_an_audit_entry_or_a_trade_itself(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    before = len(db_session.scalars(select(BacktestTrade.id)).all())
    execute_review(db_session, new_review(db_session))

    assert len(db_session.scalars(select(BacktestTrade.id)).all()) == before
    assert not db_session.scalars(select(AuditLog).where(AuditLog.action.like("agents.%"))).all()


def test_storable_keeps_structure() -> None:
    value = {"a\x00": ["x\x00", 1, None, ("y",)]}
    assert storable(value) == {"a": ["x", 1, None, ["y"]]}


def test_statistics_include_history_from_before_the_range(
    db_session: Session, bitcoin: TradingSymbol
) -> None:
    """範圍開頭的 Setup 也要看得到之前已經有結果的歷史（試跑時樣本是 0～2 筆）。"""
    base = make_backtest_spec()
    late = base.end - timedelta(days=1)
    spec = make_backtest_spec(start=late)
    record = execute_review(db_session, new_review(db_session, spec))

    calls = db_session.scalars(
        select(ToolCallRow)
        .where(ToolCallRow.tool == "get_setup_statistics")
        .order_by(ToolCallRow.id)
    ).all()
    data = [call.result["data"] for call in calls]
    assert record.setup_count and data
    starts = {item["history_start"] for item in data}
    assert starts == {review_run._history_start(spec).isoformat()}
    assert review_run._history_start(spec) < late
    # 第一個審查的 Setup 之前，範圍內還沒有任何 Setup：看得到的都是 start 之前的歷史
    assert data[0]["sample_count"] > 0
    assert data[0]["filled_count"] > 0


class TestDisabledSources:
    """關掉的來源查不到任何內容；工具本身還在。"""

    @staticmethod
    def searched(session: Session, record: ReviewSet) -> dict[str, int]:
        """每個檢索工具一共回傳了幾筆。"""
        counts = {"search_knowledge": 0, "search_memory": 0}
        stmt = select(ToolCallRow).where(
            ToolCallRow.run_id.in_([run.id for run in runs_of(session, record)]),
            ToolCallRow.tool.in_(counts),
        )
        for call in session.scalars(stmt):
            assert call.status == "ok"
            data = call.result["data"]
            counts[call.tool] += len(data.get("chunks", data.get("episodes", ())))
        return counts

    def test_only_the_disabled_source_is_empty(
        self, db_session: Session, bitcoin: TradingSymbol
    ) -> None:
        source = ingest_source(db_session, draft_of(DOCUMENTS[1], REPO_ROOT), actor="tester")
        approve_source(db_session, source.id, actor="tester")
        execute_review(db_session, new_review(db_session, identity=SCRIPTED), ScriptedProvider())

        def run(*disabled: EvidenceSource) -> dict[str, int]:
            record = new_review(db_session, identity=SCRIPTED, disabled_sources=disabled)
            # 測試在同一個交易裡，資料庫的 now() 不會前進：建立的時刻要晚於前一份審查的案例
            record.created_at = utc_now()
            db_session.commit()
            execute_review(db_session, record, ScriptedProvider(tool_calls=READ_EVERYTHING))
            return self.searched(db_session, record)

        everything = run()
        no_memory = run(EvidenceSource.MEMORY)
        no_knowledge = run(EvidenceSource.KNOWLEDGE)

        assert everything["search_knowledge"] > 0 and everything["search_memory"] > 0
        assert no_memory["search_memory"] == 0
        assert no_memory["search_knowledge"] == everything["search_knowledge"]
        assert no_knowledge["search_knowledge"] == 0
        assert no_knowledge["search_memory"] > 0
