"""旁觀模擬交易的一次檢查（在 worker 內以同步方式進行）。

1. 找出帳戶在旁觀開始之後才出現、還沒判斷過的成立 Setup。沒有的話不讀行情，也不呼叫 LLM。
2. 已經到期的記成「錯過」（abstain），不事後補問：等結果快要揭曉才存下來的判斷不能當作證據。
3. 其餘的用與審查相同的步驟判斷，**逐個 commit**。

LLM 看到的資料截止於 Setup 成立的時刻，與帳戶的狀態無關。這裡只讀取帳戶，不寫入。
沒有預期到的失敗會重試，但次數有上限：每次重試都可能再花一次錢。
"""

import logging
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.jsonable import json_safe
from app.database.locks import LockNotAcquiredError, advisory_lock, uuid_lock_key
from app.models import AgentRun, ReviewSet, TradingAccount, TradingSignal
from app.modules.agents.prompts import load_prompts
from app.modules.agents.runner import RunLimits
from app.modules.agents.types import Outcome, Pipeline, RunState
from app.modules.backtesting.config import BacktestSpec
from app.modules.llm.provider import LLMError, LLMProvider
from app.modules.llm.types import TokenPrices
from app.modules.setups.types import SetupStatus
from app.modules.tool_gateway.catalog import CATALOG_VERSION
from app.services.backtest_model_rules import ModelFilterError
from app.services.backtest_models import load_models
from app.services.backtest_source import (
    BacktestSourceError,
    load_market_source,
    require_bar_budget,
    require_symbols,
)
from app.services.job_runner import INTERNAL_ERROR_MESSAGE, MAX_ERROR_MESSAGE_LENGTH, utc_now
from app.services.llm_usage import update_cost, usage_of
from app.services.observations import ObservationStatus, account_spec, finish
from app.services.paper_sessions import ACTIVE
from app.services.review_jobs import ReviewJobError, provider_problem
from app.services.review_steps import (
    RegisteredPredictor,
    Reviewer,
    collect_history,
    contexts,
    detect,
    knowledge_for,
    memory_for,
    outcome_counts,
    pin_versions,
    review_one,
    store_review,
)

logger = logging.getLogger(__name__)

HISTORY = timedelta(days=730)
"""歷史統計往前看多久。大時間框架的 Setup 很少，只看暖機期的話幾乎沒有樣本。"""
MAX_FAILURES = 3
MISSED = "observation_missed"
MISSED_DETAIL = "旁觀沒有在 Setup 到期之前執行，不事後補問 LLM"
_USER_ERRORS = (ReviewJobError, BacktestSourceError, ModelFilterError, LLMError)


class _VersionChangedError(ReviewJobError):
    """重試也不會好：LLM、prompt、知識庫、工具或策略引擎的版本與開始時不同。"""


@dataclass(frozen=True, slots=True)
class ObservationOptions:
    max_bars: int
    limits: RunLimits = field(default_factory=RunLimits)
    prices: TokenPrices | None = None
    clock: Callable[[], datetime] = utc_now
    """現在的時間（測試可以替換）。"""


@dataclass(frozen=True, slots=True)
class _Pending:
    setup_id: str
    symbol: str
    detected_at: datetime
    expires_at: datetime


def _pending(session: Session, record: ReviewSet) -> list[_Pending]:
    done = select(AgentRun.setup_id).where(AgentRun.review_set_id == record.id)
    stmt = (
        select(TradingSignal)
        .where(
            TradingSignal.account_id == record.account_id,
            TradingSignal.detected_at >= record.started_at,
            TradingSignal.setup["status"].astext == SetupStatus.VALID.value,
            TradingSignal.setup_id.not_in(done),
        )
        .order_by(TradingSignal.detected_at, TradingSignal.setup_id)
    )
    return [
        _Pending(
            item.setup_id,
            item.symbol,
            item.detected_at,
            datetime.fromisoformat(item.setup["expires_at"]),
        )
        for item in session.scalars(stmt)
    ]


