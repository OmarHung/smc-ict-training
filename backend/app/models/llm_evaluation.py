"""LLM 評估：用固定的題庫測一組「模型 + prompt + 流程」的行為。是背景工作。

這裡的成績只說明行為是否合格（報告有效、不該交易時不交易、不理會資料裡的指令），
不代表它能獲利；交易面的比較用真實行情的審查（`llm_review_sets`）。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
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


class LlmEvaluation(Base):
    __tablename__ = "llm_evaluations"
    __table_args__ = (
        Index("ix_llm_evaluations_status_created", "status", "created_at"),
        CheckConstraint("pipeline IN ('multi_agent', 'single_agent')", name="pipeline_known"),
        CheckConstraint("repeats >= 1", name="repeats_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    pipeline: Mapped[str] = mapped_column(String(16), nullable=False)
    # 每一題做幾次：LLM 每次的回答可能不同
    repeats: Mapped[int] = mapped_column(Integer, nullable=False)
    max_total_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)

    # ---- 誰回答的，以及版本；重試時必須相同 ----
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    effort: Mapped[str | None] = mapped_column(String(16))
    provider_profile: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    suite_version: Mapped[str] = mapped_column(String(16), nullable=False)
    suite_digest: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    prompt_digest: Mapped[str | None] = mapped_column(String(CHECKSUM_LENGTH))
    tool_version: Mapped[str | None] = mapped_column(String(16))

    # ---- 成績 ----
    # 每一題每一次的結果，做完一題就存一題
    results: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    # ---- 用量 ----
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    cache_read_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    cache_write_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float)

    # ---- 背景工作 ----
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
