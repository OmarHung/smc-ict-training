"""Phase 2 market data

新增 market_candles、funding_rates、open_interest、order_book_snapshots、
data_sync_jobs、data_quality_reports。

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-25 15:42:08.007534+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "data_sync_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("symbol_id", sa.Integer(), nullable=False),
        sa.Column("data_type", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=True),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("range_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("range_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("progress_cursor", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rows_fetched", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("rows_inserted", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("rows_updated", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("rows_rejected", sa.Integer(), server_default=sa.text("0"), nullable=False),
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
            ["symbol_id"],
            ["trading_symbols.id"],
            name=op.f("fk_data_sync_jobs_symbol_id_trading_symbols"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_sync_jobs")),
    )
    op.create_index(
        "ix_data_sync_jobs_status_created", "data_sync_jobs", ["status", "created_at"], unique=False
    )
    op.create_index(
        "ix_data_sync_jobs_target",
        "data_sync_jobs",
        ["symbol_id", "data_type", "timeframe"],
        unique=False,
    )
    op.create_table(
        "funding_rates",
        sa.Column("symbol_id", sa.Integer(), nullable=False),
        sa.Column("funding_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "funding_rate", sa.Numeric(precision=24, scale=18, asdecimal=False), nullable=False
        ),
        sa.Column(
            "realized_rate", sa.Numeric(precision=24, scale=18, asdecimal=False), nullable=True
        ),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["symbol_id"],
            ["trading_symbols.id"],
            name=op.f("fk_funding_rates_symbol_id_trading_symbols"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("symbol_id", "funding_time", name=op.f("pk_funding_rates")),
    )
    op.create_table(
        "market_candles",
        sa.Column("symbol_id", sa.Integer(), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("close_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("high", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("low", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("close", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("volume", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column(
            "volume_contracts", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True
        ),
        sa.Column(
            "quote_volume", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True
        ),
        sa.Column("trade_count", sa.BigInteger(), nullable=True),
        sa.Column("is_closed", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "close_time > open_time", name=op.f("ck_market_candles_close_after_open")
        ),
        sa.CheckConstraint("high >= low", name=op.f("ck_market_candles_high_gte_low")),
        sa.CheckConstraint(
            "high >= open AND high >= close AND low <= open AND low <= close",
            name=op.f("ck_market_candles_ohlc_consistent"),
        ),
        sa.CheckConstraint("low > 0", name=op.f("ck_market_candles_positive_price")),
        sa.CheckConstraint("volume >= 0", name=op.f("ck_market_candles_non_negative_volume")),
        sa.ForeignKeyConstraint(
            ["symbol_id"],
            ["trading_symbols.id"],
            name=op.f("fk_market_candles_symbol_id_trading_symbols"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "symbol_id", "timeframe", "open_time", name=op.f("pk_market_candles")
        ),
    )
    op.create_table(
        "open_interest",
        sa.Column("symbol_id", sa.Integer(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "open_interest", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False
        ),
        sa.Column(
            "open_interest_base", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True
        ),
        sa.Column(
            "open_interest_usd", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True
        ),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["symbol_id"],
            ["trading_symbols.id"],
            name=op.f("fk_open_interest_symbol_id_trading_symbols"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("symbol_id", "observed_at", name=op.f("pk_open_interest")),
    )
    op.create_table(
        "order_book_snapshots",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("symbol_id", sa.Integer(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("best_bid", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True),
        sa.Column("best_ask", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True),
        sa.Column("spread", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True),
        sa.Column("bids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("asks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(
            ["symbol_id"],
            ["trading_symbols.id"],
            name=op.f("fk_order_book_snapshots_symbol_id_trading_symbols"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_book_snapshots")),
    )
    op.create_index(
        "ix_order_book_snapshots_symbol_time",
        "order_book_snapshots",
        ["symbol_id", "captured_at"],
        unique=False,
    )
    op.create_table(
        "data_quality_reports",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("symbol_id", sa.Integer(), nullable=False),
        sa.Column("sync_job_id", sa.Uuid(), nullable=True),
        sa.Column("data_type", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=True),
        sa.Column("range_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("range_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "checked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("total_rows", sa.Integer(), nullable=False),
        sa.Column("expected_rows", sa.Integer(), nullable=False),
        sa.Column("missing_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("invalid_count", sa.Integer(), nullable=False),
        sa.Column("unclosed_count", sa.Integer(), nullable=False),
        sa.Column("gaps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("issues", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["symbol_id"],
            ["trading_symbols.id"],
            name=op.f("fk_data_quality_reports_symbol_id_trading_symbols"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["sync_job_id"],
            ["data_sync_jobs.id"],
            name=op.f("fk_data_quality_reports_sync_job_id_data_sync_jobs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_quality_reports")),
    )
    op.create_index(
        "ix_data_quality_reports_target",
        "data_quality_reports",
        ["symbol_id", "timeframe", "checked_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_data_quality_reports_target", table_name="data_quality_reports")
    op.drop_table("data_quality_reports")
    op.drop_index("ix_order_book_snapshots_symbol_time", table_name="order_book_snapshots")
    op.drop_table("order_book_snapshots")
    op.drop_table("open_interest")
    op.drop_table("market_candles")
    op.drop_table("funding_rates")
    op.drop_index("ix_data_sync_jobs_target", table_name="data_sync_jobs")
    op.drop_index("ix_data_sync_jobs_status_created", table_name="data_sync_jobs")
    op.drop_table("data_sync_jobs")
