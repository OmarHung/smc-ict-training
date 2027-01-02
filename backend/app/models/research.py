"""策略研究：事先登記的實驗、封存資料的開封紀錄，以及 LLM 提出的草案。都是背景工作。

登記的內容（假設、條件、標準、資料版本）建立之後不會再改；沒有通過的實驗也一直留著，
因為「總共試過幾次」本身就是判斷結果可不可信的依據。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.dataset import CHECKSUM_LENGTH, NAME_LENGTH
from app.models.training import ACTOR_LENGTH


class _Job:
    """所有研究工作共用的欄位。"""

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    task_id: Mapped[str | None] = mapped_column(String(64))
    requested_by: Mapped[str] = mapped_column(String(ACTOR_LENGTH), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class _ResearchJob(_Job):
    """會算出結果的兩種研究工作。"""

    results: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)


class ResearchExperiment(_ResearchJob, Base):
    __tablename__ = "research_experiments"
    __table_args__ = (Index("ix_research_experiments_created", "created_at"),)

    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    hypothesis: Mapped[str] = mapped_column(Text, nullable=False)
    pattern: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    # 每一組條件；空的清單代表型態本身
    variants: Mapped[list[list[dict[str, Any]]]] = mapped_column(JSONB, nullable=False)
    trial_count: Mapped[int] = mapped_column(Integer, nullable=False)
    # 登記當下的標準與版本；執行時不一致就不執行
    plan: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # 內容的雜湊：同一個實驗不能登記兩次
    digest: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False, unique=True)
    data_key: Mapped[str] = mapped_column(String(32), nullable=False)
    candidate_count: Mapped[int | None] = mapped_column(Integer)


class ResearchHoldoutRun(_ResearchJob, Base):
    """一份封存資料只能有一列：打開過就不能再當作「沒看過的資料」。"""

    __tablename__ = "research_holdout_runs"

    data_key: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    # 開封當下凍結的候選條件
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    plan: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class ResearchProposal(_Job, Base):
    """LLM 提出的研究草案。

    完成之後是 `draft`（等人審核）或 `blocked`（程式檢查沒有通過）。核准是 `registered`：
    內容從此固定，等新行情累積夠了才會檢驗——這裡沒有任何執行它的路徑。
    """

    __tablename__ = "research_proposals"
    __table_args__ = (
        Index("ix_research_proposals_created", "created_at"),
        CheckConstraint(
            "review_status IN ('draft', 'blocked', 'registered', 'rejected')",
            name="review_status_known",
        ),
        CheckConstraint(
            "(status = 'succeeded') = (review_status IS NOT NULL)", name="only_finished_is_reviewed"
        ),
        CheckConstraint(
            "review_status IS NULL OR review_status IN ('draft', 'blocked') "
            "OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="reviewed_has_reviewer",
        ),
        CheckConstraint(
            "(review_status IS NOT NULL AND review_status = 'registered') "
            "= (registration IS NOT NULL)",
            name="registered_has_registration",
        ),
    )

    # 使用者希望的方向；可以沒有
    focus: Mapped[str | None] = mapped_column(Text)

    # ---- 誰寫的（只能是本機模型或離線 provider）----
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    effort: Mapped[str | None] = mapped_column(String(16))
    provider_profile: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    prompt_digest: Mapped[str | None] = mapped_column(String(CHECKSUM_LENGTH))

    # ---- 內容 ----
    proposal: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # 程式檢查沒有通過的原因
    problems: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    trial_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    transcript: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))

    # ---- 人工審核 ----
    review_status: Mapped[str | None] = mapped_column(String(16))
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[str | None] = mapped_column(String(ACTOR_LENGTH))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 核准當下的內容雜湊、規則版本與標準；有了它就不能再改
    registration: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))

    # ---- 用量 ----
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    cache_read_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    cache_write_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
