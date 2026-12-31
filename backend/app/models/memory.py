"""交易記憶：決策案例，以及事後的反思。

- `memory_episodes`：一個決策與它後來的結果，由程式從審查與模擬交易的紀錄產生。寫下之後不再更動，
  也不取代原始紀錄（以外鍵指回去；被記住的原始紀錄不可以刪除）。
- `memory_reflections`：Reflection Agent 對一個案例的檢討，是背景工作。完成之後是草稿（draft），
  人工核准才會被檢索到。只有文字，不會改變任何規則、模型或策略。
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
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.dataset import CHECKSUM_LENGTH, NAME_LENGTH
from app.models.training import ACTOR_LENGTH


class MemoryEpisode(Base):
    __tablename__ = "memory_episodes"
    __table_args__ = (
        # 同一個來源只記一次
        UniqueConstraint("agent_run_id", name="uq_memory_episodes_agent_run_id"),
        UniqueConstraint("account_id", "setup_id", name="uq_memory_episodes_account_setup"),
        CheckConstraint("origin IN ('review', 'paper')", name="origin_known"),
        CheckConstraint(
            "(origin = 'review') = (agent_run_id IS NOT NULL) "
            "AND (origin = 'paper') = (account_id IS NOT NULL)",
            name="origin_has_source",
        ),
        CheckConstraint("available_at >= decision_at", name="outcome_after_decision"),
        Index("ix_memory_episodes_available", "available_at"),
        Index("ix_memory_episodes_definition", "definition", "available_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    origin: Mapped[str] = mapped_column(String(16), nullable=False)
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="RESTRICT")
    )
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trading_accounts.id", ondelete="RESTRICT")
    )
    setup_id: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    definition: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    definition_version: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    trend: Mapped[str | None] = mapped_column(String(24))
    volatility: Mapped[str | None] = mapped_column(String(24))
    sessions: Mapped[list[str]] = mapped_column(JSONB, nullable=False)

    # ---- 當時的決定 ----
    # 審查：approve / wait / reject / abstain；模擬交易：buy / sell
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    decision_reason: Mapped[str] = mapped_column(Text, nullable=False)
    decision_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 當時的 Setup 與通過的檢查；不含任何之後才知道的事
    original: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    # ---- 後來的結果 ----
    # 結果成為已知的時刻（市場時間）：在這之前的分析查不到這個案例
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 審查：標籤的結果（tp_first …）；模擬交易：出場原因
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    # 扣除成本後的 R；沒有成交時是 NULL
    net_r: Mapped[float | None] = mapped_column(Float)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    # 假設照計畫下單的結果（審查）；False 是模擬帳戶裡真的成交過的
    is_hypothetical: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # 決定由離線 provider（不是 LLM）做的；真正的審查看不到這種案例
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    versions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MemoryReflection(Base):
    __tablename__ = "memory_reflections"
    __table_args__ = (
        Index("ix_memory_reflections_episode", "episode_id", "created_at"),
        Index("ix_memory_reflections_status_created", "status", "created_at"),
        CheckConstraint(
            "review_status IN ('draft', 'approved', 'rejected', 'revoked')",
            name="review_status_known",
        ),
        CheckConstraint(
            "(status = 'succeeded') = (review_status IS NOT NULL)", name="only_finished_is_reviewed"
        ),
        CheckConstraint(
            "review_status IS NULL OR review_status = 'draft' "
            "OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="reviewed_has_reviewer",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    episode_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("memory_episodes.id", ondelete="RESTRICT"), nullable=False
    )

    # ---- 誰寫的 ----
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    effort: Mapped[str | None] = mapped_column(String(16))
    provider_profile: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    prompt_digest: Mapped[str | None] = mapped_column(String(CHECKSUM_LENGTH))
    max_total_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)

    # ---- 內容 ----
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    transcript: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)

    # ---- 人工審核 ----
    review_status: Mapped[str | None] = mapped_column(String(16))
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[str | None] = mapped_column(String(ACTOR_LENGTH))
    # 核准的時刻：在這之前的分析查不到這份反思
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ---- 用量（失敗的也算）----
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
