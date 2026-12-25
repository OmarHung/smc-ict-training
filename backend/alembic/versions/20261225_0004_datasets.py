"""Phase 4 setup & dataset engine

新增訓練資料集：feature_datasets（資料集）、dataset_versions（每一次建置：配方、各模組版本、
使用的市場資料與內容雜湊），以及版本裡的 detected_setups（偵測到的 Setup）、
feature_records（成立當下的特徵）、labels（Triple Barrier 結果、切分去向與樣本權重）。

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-25 20:22:07.566403+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "feature_datasets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feature_datasets")),
        sa.UniqueConstraint("name", name=op.f("uq_feature_datasets_name")),
    )
    op.create_table(
        "dataset_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("recipe", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("recipe_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("rule_version", sa.String(length=16), nullable=False),
        sa.Column("setup_version", sa.String(length=16), nullable=False),
        sa.Column("feature_version", sa.String(length=16), nullable=False),
        sa.Column("label_version", sa.String(length=16), nullable=False),
        sa.Column("dataset_version", sa.String(length=16), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("symbols", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("range_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("range_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("source_data_version", sa.String(length=64), nullable=True),
        sa.Column("content_checksum", sa.String(length=64), nullable=True),
        sa.Column("setup_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("sample_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("statistics", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("quality", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("quality_status", sa.String(length=8), nullable=True),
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
        sa.CheckConstraint("range_end > range_start", name=op.f("ck_dataset_versions_range_order")),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["feature_datasets.id"],
            name=op.f("fk_dataset_versions_dataset_id_feature_datasets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_versions")),
        sa.UniqueConstraint("dataset_id", "version", name="uq_dataset_versions_dataset_version"),
    )
    op.create_index(
        "ix_dataset_versions_status_created",
        "dataset_versions",
        ["status", "created_at"],
        unique=False,
    )
    op.create_table(
        "detected_setups",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("setup_id", sa.String(length=32), nullable=False),
        sa.Column("symbol_id", sa.Integer(), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("definition", sa.String(length=64), nullable=False),
        sa.Column("definition_version", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidation_reason", sa.String(length=64), nullable=True),
        sa.Column("entry_low", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column(
            "entry_high", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False
        ),
        sa.Column(
            "entry_price", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False
        ),
        sa.Column("stop_loss", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column(
            "take_profit", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False
        ),
        sa.Column(
            "reference_price", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False
        ),
        sa.Column("risk_reward", sa.Float(), nullable=False),
        sa.Column("htf_bias", sa.String(length=16), nullable=True),
        sa.Column("sessions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("trend_regime", sa.String(length=24), nullable=True),
        sa.Column("volatility_regime", sa.String(length=24), nullable=True),
        sa.Column("efficiency_ratio", sa.Float(), nullable=True),
        sa.Column("volatility_ratio", sa.Float(), nullable=True),
        sa.Column("conditions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("failed_required", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("hit_exclusions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("optional_met", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "entry_high >= entry_low", name=op.f("ck_detected_setups_entry_zone_order")
        ),
        sa.CheckConstraint(
            "expires_at > detected_at", name=op.f("ck_detected_setups_expires_after_detected")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_detected_setups_dataset_version_id_dataset_versions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["symbol_id"],
            ["trading_symbols.id"],
            name=op.f("fk_detected_setups_symbol_id_trading_symbols"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_detected_setups")),
        sa.UniqueConstraint(
            "dataset_version_id", "setup_id", name="uq_detected_setups_version_setup"
        ),
    )
    op.create_index(
        "ix_detected_setups_version_detected",
        "detected_setups",
        ["dataset_version_id", "detected_at"],
        unique=False,
    )
    op.create_index(
        "ix_detected_setups_version_symbol",
        "detected_setups",
        ["dataset_version_id", "symbol_id", "timeframe", "detected_at"],
        unique=False,
    )
    op.create_table(
        "feature_records",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("setup_ref", sa.BigInteger(), nullable=False),
        sa.Column("symbol_id", sa.Integer(), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("feature_version", sa.String(length=16), nullable=False),
        sa.Column("source_data_version", sa.String(length=64), nullable=False),
        sa.Column("values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_feature_records_dataset_version_id_dataset_versions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["setup_ref"],
            ["detected_setups.id"],
            name=op.f("fk_feature_records_setup_ref_detected_setups"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["symbol_id"],
            ["trading_symbols.id"],
            name=op.f("fk_feature_records_symbol_id_trading_symbols"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feature_records")),
        sa.UniqueConstraint("setup_ref", name="uq_feature_records_setup_ref"),
    )
    op.create_index(
        "ix_feature_records_version_time",
        "feature_records",
        ["dataset_version_id", "timestamp"],
        unique=False,
    )
    op.create_table(
        "labels",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("setup_ref", sa.BigInteger(), nullable=False),
        sa.Column("label_version", sa.String(length=16), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("is_win", sa.Boolean(), nullable=True),
        sa.Column("entry_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_price", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True),
        sa.Column("realized_r", sa.Float(), nullable=True),
        sa.Column("realized_r_net", sa.Float(), nullable=True),
        sa.Column("mfe_r", sa.Float(), nullable=True),
        sa.Column("mae_r", sa.Float(), nullable=True),
        sa.Column("bars_to_entry", sa.Integer(), nullable=True),
        sa.Column("bars_held", sa.Integer(), nullable=True),
        sa.Column("seconds_to_exit", sa.Float(), nullable=True),
        sa.Column("label_end_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution", sa.String(length=32), nullable=False),
        sa.Column("notes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("split", sa.String(length=16), nullable=True),
        sa.Column("purge_reason", sa.Text(), nullable=True),
        sa.Column("sample_weight", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_labels_dataset_version_id_dataset_versions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["setup_ref"],
            ["detected_setups.id"],
            name=op.f("fk_labels_setup_ref_detected_setups"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_labels")),
        sa.UniqueConstraint("setup_ref", name="uq_labels_setup_ref"),
    )
    op.create_index(
        "ix_labels_version_outcome", "labels", ["dataset_version_id", "outcome"], unique=False
    )
    op.create_index(
        "ix_labels_version_split", "labels", ["dataset_version_id", "split"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_labels_version_split", table_name="labels")
    op.drop_index("ix_labels_version_outcome", table_name="labels")
    op.drop_table("labels")
    op.drop_index("ix_feature_records_version_time", table_name="feature_records")
    op.drop_table("feature_records")
    op.drop_index("ix_detected_setups_version_symbol", table_name="detected_setups")
    op.drop_index("ix_detected_setups_version_detected", table_name="detected_setups")
    op.drop_table("detected_setups")
    op.drop_index("ix_dataset_versions_status_created", table_name="dataset_versions")
    op.drop_table("dataset_versions")
    op.drop_table("feature_datasets")
