"""LLM 審查的執行（在 worker 內以同步方式進行）。

1. 還原設定，確認 LLM、prompt、知識庫、工具與市場資料的版本——重試時必須與第一次相同，
   否則同一份審查會混到不同條件下的結論。
2. 偵測 Setup（與回測同一段程式），找出規則引擎認定成立的那些。
3. 在每個 Setup 成立的時刻記下市場快照，執行 Agent，**逐個 commit**。

與回測不同，做到一半失敗時已經完成的 Setup 會保留：LLM 的呼叫要花錢，重試從停下來的地方接著做。
審查沒有成功完成之前，回測不能引用它。
"""

import logging
import time
import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.jsonable import json_safe
from app.core.timeframes import Timeframe
from app.models import AgentRun, AgentStepRecord, ReviewSet, ToolCallRow
from app.modules.agents.orchestrator import ReviewRecord, review_setup
from app.modules.agents.prompts import PromptBundle, load_prompts
from app.modules.agents.runner import RunLimits
from app.modules.agents.types import Outcome, Pipeline, RunState, Verdict
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.signals import SymbolSignals, generate_signals
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.backtesting.types import Signal
from app.modules.datasets.builder import LabelSettings, build_symbol
from app.modules.knowledge.index import KnowledgeIndex
from app.modules.llm.provider import LLMError, LLMProvider
from app.modules.llm.types import TokenPrices, Usage
from app.modules.setups.types import SetupStatus
from app.modules.tool_gateway.catalog import CATALOG_VERSION
from app.modules.tool_gateway.context import ReviewContext, SetupPredictor
from app.modules.tool_gateway.snapshot import MarketSnapshot, record_snapshots
from app.services.backtest_model_rules import ModelFilterError
from app.services.backtest_models import LoadedModel, load_models, score_signals
from app.services.backtest_source import (
    BacktestSourceError,
    MarketSource,
    data_version,
    load_market_source,
    require_bar_budget,
    require_symbols,
)
from app.services.job_runner import run_job
from app.services.knowledge import load_index
from app.services.review_jobs import REVIEW_JOB, ReviewJobError

logger = logging.getLogger(__name__)

STOPPED_MESSAGE = (
    "審查超過時間上限，先停下來。已經完成的 Setup 會保留；請重試，會從停下來的地方接著做"
)
MAX_REASON_CHARS = 100


@dataclass(frozen=True, slots=True)
class ReviewOptions:
    max_bars: int
    time_limit_seconds: float | None = None
    limits: RunLimits = field(default_factory=RunLimits)
    prices: TokenPrices | None = None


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
class _Reviewer:
    """整份審查共用的東西。"""

    spec: BacktestSpec
    pipeline: Pipeline
    provider: LLMProvider
    prompts: PromptBundle
    knowledge: KnowledgeIndex
    predictors: Mapping[str, SetupPredictor]
    limits: RunLimits


def run_review(
    session: Session,
    review_set_id: uuid.UUID,
    *,
    provider: LLMProvider,
    options: ReviewOptions,
    stop_errors: tuple[type[Exception], ...] = (),
) -> ReviewSet:
    """執行一份審查。失敗時把狀態與錯誤訊息寫回，再把例外往上拋。"""

    def execute(record: ReviewSet, started: float) -> None:
        try:
            _execute(session, record, provider, options, started)
        except stop_errors as exc:
            raise ReviewJobError(STOPPED_MESSAGE) from exc
        except (BacktestSourceError, ModelFilterError) as exc:
            raise ReviewJobError(str(exc)) from exc
        except LLMError as exc:  # 只有換下一個 Setup 也一樣會失敗的錯誤才會到這裡
            raise ReviewJobError(f"{exc}。已經完成的 Setup 會保留，修正之後可以重試") from exc

    return run_job(session, REVIEW_JOB, review_set_id, execute)


# ---- 版本 ----
def _restore_spec(record: ReviewSet) -> BacktestSpec:
    try:
        spec = spec_from_dict(record.spec)
    except ValueError as exc:
        raise ReviewJobError(f"這份審查儲存的設定無法使用：{exc}") from exc
    if spec.fingerprint() != record.spec_fingerprint:
        raise ReviewJobError("這份審查儲存的設定與它的識別碼不符，無法確定原本的設定")
    return spec


