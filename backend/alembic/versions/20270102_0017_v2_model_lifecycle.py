"""V2 model lifecycle

新舊模型的比較（model_challenges）與啟用、替換、回復的歷史（model_activations）。
只新增兩張表，不改變既有的資料。

Revision ID: 0017
Revises: 0016
Create Date: 2027-01-02 00:00:01+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHALLENGES = "model_challenges"
ACTIVATIONS = "model_activations"


def _reference(table: str, column: str, target: str, *, nullable: bool = True) -> sa.Column:
    name = f"fk_{table}_{column}_{target}"
    return sa.Column(
        column,
        sa.Uuid(),
        sa.ForeignKey(f"{target}.id", name=op.f(name), ondelete="RESTRICT"),
        nullable=nullable,
    )


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )


def _json(name: str, *, nullable: bool) -> sa.Column:
    return sa.Column(name, postgresql.JSONB(astext_type=sa.Text()), nullable=nullable)


def _create_challenges() -> None:
    op.create_table(
        CHALLENGES,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("task_id", sa.String(length=64), nullable=True),
        sa.Column("requested_by", sa.String(length=64), nullable=False),
        _created_at(),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        _reference(CHALLENGES, "champion_id", "model_registry", nullable=False),
        _reference(CHALLENGES, "challenger_id", "model_registry"),
        _reference(CHALLENGES, "dataset_version_id", "dataset_versions"),
        _reference(CHALLENGES, "training_job_id", "training_jobs"),
        sa.Column("stage", sa.String(length=16), nullable=True),
        _json("policy", nullable=False),
        _json("report", nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{CHALLENGES}")),
        sa.UniqueConstraint("champion_id", "challenger_id", name="uq_model_challenges_pair"),
        sa.CheckConstraint(
            "champion_id <> challenger_id", name=op.f(f"ck_{CHALLENGES}_different_models")
        ),
        sa.CheckConstraint(
            "(status = 'succeeded') = (passed IS NOT NULL)",
            name=op.f(f"ck_{CHALLENGES}_finished_has_result"),
        ),
    )
    op.create_index(f"ix_{CHALLENGES}_challenger", CHALLENGES, ["challenger_id"])


def _create_activations() -> None:
    op.create_table(
        ACTIVATIONS,
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("task", sa.String(length=16), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        _reference(ACTIVATIONS, "model_id", "model_registry", nullable=False),
        _reference(ACTIVATIONS, "previous_model_id", "model_registry"),
        _reference(ACTIVATIONS, "challenge_id", CHALLENGES),
        sa.Column("actor", sa.String(length=64), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{ACTIVATIONS}")),
        sa.CheckConstraint(
            "action IN ('activate', 'rollback', 'deactivate')",
            name=op.f(f"ck_{ACTIVATIONS}_action_known"),
        ),
        sa.CheckConstraint(
            "action <> 'rollback' OR previous_model_id IS NOT NULL",
            name=op.f(f"ck_{ACTIVATIONS}_rollback_has_previous"),
        ),
    )
    op.create_index(f"ix_{ACTIVATIONS}_model", ACTIVATIONS, ["model_id", "id"])


def upgrade() -> None:
    _create_challenges()
    _create_activations()


def downgrade() -> None:
    bind = op.get_bind()
    kept = {
        name: bind.scalar(sa.select(sa.func.count()).select_from(sa.table(name)))
        for name in (ACTIVATIONS, CHALLENGES)
    }
    if any(kept.values()):
        raise RuntimeError(
            f"有 {kept[CHALLENGES]} 份模型比較、{kept[ACTIVATIONS]} 筆啟用紀錄，降版之後會遺失。"
            "請先備份並自行刪除，再執行 downgrade"
        )
    op.drop_index(f"ix_{ACTIVATIONS}_model", table_name=ACTIVATIONS)
    op.drop_table(ACTIVATIONS)
    op.drop_index(f"ix_{CHALLENGES}_challenger", table_name=CHALLENGES)
    op.drop_table(CHALLENGES)
