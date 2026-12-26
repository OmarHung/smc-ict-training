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
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AgentRun, ReviewSet
from app.modules.agents.prompts import load_prompts
from app.modules.agents.runner import RunLimits
from app.modules.agents.types import Pipeline
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.spec_io import spec_from_dict
from app.modules.llm.provider import LLMError, LLMProvider
from app.modules.llm.types import TokenPrices
from app.modules.tool_gateway.catalog import CATALOG_VERSION
from app.services.backtest_model_rules import ModelFilterError
from app.services.backtest_models import load_models
from app.services.backtest_source import (
    BacktestSourceError,
    MarketSource,
    data_version,
    load_market_source,
    require_bar_budget,
    require_symbols,
)
from app.services.job_runner import run_job
from app.services.llm_usage import update_cost
from app.services.review_jobs import REVIEW_JOB, ReviewJobError, provider_problem
from app.services.review_steps import (
    RegisteredPredictor,
    Reviewer,
    collect_history,
    contexts,
    detect,
    history_start,
    knowledge_for,
    memory_for,
    outcome_counts,
    pin_versions,
    review_one,
    store_review,
    valid_signals,
)

logger = logging.getLogger(__name__)

STOPPED_MESSAGE = (
    "審查超過時間上限，先停下來。已經完成的 Setup 會保留；請重試，會從停下來的地方接著做"
)


@dataclass(frozen=True, slots=True)
class ReviewOptions:
    max_bars: int
    time_limit_seconds: float | None = None
    limits: RunLimits = field(default_factory=RunLimits)
    prices: TokenPrices | None = None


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
    problem = provider_problem(record, provider, noun="審查")
    if problem:
        raise ReviewJobError(problem)


# ---- 流程 ----
def _reviewed(session: Session, record: ReviewSet) -> set[str]:
    return set(
        session.scalars(select(AgentRun.setup_id).where(AgentRun.review_set_id == record.id))
    )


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
    reviewer = Reviewer(
        spec=spec,
        pipeline=Pipeline(record.pipeline),
        provider=provider,
        prompts=load_prompts(),
        knowledge=knowledge_for(session, record),
        # 以審查建立的時刻為準：重試時看到的記憶與第一次相同
        memory=memory_for(session, record, record.created_at),
        predictors={str(model.model_id): RegisteredPredictor(model) for model in models},
        limits=options.limits,
    )
    sources = _load_sources(session, spec, options.max_bars, check)
    pin_versions(
        record,
        {
            "prompt_digest": reviewer.prompts.digest,
            "knowledge_digest": reviewer.knowledge.digest,
            "tool_version": CATALOG_VERSION,
            "source_data_version": data_version(sources),
        },
    )
    detected = [(source, *detect(spec, source, check)) for source in sources]
    record.setup_count = sum(len(valid_signals(found)) for _, found, _ in detected)
    if record.setup_count > record.max_setups:
        raise ReviewJobError(
            f"有 {record.setup_count} 個成立的 Setup，超過這份審查的上限 {record.max_setups} 個；"
            "沒有呼叫 LLM。請縮小範圍、減少定義，或提高 max_setups"
        )
    session.commit()

    done = _reviewed(session, record)
    for source, found, series in detected:
        pending = [item for item in valid_signals(found) if item.setup.setup_id not in done]
        if not pending:
            continue
        history = collect_history(spec, source, history_start(spec), check)
        context_of = contexts(reviewer, source, found, series, pending, history, check)
        for signal in pending:
            check()
            context = context_of(signal)
            review = review_one(reviewer, record, context, str(uuid.uuid4()))
            store_review(session, record, context, review)
            session.commit()

    record.outcome_counts = outcome_counts(session, record)
    update_cost(record, options.prices)
    logger.info(
        "LLM 審查完成 id=%s setups=%d outcomes=%s",
        record.id,
        record.setup_count,
        record.outcome_counts,
    )