def _require_same_provider(record: ReviewSet, provider: LLMProvider) -> None:
    if (provider.name, provider.model) != (record.provider, record.model):
        raise ReviewJobError(
            f"這份審查使用 {record.provider} 的 {record.model}，但 worker 目前的設定是 "
            f"{provider.name} 的 {provider.model}；請改回原本的設定，或建立新的審查"
        )
    effort = getattr(provider, "effort", None)
    if effort != record.effort:
        raise ReviewJobError(
            f"這份審查的 effort 是 {record.effort}，但 worker 目前是 {effort}；"
            "請改回原本的設定，或建立新的審查"
        )


def _pin_versions(record: ReviewSet, versions: Mapping[str, str]) -> None:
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


# ---- 準備 ----
def _detect(
    spec: BacktestSpec, source: MarketSource, check: Callable[[], None]
) -> tuple[SymbolSignals, dict[Timeframe, Sequence]]:
    needed = {*spec.engine_timeframes, spec.regime.timeframe}
    series = {name: bars for name, bars in source.data.series.items() if name in needed}
    found = generate_signals(
        source.symbol, series, spec=spec, funding=source.data.funding, tick=check
    )
    return found, series


def _label_settings(spec: BacktestSpec) -> LabelSettings:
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


def _history_start(spec: BacktestSpec) -> datetime:
    """歷史統計從哪裡開始：暖機的後半段。

    只用 `start` 之後的話，範圍開頭的 Setup 幾乎沒有歷史，每次都是「沒有證據」。
    前半段留給結構與指標就緒。統計仍然只看每個 Setup 當下已經有結果的樣本。
    """
    return spec.warmup_start + (spec.start - spec.warmup_start) / 2


def _valid(found: SymbolSignals) -> list[Signal]:
    return [item for item in found.signals if item.setup.status is SetupStatus.VALID]


def _contexts(
    reviewer: _Reviewer,
    source: MarketSource,
    found: SymbolSignals,
    series: Mapping[Timeframe, Sequence],
    pending: Sequence[Signal],
    check: Callable[[], None],
) -> Callable[[Signal], ReviewContext]:
    spec = reviewer.spec
    moments = {signal.setup.detected_at for signal in pending}
    snapshots: dict[datetime, MarketSnapshot] = record_snapshots(
        source.symbol, series, spec.smc_configs, moments, tick=check
    )
    history_start = _history_start(spec)
    built = build_symbol(
        source.symbol,
        source.data.series,
        definitions=spec.definitions,
        configs=spec.smc_configs,
        regime=spec.regime,
        label=_label_settings(spec),
        start=history_start,
        end=spec.end,
        funding=source.data.funding,
        tick=check,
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
            samples=built.samples,
            history_start=history_start,
            knowledge=reviewer.knowledge,
            predictors=reviewer.predictors,
        )

    return context


# ---- 儲存 ----
def _storable(value: Any) -> Any:
    """LLM 寫的文字可能帶有 PostgreSQL 不接受的字元（NUL、不成對的代理字元）。"""
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, Mapping):
        return {_storable(str(key)): _storable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_storable(item) for item in value]
    return value


def _store(
    session: Session, record: ReviewSet, context: ReviewContext, review: ReviewRecord
) -> None:
    setup = context.signal.setup
    session.add(
        AgentRun(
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
            detail=_storable(review.verdict.detail),
            states=[state.value for state in review.states],
            total_tokens=review.usage.total_tokens,
        )
    )
    session.flush()
    session.add_all(
        AgentStepRecord(
            run_id=uuid.UUID(review.run_id),
            position=position,
            role=step.role,
            status=step.status.value,
            attempts=step.attempts,
            model=step.model,
            prompt_digest=step.prompt_digest,
            report=_storable(step.report.to_dict()) if step.report else None,
            error_code=step.error_code,
            error_detail=_storable(step.error_detail),
            transcript=_storable(step.transcript),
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
            tool=_storable(call.tool),
            status=call.result.status.value,
            arguments=_storable(call.arguments),
            result=_storable(call.result.to_dict()),
            latency_ms=call.latency_ms,
        )
        for call in review.tool_calls
    )
    _add_usage(record, review.usage)


