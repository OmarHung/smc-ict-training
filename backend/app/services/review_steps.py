"""審查一個 Setup 的共用步驟，給兩種工作使用：

- `review_run`：審查一段歷史範圍。
- `observation_run`：旁觀一個模擬帳戶。
"""

import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.jsonable import json_safe, storable
from app.core.timeframes import Timeframe
from app.models import AgentRun, AgentStepRecord, ReviewSet, ToolCallRow
from app.modules.agents.orchestrator import ReviewRecord, review_setup
from app.modules.agents.prompts import PromptBundle
from app.modules.agents.runner import RunLimits
from app.modules.agents.types import EvidenceSource, Outcome, Pipeline, RunState, Verdict
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.signals import SymbolSignals, generate_signals
from app.modules.backtesting.types import Signal
from app.modules.datasets.builder import LabelSettings, Sample, build_symbol
from app.modules.knowledge.index import KnowledgeIndex
from app.modules.llm.provider import LLMProvider
from app.modules.llm.types import Usage
from app.modules.memory.index import MemoryIndex
from app.modules.setups.types import SetupStatus
from app.modules.tool_gateway.context import ReviewContext, SetupPredictor
from app.modules.tool_gateway.snapshot import MarketSnapshot, record_snapshots
from app.services.backtest_models import LoadedModel, score_signals
from app.services.backtest_source import MarketSource
from app.services.job_runner import utc_now
from app.services.knowledge import load_index
from app.services.llm_usage import add_usage, usage_of
from app.services.memory import load_memory, review_episode
from app.services.review_jobs import ReviewJobError

MAX_REASON_CHARS = 100


@dataclass(frozen=True, slots=True, eq=False)
class RegisteredPredictor:
    """回測設定裡的模型，包成工具可以使用的樣子。"""

    model: LoadedModel

    @property
    def model_id(self) -> str:
        return str(self.model.model_id)

    @property
    def name(self) -> str:
        return self.model.name

    @property
    def task(self) -> str:
        return self.model.task.value

    @property
    def out_of_sample_from(self) -> datetime | None:
        return self.model.out_of_sample_from

    def predict(self, signal: Signal) -> float | None:
        scores, _ = score_signals(self.model, [signal])
        return scores.scores.get(signal.setup.setup_id)


@dataclass(frozen=True, slots=True, eq=False)
class Reviewer:
    """整份審查共用的東西。"""

    spec: BacktestSpec
    pipeline: Pipeline
    provider: LLMProvider
    prompts: PromptBundle
    knowledge: KnowledgeIndex
    memory: MemoryIndex
    predictors: Mapping[str, SetupPredictor]
    limits: RunLimits


def pin_versions(record: ReviewSet, versions: Mapping[str, str]) -> None:
    """第一次執行時記下版本；之後只要有任何一個不同就不接著做。"""
    names = {
        "prompt_digest": "prompt",
        "knowledge_digest": "知識庫",
        "tool_version": "工具",
        "source_data_version": "市場資料",
    }
    for column, current in versions.items():
        stored = getattr(record, column)
        if stored is not None and stored != current:
            raise ReviewJobError(
                f"{names[column]}在上次執行之後改變了，不能接著做：同一份審查會混到不同條件下的結論。"
                "請建立新的審查"
            )
        setattr(record, column, current)


def detect(
    spec: BacktestSpec,
    source: MarketSource,
    check: Callable[[], None],
    *,
    includes_end: bool = False,
) -> tuple[SymbolSignals, dict[Timeframe, Sequence]]:
    needed = {*spec.engine_timeframes, spec.regime.timeframe}
    series = {name: bars for name, bars in source.data.series.items() if name in needed}
    found = generate_signals(
        source.symbol,
        series,
        spec=spec,
        funding=source.data.funding,
        tick=check,
        includes_end=includes_end,
    )
    return found, series


def label_settings(spec: BacktestSpec) -> LabelSettings:
    """歷史統計用的標籤：撮合規則與成本由回測的設定推得。"""
    execution = spec.execution
    lower = {
        timeframe: execution.timeframe
        for timeframe in spec.trigger_timeframes
        if execution.timeframe.seconds < timeframe.seconds
    }
    return LabelSettings(
        fill_rule=execution.fill_rule,
        cost_per_side_pct=execution.taker_fee_pct + execution.taker_slip * 100.0,
        max_holding_bars=execution.max_holding_bars,
        lower_timeframes=lower,
    )


def history_start(spec: BacktestSpec) -> datetime:
    """歷史統計從哪裡開始：暖機的後半段。

    只用 `start` 之後的話，範圍開頭的 Setup 幾乎沒有歷史，每次都是「沒有證據」。
    前半段留給結構與指標就緒。統計仍然只看每個 Setup 當下已經有結果的樣本。
    """
    return spec.warmup_start + (spec.start - spec.warmup_start) / 2


def valid_signals(found: SymbolSignals) -> list[Signal]:
    return [item for item in found.signals if item.setup.status is SetupStatus.VALID]


@dataclass(frozen=True, slots=True, eq=False)
class History:
    """歷史統計用的樣本，從 `start` 開始收集。"""

    start: datetime
    samples: Sequence[Sample]


