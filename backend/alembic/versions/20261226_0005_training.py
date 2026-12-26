"""Phase 5 ML training

新增模型訓練：training_jobs（訓練工作）、model_registry（登錄的模型：設定、資料集與特徵版本、
套件版本、評估報告、啟用門檻、是否使用中）、model_artifacts（模型檔）、
model_evaluations（各段資料上的指標）、prediction_records（每筆 Setup 的預測）。

每一種模型同時最多只有一個使用中（部分唯一索引 uq_model_registry_active_task）。

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-26 00:24:27.265288+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "training_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("task", sa.String(length=16), nullable=False),
        sa.Column("algorithm", sa.String(length=32), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("spec_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("training_version", sa.String(length=16), nullable=False),
        sa.Column("stage", sa.String(length=16), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_training_jobs_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_training_jobs")),
    )
    op.create_index(
        "ix_training_jobs_dataset_version", "training_jobs", ["dataset_version_id"], unique=False
    )
    op.create_index(
        "ix_training_jobs_status_created", "training_jobs", ["status", "created_at"], unique=False
    )
    op.create_table(
        "model_registry",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("training_job_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("task", sa.String(length=16), nullable=False),
        sa.Column("algorithm", sa.String(length=32), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("spec_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("training_version", sa.String(length=16), nullable=False),
        sa.Column("feature_version", sa.String(length=16), nullable=False),
        sa.Column("dataset_versions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("dataset_checksum", sa.String(length=64), nullable=False),
        sa.Column("feature_names", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("library_versions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("artifact_checksum", sa.String(length=64), nullable=False),
        sa.Column("artifact_size", sa.Integer(), nullable=False),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("explanation", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("gates", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("beats_baseline", sa.Boolean(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_by", sa.String(length=64), nullable=True),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mlflow_run_id", sa.String(length=64), nullable=True),
        sa.Column("tracking_error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "artifact_size >= 0", name=op.f("ck_model_registry_artifact_size_not_negative")
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_model_registry_version_positive")),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_model_registry_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["training_job_id"],
            ["training_jobs.id"],
            name=op.f("fk_model_registry_training_job_id_training_jobs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_registry")),
        sa.UniqueConstraint("name", "version", name="uq_model_registry_name_version"),
        sa.UniqueConstraint("training_job_id", name="uq_model_registry_training_job"),
    )
    op.create_index(
        "ix_model_registry_dataset_version", "model_registry", ["dataset_version_id"], unique=False
    )
    op.create_index(
        "ix_model_registry_task_created", "model_registry", ["task", "created_at"], unique=False
    )
    op.create_index(
        "uq_model_registry_active_task",
        "model_registry",
        ["task"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_table(
        "model_artifacts",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["model_registry.id"],
            name=op.f("fk_model_artifacts_model_id_model_registry"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("model_id", name=op.f("pk_model_artifacts")),
    )
    op.create_table(
        "model_evaluations",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("split", sa.String(length=16), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "sample_count >= 0", name=op.f("ck_model_evaluations_sample_count_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["model_registry.id"],
            name=op.f("fk_model_evaluations_model_id_model_registry"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_evaluations")),
        sa.UniqueConstraint("model_id", "split", name="uq_model_evaluations_model_split"),
    )
    op.create_table(
        "prediction_records",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("setup_ref", sa.BigInteger(), nullable=False),
        sa.Column("split", sa.String(length=16), nullable=False),
        sa.Column("setup_score", sa.Float(), nullable=False),
        sa.Column("probability_tp", sa.Float(), nullable=True),
        sa.Column("probability_sl", sa.Float(), nullable=True),
        sa.Column("probability_timeout", sa.Float(), nullable=True),
        sa.Column("risk_score", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("expected_r", sa.Float(), nullable=True),
        sa.Column("expected_mfe_r", sa.Float(), nullable=True),
        sa.Column("expected_mae_r", sa.Float(), nullable=True),
        sa.Column("expected_bars_held", sa.Float(), nullable=True),
        sa.Column("contributions", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["model_registry.id"],
            name=op.f("fk_prediction_records_model_id_model_registry"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["setup_ref"],
            ["detected_setups.id"],
            name=op.f("fk_prediction_records_setup_ref_detected_setups"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prediction_records")),
        sa.UniqueConstraint("model_id", "setup_ref", name="uq_prediction_records_model_setup"),
    )
    op.create_index(
        "ix_prediction_records_model_split_score",
        "prediction_records",
        ["model_id", "split", "setup_score"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_prediction_records_model_split_score", table_name="prediction_records")
    op.drop_table("prediction_records")
    op.drop_table("model_evaluations")
    op.drop_table("model_artifacts")
    op.drop_index(
        "uq_model_registry_active_task",
        table_name="model_registry",
        postgresql_where=sa.text("is_active"),
    )
    op.drop_index("ix_model_registry_task_created", table_name="model_registry")
    op.drop_index("ix_model_registry_dataset_version", table_name="model_registry")
    op.drop_table("model_registry")
    op.drop_index("ix_training_jobs_status_created", table_name="training_jobs")
    op.drop_index("ix_training_jobs_dataset_version", table_name="training_jobs")
    op.drop_table("training_jobs")