def _add_usage(record: ReviewSet, usage: Usage) -> None:
    record.input_tokens += usage.input_tokens
    record.output_tokens += usage.output_tokens
    record.cache_read_tokens += usage.cache_read_tokens
    record.cache_write_tokens += usage.cache_write_tokens


def _usage_of(record: ReviewSet) -> Usage:
    return Usage(
        record.input_tokens,
        record.output_tokens,
        record.cache_read_tokens,
        record.cache_write_tokens,
    )


def _review(
    reviewer: _Reviewer, record: ReviewSet, context: ReviewContext, run_id: str
) -> ReviewRecord:
    remaining = record.max_total_tokens - _usage_of(record).total_tokens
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


# ---- 流程 ----
def _reviewed(session: Session, record: ReviewSet) -> set[str]:
    return set(
        session.scalars(select(AgentRun.setup_id).where(AgentRun.review_set_id == record.id))
    )


def _outcome_counts(session: Session, record: ReviewSet) -> dict[str, int]:
    rows = session.execute(
        select(AgentRun.outcome, func.count())
        .where(AgentRun.review_set_id == record.id)
        .group_by(AgentRun.outcome)
    )
    return dict(sorted(Counter({outcome: count for outcome, count in rows}).items()))


def _load_sources(
    session: Session, spec: BacktestSpec, max_bars: int, check: Callable[[], None]
) -> list[MarketSource]:
    symbols = require_symbols(session, spec)
    require_bar_budget(session, spec, symbols, max_bars)
    sources: list[MarketSource] = []
    for symbol in symbols:
        check()
        sources.append(load_market_source(session, spec, symbol))
    return sources


def _execute(
    session: Session,
    record: ReviewSet,
    provider: LLMProvider,
    options: ReviewOptions,
    started: float,
) -> None:
    limit = options.time_limit_seconds

    def check() -> None:
        if limit is not None and time.monotonic() - started >= limit:
            raise ReviewJobError(STOPPED_MESSAGE)

    spec = _restore_spec(record)
    _require_same_provider(record, provider)
    models = load_models(session, spec)
    reviewer = _Reviewer(
        spec=spec,
        pipeline=Pipeline(record.pipeline),
        provider=provider,
        prompts=load_prompts(),
        knowledge=load_index(session),
        predictors={str(model.model_id): RegisteredPredictor(model) for model in models},
        limits=options.limits,
    )
    sources = _load_sources(session, spec, options.max_bars, check)
    _pin_versions(
        record,
        {
            "prompt_digest": reviewer.prompts.digest,
            "knowledge_digest": reviewer.knowledge.digest,
            "tool_version": CATALOG_VERSION,
            "source_data_version": data_version(sources),
        },
    )
    detected = [(source, *_detect(spec, source, check)) for source in sources]
    record.setup_count = sum(len(_valid(found)) for _, found, _ in detected)
    if record.setup_count > record.max_setups:
        raise ReviewJobError(
            f"有 {record.setup_count} 個成立的 Setup，超過這份審查的上限 {record.max_setups} 個；"
            "沒有呼叫 LLM。請縮小範圍、減少定義，或提高 max_setups"
        )
    session.commit()

    done = _reviewed(session, record)
    for source, found, series in detected:
        pending = [item for item in _valid(found) if item.setup.setup_id not in done]
        if not pending:
            continue
        context_of = _contexts(reviewer, source, found, series, pending, check)
        for signal in pending:
            check()
            context = context_of(signal)
            review = _review(reviewer, record, context, str(uuid.uuid4()))
            _store(session, record, context, review)
            session.commit()

    record.outcome_counts = _outcome_counts(session, record)
    if options.prices is not None and not record.is_simulated:
        record.estimated_cost_usd = options.prices.cost(_usage_of(record))
    logger.info(
        "LLM 審查完成 id=%s setups=%d outcomes=%s",
        record.id,
        record.setup_count,
        record.outcome_counts,
    )