def collect_history(
    spec: BacktestSpec, source: MarketSource, start: datetime, check: Callable[[], None]
) -> History:
    built = build_symbol(
        source.symbol,
        source.data.series,
        definitions=spec.definitions,
        configs=spec.smc_configs,
        regime=spec.regime,
        label=label_settings(spec),
        start=start,
        end=spec.end,
        funding=source.data.funding,
        tick=check,
    )
    return History(start, built.samples)


def contexts(
    reviewer: Reviewer,
    source: MarketSource,
    found: SymbolSignals,
    series: Mapping[Timeframe, Sequence],
    pending: Sequence[Signal],
    history: History,
    check: Callable[[], None],
) -> Callable[[Signal], ReviewContext]:
    spec = reviewer.spec
    moments = {signal.setup.detected_at for signal in pending}
    snapshots: dict[datetime, MarketSnapshot] = record_snapshots(
        source.symbol, series, spec.smc_configs, moments, tick=check
    )
    invalidations = {item.setup_id: item for item in found.invalidations}

    def context(signal: Signal) -> ReviewContext:
        return ReviewContext(
            signal=signal,
            snapshot=snapshots[signal.setup.detected_at],
            spec=spec,
            contract=source.contract,
            signals=found.signals,
            invalidations=invalidations,
            samples=history.samples,
            history_start=history.start,
            knowledge=reviewer.knowledge,
            memory=reviewer.memory,
            predictors=reviewer.predictors,
        )

    return context


def store_review(
    session: Session,
    record: ReviewSet,
    context: ReviewContext,
    review: ReviewRecord,
    *,
    records_episode: bool = True,
) -> None:
    """`records_episode`：把結論與標籤的結果記成案例。模擬交易的結果另外由部位記錄，不重複記。"""
    setup = context.signal.setup
    run = AgentRun(
        id=uuid.UUID(review.run_id),
        review_set_id=record.id,
        setup_id=setup.setup_id,
        symbol=setup.symbol,
        as_of=context.as_of,
        snapshot_id=context.snapshot.snapshot_id,
        snapshot=context.snapshot.to_dict(),
        run_context=json_safe(dict(review.run_context)),
        outcome=review.verdict.outcome.value,
        reason=review.verdict.reason[:MAX_REASON_CHARS],
        detail=storable(review.verdict.detail),
        states=[state.value for state in review.states],
        total_tokens=review.usage.total_tokens,
        created_at=utc_now(),  # 不用資料庫的 now()：那是交易開始的時刻，早於 LLM 回答
    )
    session.add(run)
    session.flush()
    is_recorded = records_episode and not review.is_skipped
    episode = review_episode(record, run, context) if is_recorded else None
    if episode is not None:
        session.add(episode)
    session.add_all(
        AgentStepRecord(
            run_id=uuid.UUID(review.run_id),
            position=position,
            role=step.role,
            status=step.status.value,
            attempts=step.attempts,
            model=step.model,
            prompt_digest=step.prompt_digest,
            report=storable(step.report.to_dict()) if step.report else None,
            error_code=step.error_code,
            error_detail=storable(step.error_detail),
            transcript=storable(step.transcript),
            usage=asdict(step.usage),
            duration_ms=step.duration_ms,
        )
        for position, step in enumerate(review.steps)
    )
    session.add_all(
        ToolCallRow(
            run_id=uuid.UUID(review.run_id),
            sequence=call.sequence,
            role=call.role,
            tool=storable(call.tool),
            status=call.result.status.value,
            arguments=storable(call.arguments),
            result=storable(call.result.to_dict()),
            latency_ms=call.latency_ms,
        )
        for call in review.tool_calls
    )
    add_usage(record, review.usage)


def review_one(
    reviewer: Reviewer, record: ReviewSet, context: ReviewContext, run_id: str
) -> ReviewRecord:
    remaining = record.max_total_tokens - usage_of(record).total_tokens
    if remaining <= 0:
        detail = "整份審查的 token 預算已經用完，沒有審查這個 Setup"
        verdict = Verdict(Outcome.ABSTAIN, "total_token_budget", detail)
        return ReviewRecord(run_id, verdict, (RunState.ABSTAINED,), (), (), Usage(), {})
    per_run = min(remaining, reviewer.limits.max_tokens_per_run)
    return review_setup(
        context,
        reviewer.provider,
        reviewer.prompts,
        run_id=run_id,
        pipeline=reviewer.pipeline,
        limits=replace(reviewer.limits, max_tokens_per_run=per_run),
    )


def outcome_counts(session: Session, record: ReviewSet) -> dict[str, int]:
    rows = session.execute(
        select(AgentRun.outcome, func.count())
        .where(AgentRun.review_set_id == record.id)
        .group_by(AgentRun.outcome)
    )
    return dict(sorted(Counter({outcome: count for outcome, count in rows}).items()))


def knowledge_for(session: Session, record: ReviewSet) -> KnowledgeIndex:
    is_disabled = EvidenceSource.KNOWLEDGE.value in record.disabled_sources
    return KnowledgeIndex(()) if is_disabled else load_index(session)


def memory_for(session: Session, record: ReviewSet, cutoff: datetime) -> MemoryIndex:
    if EvidenceSource.MEMORY.value in record.disabled_sources:
        return MemoryIndex()
    return load_memory(session, cutoff=cutoff, include_simulated=record.is_simulated)
