"""LLM 審查：一份審查（review set）、每個 Setup 的分析、每個 Agent 的報告、每次工具呼叫。

- `llm_review_sets`：背景工作，對一份回測設定裡每個通過規則的 Setup 執行 Agent。
  回測以它的識別碼引用紀錄，不呼叫 LLM。
- `agent_runs`：一個 Setup 的審查：當時的市場快照、經過的狀態與結論。完成後不再更動。
- `agent_steps`：每個 Agent 的報告與可見的對話（不含模型的私有推理）。
- `tool_calls`：每一次工具呼叫，包含被拒絕的。

被回測引用過的審查不可以刪除（`backtest_results.review_set_id` 是 RESTRICT）。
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

REVIEW_SET_FK = "llm_review_sets.id"
MODEL_NAME_LENGTH = 100
REASON_LENGTH = 100


class ReviewSet(Base):
    __tablename__ = "llm_review_sets"
    __table_args__ = (
        Index("ix_llm_review_sets_status_created", "status", "created_at"),
        CheckConstraint("pipeline IN ('multi_agent', 'single_agent')", name="pipeline_known"),
        # 一個模擬帳戶同時只有一個旁觀
        Index(
            "uq_llm_review_sets_observing_account",
            "account_id",
            unique=True,
            postgresql_where=text("status = 'observing'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    # 要審查的回測設定（不含 llm_reviews）；引用這份審查的回測必須使用相同的設定
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    spec_fingerprint: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    pipeline: Mapped[str] = mapped_column(String(16), nullable=False)
    # 關掉的資料來源（knowledge、memory），用來比較它們有沒有幫助
    disabled_sources: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )

    # 旁觀一個模擬帳戶（見 services/observation_run.py）；對歷史範圍的審查是 NULL
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trading_accounts.id", ondelete="RESTRICT")
    )

    # ---- 誰回答的 ----
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(MODEL_NAME_LENGTH), nullable=False)
    effort: Mapped[str | None] = mapped_column(String(16))
    provider_profile: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # 離線 provider：不是 LLM，結果不可以當作 LLM 能力的證據
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # 使用者宣告的模型知識截止日；沒有宣告時不知道哪些行情是模型看過的
    knowledge_cutoff: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # ---- 上限 ----
    max_setups: Mapped[int] = mapped_column(Integer, nullable=False)
    max_total_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)

    # ---- 第一次執行時固定下來的版本；重試時必須相同 ----
    prompt_digest: Mapped[str | None] = mapped_column(String(CHECKSUM_LENGTH))
    knowledge_digest: Mapped[str | None] = mapped_column(String(CHECKSUM_LENGTH))
    tool_version: Mapped[str | None] = mapped_column(String(16))
    source_data_version: Mapped[str | None] = mapped_column(String(CHECKSUM_LENGTH))

    # ---- 進度與統計 ----
    setup_count: Mapped[int | None] = mapped_column(Integer)
    outcome_counts: Mapped[dict[str, int] | None] = mapped_column(JSONB)
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    cache_read_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    cache_write_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    # 依使用者設定的價格估計；沒有設定價格時是 NULL
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float)

    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(Text)
    task_id: Mapped[str | None] = mapped_column(String(64))
    requested_by: Mapped[str] = mapped_column(String(ACTOR_LENGTH), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("review_set_id", "setup_id", name="uq_agent_runs_set_setup"),
        CheckConstraint(
            "outcome IN ('approve', 'wait', 'reject', 'abstain')", name="outcome_known"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    review_set_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(REVIEW_SET_FK, ondelete="CASCADE"), nullable=False
    )
    # 規則引擎給 Setup 的識別碼（與回測、資料集相同）
    setup_id: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    # 分析的時刻＝Setup 成立的時刻：之後的資料一律看不到
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    snapshot_id: Mapped[str] = mapped_column(String(32), nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    run_context: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(REASON_LENGTH), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    states: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    total_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AgentStepRecord(Base):
    __tablename__ = "agent_steps"
    __table_args__ = (UniqueConstraint("run_id", "position", name="uq_agent_steps_run_position"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    model: Mapped[str | None] = mapped_column(String(MODEL_NAME_LENGTH))
    prompt_digest: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_detail: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    usage: Mapped[dict[str, int]] = mapped_column(JSONB, nullable=False)
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False)


class ToolCallRow(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (UniqueConstraint("run_id", "sequence", name="uq_tool_calls_run_sequence"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    tool: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    # `any`：LLM 給的參數不一定是物件
    arguments: Mapped[Any | None] = mapped_column(JSONB)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False)
