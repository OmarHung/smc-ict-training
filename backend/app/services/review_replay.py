"""回測引用一份 LLM 審查：檢查它能不能用在這次回測上，並載入紀錄。不呼叫 LLM。"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AgentRun, ReviewSet
from app.modules.agents.types import Outcome
from app.modules.backtesting.config import BacktestSpec
from app.modules.backtesting.simulator import ReviewGate
from app.modules.decision.engine import SetupReview
from app.services.review_jobs import replay_problem

VARIANT_PREFIX = "llm:"
LABEL_NAME_CHARS = 64
OFFLINE_NOTE = (
    "這份審查來自離線 provider（寫死的規則），不是 LLM：只能證明流程可以執行，"
    "不能當作 LLM 有效或無效的證據。"
)
UNKNOWN_CUTOFF_NOTE = (
    "沒有宣告這個 LLM 的知識截止日：它的訓練資料可能包含回測期間的行情，所以不下結論。"
)


class ReviewReplayError(Exception):
    """訊息可以直接告訴使用者。"""


@dataclass(frozen=True, slots=True)
class LoadedReview:
    review_set_id: uuid.UUID
    label: str
    gate: ReviewGate
    source_data_version: str | None
    out_of_sample_from: datetime | None
    warnings: tuple[str, ...]

    @property
    def variant(self) -> str:
        return f"{VARIANT_PREFIX}{self.review_set_id}"

    def require_same_data(self, version: str) -> None:
        if version != self.source_data_version:
            raise ReviewReplayError(
                f"審查 {self.review_set_id} 使用的市場資料與現在的不同（K 線、資金費率或合約規格"
                "在那之後改變了）；請重新審查"
            )


def _warnings(record: ReviewSet, missed: int) -> tuple[str, ...]:
    notes: list[str] = []
    if record.is_simulated:
        notes.append(OFFLINE_NOTE)
    elif record.knowledge_cutoff is None:
        notes.append(UNKNOWN_CUTOFF_NOTE)
    if missed:
        notes.append(
            f"有 {missed} 個 Setup 沒有得到可以使用的審查結論（失敗、逾時、資料不足或預算用完），"
            "一律當作沒有通過。"
        )
    return tuple(notes)


def load_reviews(session: Session, spec: BacktestSpec) -> tuple[LoadedReview, ...]:
    return tuple(_load(session, spec, uuid.UUID(item.review_set_id)) for item in spec.llm_reviews)


def _load(session: Session, spec: BacktestSpec, review_set_id: uuid.UUID) -> LoadedReview:
    record = session.get(ReviewSet, review_set_id)
    if record is None:
        raise ReviewReplayError(f"找不到審查 {review_set_id}")
    problem = replay_problem(spec, record)
    if problem:
        raise ReviewReplayError(problem)
    rows = session.execute(
        select(AgentRun.setup_id, AgentRun.outcome, AgentRun.reason).where(
            AgentRun.review_set_id == record.id
        )
    ).all()
    name = f"{record.name}（{record.model}）"[:LABEL_NAME_CHARS]
    gate = ReviewGate(
        name,
        {
            setup_id: SetupReview(outcome == Outcome.APPROVE.value, f"{outcome}：{reason}")
            for setup_id, outcome, reason in rows
        },
    )
    missed = sum(1 for _, outcome, _ in rows if outcome == Outcome.ABSTAIN.value)
    return LoadedReview(
        review_set_id=record.id,
        label=f"規則 + 審查 {name}",
        gate=gate,
        source_data_version=record.source_data_version,
        out_of_sample_from=None if record.is_simulated else record.knowledge_cutoff,
        warnings=_warnings(record, missed),
    )
