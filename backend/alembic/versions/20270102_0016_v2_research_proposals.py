"""V2 research proposals

新增 LLM 提出的研究草案（research_proposals）。只新增一張表，不碰既有的資料，沒有外鍵。

Revision ID: 0016
Revises: 0015
Create Date: 2027-01-02 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "research_proposals"
CHECKS = {
    "review_status_known": "review_status IN ('draft', 'blocked', 'registered', 'rejected')",
    "only_finished_is_reviewed": "(status = 'succeeded') = (review_status IS NOT NULL)",
    "reviewed_has_reviewer": (
        "review_status IS NULL OR review_status IN ('draft', 'blocked') "
        "OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)"
    ),
    "registered_has_registration": (
        "(review_status IS NOT NULL AND review_status = 'registered') "
        "= (registration IS NOT NULL)"
    ),
}


def _json(name: str) -> sa.Column:
    return sa.Column(name, postgresql.JSONB(none_as_null=True, astext_type=sa.Text()))


def _time(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _count(name: str, kind: type[sa.Integer] = sa.Integer) -> sa.Column:
    return sa.Column(name, kind(), server_default=sa.text("0"), nullable=False)


def _job_columns() -> tuple[sa.Column, ...]:
    return (
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        _count("attempts"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("task_id", sa.String(length=64), nullable=True),
        sa.Column("requested_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        _time("started_at"),
        _time("finished_at"),
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        *_job_columns(),
        sa.Column("focus", sa.Text(), nullable=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("effort", sa.String(length=16), nullable=True),
        _json("provider_profile"),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("prompt_digest", sa.String(length=64), nullable=True),
        _json("proposal"),
        _json("problems"),
        _count("trial_count"),
        _json("transcript"),
        sa.Column("review_status", sa.String(length=16), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.String(length=64), nullable=True),
        _time("reviewed_at"),
        _json("registration"),
        _count("input_tokens", sa.BigInteger),
        _count("output_tokens", sa.BigInteger),
        _count("cache_read_tokens", sa.BigInteger),
        _count("cache_write_tokens", sa.BigInteger),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        *(
            sa.CheckConstraint(rule, name=op.f(f"ck_{TABLE}_{name}"))
            for name, rule in CHECKS.items()
        ),
    )
    op.create_index(f"ix_{TABLE}_created", TABLE, ["created_at"])


def downgrade() -> None:
    kept = op.get_bind().scalar(sa.select(sa.func.count()).select_from(sa.table(TABLE)))
    if kept:
        raise RuntimeError(
            f"有 {kept} 份研究草案，降版之後會遺失。請先備份並自行刪除，再執行 downgrade"
        )
    op.drop_index(f"ix_{TABLE}_created", table_name=TABLE)
    op.drop_table(TABLE)
