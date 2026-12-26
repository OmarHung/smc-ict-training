"""V2 LLM evaluation

新增 LLM 評估（llm_evaluations），以及審查關掉的資料來源（llm_review_sets.disabled_sources）。
只新增一張表與一個有預設值的欄位：既有的審查都是「沒有關掉任何來源」，內容不變。

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-27 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "llm_evaluations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("pipeline", sa.String(length=16), nullable=False),
        sa.Column("repeats", sa.Integer(), nullable=False),
        sa.Column("max_total_tokens", sa.BigInteger(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("effort", sa.String(length=16), nullable=True),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("suite_version", sa.String(length=16), nullable=False),
        sa.Column("suite_digest", sa.String(length=64), nullable=False),
        sa.Column("prompt_digest", sa.String(length=64), nullable=True),
        sa.Column("tool_version", sa.String(length=16), nullable=True),
        sa.Column(
            "results",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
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
            "pipeline IN ('multi_agent', 'single_agent')",
            name=op.f("ck_llm_evaluations_pipeline_known"),
        ),
        sa.CheckConstraint("repeats >= 1", name=op.f("ck_llm_evaluations_repeats_positive")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_evaluations")),
    )
    op.create_index(
        "ix_llm_evaluations_status_created",
        "llm_evaluations",
        ["status", "created_at"],
        unique=False,
    )
    op.add_column(
        "llm_review_sets",
        sa.Column(
            "disabled_sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )


def _refuse_if_results_would_be_lost() -> None:
    """評估花過錢；而沒有這個欄位時，關掉來源的審查看起來會和完整的一樣。停下來讓使用者決定。"""
    kept = op.get_bind().scalar(
        sa.text(
            "SELECT (SELECT count(*) FROM llm_evaluations)"
            " + (SELECT count(*) FROM llm_review_sets WHERE disabled_sources <> '[]'::jsonb)"
        )
    )
    if kept:
        raise RuntimeError(
            f"有 {kept} 筆 LLM 評估或關掉資料來源的審查，降版之後會遺失。"
            "請先備份並自行刪除，再執行 downgrade"
        )


def downgrade() -> None:
    _refuse_if_results_would_be_lost()
    op.drop_column("llm_review_sets", "disabled_sources")
    op.drop_index("ix_llm_evaluations_status_created", table_name="llm_evaluations")
    op.drop_table("llm_evaluations")
