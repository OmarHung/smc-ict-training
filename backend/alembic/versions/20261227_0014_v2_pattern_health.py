"""V2 pattern health

新增每週型態準度的結果（pattern_health_results）。只新增一張表，不碰既有的資料。
降版會刪掉這張表；內容可以由行情重新計算。

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-27 02:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "pattern_health_results"


def _float(name: str, *, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.Float(), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("pattern", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("policy_version", sa.String(length=16), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("event_count", sa.Integer(), nullable=False),
        _float("hit_rate"),
        _float("expected_rate"),
        _float("difference"),
        _float("low"),
        _float("high"),
        _float("baseline_difference", nullable=False),
        _float("z_score"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('holding', 'unclear', 'worse', 'insufficient')",
            name=op.f("ck_pattern_health_results_status_known"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pattern_health_results")),
        sa.UniqueConstraint(
            "as_of", "pattern", "timeframe", "policy_version", name="uq_pattern_health_results_week"
        ),
    )


def downgrade() -> None:
    op.drop_table(TABLE)
