"""V2 trading memory and reflections

新增交易記憶（memory_episodes）與反思（memory_reflections）。只新增資料表，不改動任何既有的資料。
被記住的審查紀錄與模擬帳戶不可以刪除（RESTRICT）。

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-27 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "memory_episodes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("agent_run_id", sa.Uuid(), nullable=True),
        sa.Column("account_id", sa.Uuid(), nullable=True),
        sa.Column("setup_id", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("definition", sa.String(length=64), nullable=False),
        sa.Column("definition_version", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("trend", sa.String(length=24), nullable=True),
        sa.Column("volatility", sa.String(length=24), nullable=True),
        sa.Column("sessions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("decision_reason", sa.Text(), nullable=False),
        sa.Column("decision_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("original", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(length=24), nullable=False),
        sa.Column("net_r", sa.Float(), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_hypothetical", sa.Boolean(), nullable=False),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("versions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(origin = 'review') = (agent_run_id IS NOT NULL) "
            "AND (origin = 'paper') = (account_id IS NOT NULL)",
            name=op.f("ck_memory_episodes_origin_has_source"),
        ),
        sa.CheckConstraint(
            "origin IN ('review', 'paper')", name=op.f("ck_memory_episodes_origin_known")
        ),
        sa.CheckConstraint(
            "available_at >= decision_at", name=op.f("ck_memory_episodes_outcome_after_decision")
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
            name=op.f("fk_memory_episodes_account_id_trading_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["agent_run_id"],
            ["agent_runs.id"],
            name=op.f("fk_memory_episodes_agent_run_id_agent_runs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memory_episodes")),
        sa.UniqueConstraint("account_id", "setup_id", name="uq_memory_episodes_account_setup"),
        sa.UniqueConstraint("agent_run_id", name="uq_memory_episodes_agent_run_id"),
    )
    op.create_index(
        "ix_memory_episodes_available", "memory_episodes", ["available_at"], unique=False
    )
    op.create_index(
        "ix_memory_episodes_definition",
        "memory_episodes",
        ["definition", "available_at"],
        unique=False,
    )
    op.create_table(
        "memory_reflections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("episode_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("effort", sa.String(length=16), nullable=True),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("prompt_digest", sa.String(length=64), nullable=True),
        sa.Column("max_total_tokens", sa.BigInteger(), nullable=False),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("transcript", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("tool_calls", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("review_status", sa.String(length=16), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.String(length=64), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("input_tokens", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "cache_read_tokens", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "cache_write_tokens", sa.BigInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("estimated_cost_usd", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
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
            "(status = 'succeeded') = (review_status IS NOT NULL)",
            name=op.f("ck_memory_reflections_only_finished_is_reviewed"),
        ),
        sa.CheckConstraint(
            "review_status IN ('draft', 'approved', 'rejected', 'revoked')",
            name=op.f("ck_memory_reflections_review_status_known"),
        ),
        sa.CheckConstraint(
            "review_status IS NULL OR review_status = 'draft' "
            "OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name=op.f("ck_memory_reflections_reviewed_has_reviewer"),
        ),
        sa.ForeignKeyConstraint(
            ["episode_id"],
            ["memory_episodes.id"],
            name=op.f("fk_memory_reflections_episode_id_memory_episodes"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memory_reflections")),
    )
    op.create_index(
        "ix_memory_reflections_episode",
        "memory_reflections",
        ["episode_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_memory_reflections_status_created",
        "memory_reflections",
        ["status", "created_at"],
        unique=False,
    )


def _refuse_if_memory_would_be_lost() -> None:
    """模擬交易的案例會重新產生；審查的案例與反思不會。不默默刪除：停下來讓使用者決定。"""
    kept = op.get_bind().scalar(
        sa.text(
            "SELECT (SELECT count(*) FROM memory_reflections)"
            " + (SELECT count(*) FROM memory_episodes WHERE origin = 'review')"
        )
    )
    if kept:
        raise RuntimeError(
            f"有 {kept} 筆反思或審查案例，降版之後無法重新產生。"
            "請先備份並自行刪除，再執行 downgrade"
        )


def downgrade() -> None:
    _refuse_if_memory_would_be_lost()
    op.drop_index("ix_memory_reflections_status_created", table_name="memory_reflections")
    op.drop_index("ix_memory_reflections_episode", table_name="memory_reflections")
    op.drop_table("memory_reflections")
    op.drop_index("ix_memory_episodes_definition", table_name="memory_episodes")
    op.drop_index("ix_memory_episodes_available", table_name="memory_episodes")
    op.drop_table("memory_episodes")
