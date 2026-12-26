"""V2 research lab

新增策略研究的實驗（research_experiments）與封存資料的開封紀錄（research_holdout_runs）。
只新增兩張表，不碰既有的資料。

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-27 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json(name: str, *, nullable: bool) -> sa.Column:
    return sa.Column(name, postgresql.JSONB(astext_type=sa.Text()), nullable=nullable)


def _job_columns() -> tuple[sa.Column, ...]:
    return (
        sa.Column("id", sa.Uuid(), nullable=False),
        _json("results", nullable=True),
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
    )


def upgrade() -> None:
    op.create_table(
        "research_experiments",
        *_job_columns(),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=False),
        sa.Column("pattern", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        _json("variants", nullable=False),
        sa.Column("trial_count", sa.Integer(), nullable=False),
        _json("plan", nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("data_key", sa.String(length=32), nullable=False),
        sa.Column("candidate_count", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_experiments")),
        sa.UniqueConstraint("digest", name=op.f("uq_research_experiments_digest")),
    )
    op.create_index("ix_research_experiments_created", "research_experiments", ["created_at"])
    op.create_table(
        "research_holdout_runs",
        *_job_columns(),
        sa.Column("data_key", sa.String(length=32), nullable=False),
        _json("candidates", nullable=False),
        _json("plan", nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_holdout_runs")),
        sa.UniqueConstraint("data_key", name=op.f("uq_research_holdout_runs_data_key")),
    )


def _refuse_if_records_would_be_lost() -> None:
    """試過幾次、封存資料有沒有打開過，刪掉之後就無從得知。停下來讓使用者決定。"""
    kept = op.get_bind().scalar(
        sa.text(
            "SELECT (SELECT count(*) FROM research_experiments)"
            " + (SELECT count(*) FROM research_holdout_runs)"
        )
    )
    if kept:
        raise RuntimeError(
            f"有 {kept} 筆研究紀錄，降版之後會遺失。請先備份並自行刪除，再執行 downgrade"
        )


def downgrade() -> None:
    _refuse_if_records_would_be_lost()
    op.drop_table("research_holdout_runs")
    op.drop_index("ix_research_experiments_created", table_name="research_experiments")
    op.drop_table("research_experiments")
