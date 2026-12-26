"""V2 monitoring

監控的檢查結果與警示。兩張都是新的表，不碰既有的資料；內容可以由下一次檢查重新產生。

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-27 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALERTS = "monitoring_alerts"
CHECKS = "monitoring_checks"


def _moment(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        CHECKS,
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        _moment("checked_at"),
        sa.Column("subject_count", sa.Integer(), nullable=False),
        sa.Column("finding_count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_monitoring_checks")),
    )
    op.create_table(
        ALERTS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("check_name", sa.String(32), nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("subject_type", sa.String(32), nullable=False),
        sa.Column("subject_id", sa.String(128), nullable=False),
        sa.Column("subject_name", sa.String(128), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        _moment("first_seen_at"),
        _moment("last_seen_at"),
        _moment("resolved_at", nullable=True),
        _moment("acknowledged_at", nullable=True),
        sa.Column("acknowledged_by", sa.String(64), nullable=True),
        _moment("notified_at", nullable=True),
        _moment("recovery_notified_at", nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "severity IN ('warning', 'critical')", name=op.f("ck_monitoring_alerts_severity_known")
        ),
        sa.CheckConstraint(
            "(acknowledged_at IS NULL) = (acknowledged_by IS NULL)",
            name=op.f("ck_monitoring_alerts_acknowledged_has_actor"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_monitoring_alerts")),
    )
    op.create_index(
        "uq_monitoring_alerts_active",
        ALERTS,
        ["code", "subject_id"],
        unique=True,
        postgresql_where=sa.text("resolved_at IS NULL"),
    )
    op.create_index("ix_monitoring_alerts_first_seen", ALERTS, ["first_seen_at"])


def downgrade() -> None:
    op.drop_table(ALERTS)
    op.drop_table(CHECKS)
