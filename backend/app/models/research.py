"""策略研究：事先登記的實驗，以及封存資料的開封紀錄。都是背景工作。

登記的內容（假設、條件、標準、資料版本）建立之後不會再改；沒有通過的實驗也一直留著，
因為「總共試過幾次」本身就是判斷結果可不可信的依據。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, Integer, String, Text, Uuid, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.dataset import CHECKSUM_LENGTH, NAME_LENGTH
from app.models.training import ACTOR_LENGTH


class _ResearchJob:
    """兩種研究工作共用的欄位。"""

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    results: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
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
