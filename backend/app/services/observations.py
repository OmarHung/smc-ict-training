"""旁觀模擬交易：建立、停止與恢復。API 與 worker 共用，不載入 LLM 的 SDK。

旁觀是一份跟著模擬帳戶走的審查（`llm_review_sets.account_id`）：帳戶每出現一個成立的 Setup，
就在它到期之前請 LLM 判斷一次並存下來。**它不會影響模擬交易**：帳戶照原本的策略進出場，
LLM 的結論只供事後比較。

狀態：

- `observing`：排程定期檢查有沒有新的 Setup。
- `stopped`：使用者停止、帳戶結束，或用完上限。
- `failed`：連續失敗太多次，或版本改變了。可以恢復（`resume`）；停下來的期間到期的 Setup 記成錯過。
"""

import uuid
from collections.abc import Sequence
from enum import StrEnum

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models import ReviewSet, StrategyVersion, TradingAccount
from app.modules.agents.types import EvidenceSource, Pipeline
from app.modules.backtesting.config import BacktestSpec
from app.modules.paper_trading.strategy import session_spec
from app.services.job_runner import utc_now
from app.services.paper_sessions import PaperStatus
from app.services.review_jobs import ProviderIdentity, create_review_set

OBSERVE_ALL_TASK = "agents.observe_all"


class ObservationStatus(StrEnum):
    OBSERVING = "observing"
    STOPPED = "stopped"
    FAILED = "failed"


class ObservationConflictError(Exception):
    """目前的狀態不能這樣做。訊息可以直接告訴使用者。"""


class ObservationNotFoundError(LookupError):
    pass


def observing_stmt() -> Select[tuple[uuid.UUID]]:
    """進行中的旁觀，最早建立的在前。"""
    return (
        select(ReviewSet.id)
        .where(ReviewSet.status == ObservationStatus.OBSERVING.value)
        .order_by(ReviewSet.created_at, ReviewSet.id)
    )


def account_spec(session: Session, account: TradingAccount) -> BacktestSpec:
    """帳戶整段期間的策略設定；`ValueError` 代表程式的版本已經與當時不同。"""
    version = session.get_one(StrategyVersion, account.strategy_version_id)
    return session_spec(version.spec, start=account.started_at, end=account.expires_at)


def _require_running(session: Session, account_id: uuid.UUID) -> TradingAccount:
    # 鎖住帳戶那一列：同時建立兩份旁觀時，後面的會看到前面的
    stmt = select(TradingAccount).where(TradingAccount.id == account_id).with_for_update()
    account = session.scalar(stmt)
    if account is None:
        raise ObservationNotFoundError(f"找不到模擬交易 {account_id}")
    if account.status != PaperStatus.RUNNING.value:
        raise ObservationConflictError("只能旁觀進行中的模擬交易")
    existing = session.scalar(observing_stmt().where(ReviewSet.account_id == account_id))
    if existing is not None:
        raise ObservationConflictError(f"這個模擬交易已經有進行中的旁觀（{existing}）")
    return account


def create_observation(
    session: Session,
    account_id: uuid.UUID,
    *,
    name: str,
    pipeline: Pipeline,
    disabled_sources: Sequence[EvidenceSource],
    identity: ProviderIdentity,
    max_setups: int,
    max_total_tokens: int,
    requested_by: str,
) -> ReviewSet:
    account = _require_running(session, account_id)
    try:
        spec = account_spec(session, account)
    except ValueError as exc:
        raise ObservationConflictError(f"這個帳戶的策略設定無法使用：{exc}") from exc
    record = create_review_set(
        session,
        name=name,
        spec=spec,
        pipeline=pipeline,
        disabled_sources=disabled_sources,
        identity=identity,
        max_setups=max_setups,
        max_total_tokens=max_total_tokens,
        requested_by=requested_by,
    )
    record.account_id = account_id
    record.status = ObservationStatus.OBSERVING.value
    record.started_at = record.created_at = utc_now()
    session.flush()
    return record


def find_observation(session: Session, observation_id: uuid.UUID) -> ReviewSet:
    stmt = select(ReviewSet).where(
        ReviewSet.id == observation_id, ReviewSet.account_id.is_not(None)
    )
    record = session.scalar(stmt.with_for_update())
    if record is None:
        raise ObservationNotFoundError(f"找不到旁觀 {observation_id}")
    return record


def finish(record: ReviewSet, status: ObservationStatus, message: str | None) -> None:
    record.status = status.value
    record.error_message = message
    record.finished_at = utc_now()


def stop_observation(session: Session, observation_id: uuid.UUID) -> ReviewSet:
    record = find_observation(session, observation_id)
    if record.status == ObservationStatus.STOPPED.value:
        raise ObservationConflictError("這份旁觀已經停止")
    finish(record, ObservationStatus.STOPPED, None)
    session.flush()
    return record


def resume_observation(session: Session, observation_id: uuid.UUID) -> ReviewSet:
    record = find_observation(session, observation_id)
    if record.status != ObservationStatus.FAILED.value or record.account_id is None:
        raise ObservationConflictError("只有失敗的旁觀可以恢復")
    _require_running(session, record.account_id)
    record.status = ObservationStatus.OBSERVING.value
    record.attempts = 0
    record.error_message = None
    record.finished_at = None
    session.flush()
    return record