def _store_missed(session: Session, record: ReviewSet, item: _Pending) -> None:
    session.add(
        AgentRun(
            id=uuid.uuid4(),
            review_set_id=record.id,
            setup_id=item.setup_id,
            symbol=item.symbol,
            as_of=item.detected_at,
            snapshot_id="none",
            snapshot={},
            run_context=json_safe({"expires_at": item.expires_at}),
            outcome=Outcome.ABSTAIN.value,
            reason=MISSED,
            detail=MISSED_DETAIL,
            states=[RunState.ABSTAINED.value],
            total_tokens=0,
            created_at=utc_now(),
        )
    )


def _no_check() -> None:
    """一次檢查只有少數幾個 Setup，每個都有自己的時間上限，不另外計時。"""


def _reviewer(
    session: Session,
    record: ReviewSet,
    spec: BacktestSpec,
    provider: LLMProvider,
    options: ObservationOptions,
) -> Reviewer:
    problem = provider_problem(record, provider, noun="旁觀")
    if problem:
        raise _VersionChangedError(problem)
    reviewer = Reviewer(
        spec=spec,
        pipeline=Pipeline(record.pipeline),
        provider=provider,
        prompts=load_prompts(),
        knowledge=knowledge_for(session, record),
        memory=memory_for(session, record, options.clock()),
        predictors={
            str(model.model_id): RegisteredPredictor(model) for model in load_models(session, spec)
        },
        limits=options.limits,
    )
    versions = {
        "prompt_digest": reviewer.prompts.digest,
        "knowledge_digest": reviewer.knowledge.digest,
        "tool_version": CATALOG_VERSION,
    }
    try:
        pin_versions(record, versions)
    except ReviewJobError as exc:
        raise _VersionChangedError(str(exc).replace("審查", "旁觀")) from exc
    return reviewer


def _limit_reached(record: ReviewSet, judged: int) -> str | None:
    if usage_of(record).total_tokens >= record.max_total_tokens:
        return "token 上限用完了，旁觀已停止；要繼續請建立新的旁觀"
    if judged >= record.max_setups:
        return f"已經判斷了 {judged} 個 Setup，到達上限，旁觀已停止；要繼續請建立新的旁觀"
    return None


def _judged_count(session: Session, record: ReviewSet) -> int:
    stmt = select(AgentRun.id).where(AgentRun.review_set_id == record.id, AgentRun.reason != MISSED)
    return len(session.scalars(stmt).all())


def _judge(
    session: Session,
    record: ReviewSet,
    account: TradingAccount,
    pending: Sequence[_Pending],
    provider: LLMProvider,
    options: ObservationOptions,
) -> None:
    try:
        base = account_spec(session, account)
    except ValueError as exc:
        raise _VersionChangedError(f"這個帳戶的策略設定無法使用：{exc}") from exc
    if account.as_of is None:  # 有訊號就一定處理過
        raise ReviewJobError("模擬交易還沒有處理過任何行情")
    spec = replace(base, end=account.as_of)
    past = replace(spec, start=spec.end - HISTORY)
    reviewer = _reviewer(session, record, spec, provider, options)
    session.commit()  # 先放開紀錄的鎖：呼叫 LLM 可能要幾分鐘，期間使用者要能停止旁觀
    by_symbol: dict[str, list[_Pending]] = defaultdict(list)
    for item in pending:
        by_symbol[item.symbol].append(item)
    for symbol in require_symbols(session, spec):
        wanted = {item.setup_id: item for item in by_symbol[symbol.symbol]}
        if not wanted:
            continue
        require_bar_budget(session, past, [symbol], options.max_bars)
        source = load_market_source(session, spec, symbol, requires_bars_in_range=False)
        found, series = detect(spec, source, _no_check, includes_end=True)
        chosen = [item for item in found.signals if item.setup.setup_id in wanted]
        if len(chosen) != len(wanted):
            raise ReviewJobError("重新偵測的 Setup 與模擬交易的紀錄不一致，沒有呼叫 LLM")
        history = collect_history(
            past, load_market_source(session, past, symbol), past.start, _no_check
        )
        context_of = contexts(reviewer, source, found, series, chosen, history, _no_check)
        for signal in chosen:
            _judge_one(session, record, reviewer, context_of(signal), options)


