"""V2 knowledge and llm reviews

新增知識庫（knowledge_sources、knowledge_chunks）與 LLM 審查的紀錄（llm_review_sets、agent_runs、
agent_steps、tool_calls）；backtest_results 多一個選填的 review_set_id。

只有新增與放寬，不改動任何既有的資料列：既有結果的 review_set_id 是 NULL，
原本的 CHECK（基準沒有模型）對它們仍然成立。被回測引用過的審查不可以刪除（RESTRICT）。

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-26 12:11:22.550586+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 名稱在函式裡才交給 op.f()：健康檢查只載入這個檔案來查 head，那時沒有 migration context
BASELINE_CHECK = "ck_backtest_results_baseline_has_no_model"
SINGLE_SOURCE_CHECK = "ck_backtest_results_single_source_per_variant"


def upgrade() -> None:
    op.create_table(
        "knowledge_sources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("author", sa.String(length=200), nullable=False),
        sa.Column("license", sa.String(length=200), nullable=False),
        sa.Column("permitted_uses", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("temporal_policy", sa.String(length=32), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("findings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reviewed_by", sa.String(length=64), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status = 'pending' OR reviewed_by IS NOT NULL",
            name=op.f("ck_knowledge_sources_reviewed_unless_pending"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'revoked')",
            name=op.f("ck_knowledge_sources_status_known"),
        ),
        sa.CheckConstraint(
            "temporal_policy IN ('static_definition', 'dated')",
            name=op.f("ck_knowledge_sources_temporal_policy_known"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_sources")),
        sa.UniqueConstraint("slug", "version", name="uq_knowledge_sources_slug_version"),
    )
    op.create_table(
        "llm_review_sets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("spec_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("pipeline", sa.String(length=16), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("effort", sa.String(length=16), nullable=True),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("knowledge_cutoff", sa.DateTime(timezone=True), nullable=True),
        sa.Column("max_setups", sa.Integer(), nullable=False),
        sa.Column("max_total_tokens", sa.BigInteger(), nullable=False),
        sa.Column("prompt_digest", sa.String(length=64), nullable=True),
        sa.Column("knowledge_digest", sa.String(length=64), nullable=True),
        sa.Column("tool_version", sa.String(length=16), nullable=True),
        sa.Column("source_data_version", sa.String(length=64), nullable=True),
        sa.Column("setup_count", sa.Integer(), nullable=True),
        sa.Column("outcome_counts", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("input_tokens", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "cache_read_tokens", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "cache_write_tokens", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("estimated_cost_usd", sa.Float(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("task_id", sa.String(length=64), nullable=True),
        sa.Column("requested_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "pipeline IN ('multi_agent', 'single_agent')",
            name=op.f("ck_llm_review_sets_pipeline_known"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_review_sets")),
    )
    op.create_index(
        "ix_llm_review_sets_status_created",
        "llm_review_sets",
        ["status", "created_at"],
        unique=False,
    )
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("review_set_id", sa.Uuid(), nullable=False),
        sa.Column("setup_id", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot_id", sa.String(length=32), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("run_context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=100), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("states", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("total_tokens", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "outcome IN ('approve', 'wait', 'reject', 'abstain')",
            name=op.f("ck_agent_runs_outcome_known"),
        ),
        sa.ForeignKeyConstraint(
            ["review_set_id"],
            ["llm_review_sets.id"],
            name=op.f("fk_agent_runs_review_set_id_llm_review_sets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_runs")),
        sa.UniqueConstraint("review_set_id", "setup_id", name="uq_agent_runs_set_setup"),
    )
    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_key", sa.String(length=128), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("heading", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("line_start", sa.Integer(), nullable=False),
        sa.Column("line_end", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["knowledge_sources.id"],
            name=op.f("fk_knowledge_chunks_source_id_knowledge_sources"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_chunks")),
        sa.UniqueConstraint("chunk_key", name="uq_knowledge_chunks_chunk_key"),
        sa.UniqueConstraint("source_id", "position", name="uq_knowledge_chunks_source_position"),
    )
    op.create_table(
        "agent_steps",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("prompt_digest", sa.String(length=64), nullable=False),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("transcript", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("usage", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("duration_ms", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["agent_runs.id"],
            name=op.f("fk_agent_steps_run_id_agent_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_steps")),
        sa.UniqueConstraint("run_id", "position", name="uq_agent_steps_run_position"),
    )
    op.create_table(
        "tool_calls",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("tool", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("arguments", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["agent_runs.id"],
            name=op.f("fk_tool_calls_run_id_agent_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tool_calls")),
        sa.UniqueConstraint("run_id", "sequence", name="uq_tool_calls_run_sequence"),
    )
    op.add_column("backtest_results", sa.Column("review_set_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_backtest_results_review_set_id_llm_review_sets"),
        "backtest_results",
        "llm_review_sets",
        ["review_set_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.drop_constraint(op.f(BASELINE_CHECK), "backtest_results", type_="check")
    op.create_check_constraint(
        op.f(BASELINE_CHECK),
        "backtest_results",
        "is_baseline = (model_id IS NULL AND review_set_id IS NULL)",
    )
    op.create_check_constraint(
        op.f(SINGLE_SOURCE_CHECK), "backtest_results", "model_id IS NULL OR review_set_id IS NULL"
    )


def _refuse_if_results_would_be_lost() -> None:
    """用過 LLM 審查的回測結果在 0007 沒有辦法表示。不默默刪除：停下來讓使用者決定。"""
    used = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM backtest_results WHERE review_set_id IS NOT NULL")
    )
    if used:
        raise RuntimeError(
            f"有 {used} 筆回測結果使用了 LLM 審查，降版會失去它們的來源。"
            "請先備份並自行刪除這些回測，再執行 downgrade"
        )


def downgrade() -> None:
    _refuse_if_results_would_be_lost()
    op.drop_constraint(op.f(SINGLE_SOURCE_CHECK), "backtest_results", type_="check")
    op.drop_constraint(op.f(BASELINE_CHECK), "backtest_results", type_="check")
    op.drop_constraint(
        op.f("fk_backtest_results_review_set_id_llm_review_sets"),
        "backtest_results",
        type_="foreignkey",
    )
    op.drop_column("backtest_results", "review_set_id")
    op.create_check_constraint(
        op.f(BASELINE_CHECK), "backtest_results", "is_baseline = (model_id IS NULL)"
    )
    op.drop_table("tool_calls")
    op.drop_table("agent_steps")
    op.drop_table("knowledge_chunks")
    op.drop_table("agent_runs")
    op.drop_index("ix_llm_review_sets_status_created", table_name="llm_review_sets")
    op.drop_table("llm_review_sets")
    op.drop_table("knowledge_sources")