def _judge_one(
    session: Session,
    record: ReviewSet,
    reviewer: Reviewer,
    context: Any,
    options: ObservationOptions,
) -> None:
    session.refresh(record, ["status"])
    if record.status != ObservationStatus.OBSERVING.value:
        return  # 判斷前一個 Setup 的期間使用者停止了
    message = _limit_reached(record, _judged_count(session, record))
    if message is not None:
        finish(record, ObservationStatus.STOPPED, message)
        session.commit()
        return
    if options.clock() >= context.signal.setup.expires_at:
        return  # 前一個判斷太久，這個已經到期：下一次檢查會記成錯過
    review = review_one(reviewer, record, context, str(uuid.uuid4()))
    # 帳戶的結果由部位記進交易記憶，這裡不重複記
    store_review(session, record, context, review, records_episode=False)
    update_cost(record, options.prices)
    record.attempts = 0
    record.error_message = None
    _update_counts(session, record)
    session.commit()


def _update_counts(session: Session, record: ReviewSet) -> None:
    record.outcome_counts = outcome_counts(session, record)
    record.setup_count = sum(record.outcome_counts.values())


def _observe(
    session: Session,
    record: ReviewSet,
    provider_for: Callable[[], LLMProvider],
    options: ObservationOptions,
) -> int:
    account = session.get_one(TradingAccount, record.account_id)
    session.refresh(account)
    # 先看帳戶結束了沒，再找 Setup：順序反過來會漏掉中間才寫入的
    has_ended = account.status not in ACTIVE
    pending = _pending(session, record)
    now = options.clock()
    for item in pending:
        if now >= item.expires_at:
            _store_missed(session, record, item)
    if pending:
        session.flush()
        _update_counts(session, record)
    session.commit()
    timely = [item for item in pending if now < item.expires_at]
    if timely:
        _judge(session, record, account, timely, provider_for(), options)
    if has_ended and record.status == ObservationStatus.OBSERVING.value:
        finish(record, ObservationStatus.STOPPED, None)
    session.commit()
    return len(pending)


def _record_failure(session: Session, record_id: uuid.UUID, exc: Exception) -> None:
    try:
        session.rollback()
    except Exception:
        logger.warning("旁觀 %s 的連線無法 rollback，改為丟棄連線", record_id)
        session.invalidate()
    record = session.get_one(ReviewSet, record_id)
    session.refresh(record)
    if record.status != ObservationStatus.OBSERVING.value:
        return
    if isinstance(exc, _USER_ERRORS):
        logger.warning("旁觀 %s 這一次沒有成功：%s", record_id, exc)
        message = str(exc)[:MAX_ERROR_MESSAGE_LENGTH]
    else:
        logger.error("旁觀 %s 這一次沒有成功（非預期的錯誤）", record_id, exc_info=exc)
        message = f"{type(exc).__name__}：{INTERNAL_ERROR_MESSAGE}"
    record.attempts += 1
    record.error_message = message
    if isinstance(exc, _VersionChangedError) or record.attempts >= MAX_FAILURES:
        finish(record, ObservationStatus.FAILED, message)
    session.commit()


def observe(
    session: Session,
    observation_id: uuid.UUID,
    *,
    provider_for: Callable[[], LLMProvider],
    options: ObservationOptions,
) -> str:
    """檢查一次。失敗寫進紀錄，不往上拋；`provider_for` 只有真的要判斷時才會呼叫。

    回傳這一次的結果：`busy`、`idle`、`judged`、`error`，或已經不是進行中時的狀態。
    """
    try:
        with advisory_lock(session, uuid_lock_key(observation_id)):
            record = session.get_one(ReviewSet, observation_id)
            session.refresh(record)
            if record.status != ObservationStatus.OBSERVING.value:
                return record.status
            try:
                count = _observe(session, record, provider_for, options)
            except Exception as exc:
                _record_failure(session, observation_id, exc)
                return "error"
            return "judged" if count else "idle"
    except LockNotAcquiredError:
        return "busy"
