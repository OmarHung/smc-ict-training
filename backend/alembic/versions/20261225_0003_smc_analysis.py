"""Phase 3 SMC / ICT analysis

新增 analysis_runs（一次分析的範圍、規則版本與設定），以及它產生的結果：
swing_points、market_structures、displacements、fair_value_gaps、order_blocks、
liquidity_zones、liquidity_events、premium_discount_zones、trading_sessions、opening_prices。

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-25 17:35:10.924350+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("symbol_id", sa.Integer(), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("range_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("range_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("rule_version", sa.String(length=16), nullable=False),
        sa.Column("config_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("bars_processed", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("first_bar_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_bar_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("analysed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("missing_bars", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("input_checksum", sa.String(length=64), nullable=True),
        sa.Column("result_counts", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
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
            name=op.f("fk_analysis_runs_symbol_id_trading_symbols"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analysis_runs")),
    )
    op.create_index(
        "ix_analysis_runs_status_created", "analysis_runs", ["status", "created_at"], unique=False
    )
    op.create_index(
        "ix_analysis_runs_target",
        "analysis_runs",
        ["symbol_id", "timeframe", "status", "finished_at"],
        unique=False,
    )
    op.create_table(
        "displacements",
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("candle_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body_atr", sa.Float(), nullable=False),
        sa.Column("body_ratio", sa.Float(), nullable=False),
        sa.Column("volume_ratio", sa.Float(), nullable=True),
        sa.Column("consecutive", sa.Integer(), nullable=False),
        sa.Column("relative_body", sa.Float(), nullable=True),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "confirmed_at > candle_time", name=op.f("ck_displacements_confirmed_after_candle")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_displacements_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_displacements")),
    )
    op.create_index(
        "ix_displacements_run_confirmed", "displacements", ["run_id", "confirmed_at"], unique=False
    )
    op.create_table(
        "fair_value_gaps",
        sa.Column("zone_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("top", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("bottom", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column(
            "invalidation_price",
            sa.Numeric(precision=30, scale=12, asdecimal=False),
            nullable=False,
        ),
        sa.Column("candle_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("fill_ratio", sa.Float(), nullable=False),
        sa.Column("mitigated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("origin_zone_id", sa.Integer(), nullable=True),
        sa.Column("with_displacement", sa.Boolean(), nullable=True),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "confirmed_at > candle_time", name=op.f("ck_fair_value_gaps_confirmed_after_candle")
        ),
        sa.CheckConstraint("top > bottom", name=op.f("ck_fair_value_gaps_top_above_bottom")),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_fair_value_gaps_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fair_value_gaps")),
        sa.UniqueConstraint("run_id", "zone_id", name="uq_fair_value_gaps_run_zone"),
    )
    op.create_index(
        "ix_fair_value_gaps_run_confirmed",
        "fair_value_gaps",
        ["run_id", "confirmed_at"],
        unique=False,
    )
    op.create_table(
        "liquidity_events",
        sa.Column("level_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=8), nullable=False),
        sa.Column("side", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("price", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_liquidity_events_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_liquidity_events")),
    )
    op.create_index(
        "ix_liquidity_events_run_confirmed",
        "liquidity_events",
        ["run_id", "confirmed_at"],
        unique=False,
    )
    op.create_table(
        "liquidity_zones",
        sa.Column("level_id", sa.Integer(), nullable=False),
        sa.Column("side", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("price", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("upper", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("lower", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("candle_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("touches", sa.Integer(), nullable=False),
        sa.Column("scope", sa.String(length=8), nullable=True),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("raided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("swept_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("upper >= lower", name=op.f("ck_liquidity_zones_upper_gte_lower")),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_liquidity_zones_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_liquidity_zones")),
        sa.UniqueConstraint("run_id", "level_id", name="uq_liquidity_zones_run_level"),
    )
    op.create_index(
        "ix_liquidity_zones_run_confirmed",
        "liquidity_zones",
        ["run_id", "confirmed_at"],
        unique=False,
    )
    op.create_table(
        "market_structures",
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("scope", sa.String(length=8), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("level", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("level_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("candle_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trend_before", sa.String(length=8), nullable=True),
        sa.Column("with_displacement", sa.Boolean(), nullable=False),
        sa.Column("after_sweep", sa.Boolean(), nullable=False),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "confirmed_at > candle_time", name=op.f("ck_market_structures_confirmed_after_candle")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_market_structures_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_market_structures")),
    )
    op.create_index(
        "ix_market_structures_run_confirmed",
        "market_structures",
        ["run_id", "confirmed_at"],
        unique=False,
    )
    op.create_table(
        "opening_prices",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("candle_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("price", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_opening_prices_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opening_prices")),
    )
    op.create_index(
        "ix_opening_prices_run_confirmed",
        "opening_prices",
        ["run_id", "confirmed_at"],
        unique=False,
    )
    op.create_table(
        "order_blocks",
        sa.Column("scope", sa.String(length=8), nullable=True),
        sa.Column("break_kind", sa.String(length=8), nullable=True),
        sa.Column("with_fvg", sa.Boolean(), nullable=True),
        sa.Column("zone_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("top", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("bottom", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column(
            "invalidation_price",
            sa.Numeric(precision=30, scale=12, asdecimal=False),
            nullable=False,
        ),
        sa.Column("candle_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("fill_ratio", sa.Float(), nullable=False),
        sa.Column("mitigated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invalidated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("origin_zone_id", sa.Integer(), nullable=True),
        sa.Column("with_displacement", sa.Boolean(), nullable=True),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "confirmed_at > candle_time", name=op.f("ck_order_blocks_confirmed_after_candle")
        ),
        sa.CheckConstraint("top > bottom", name=op.f("ck_order_blocks_top_above_bottom")),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_order_blocks_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_blocks")),
        sa.UniqueConstraint("run_id", "zone_id", name="uq_order_blocks_run_zone"),
    )
    op.create_index(
        "ix_order_blocks_run_confirmed", "order_blocks", ["run_id", "confirmed_at"], unique=False
    )
    op.create_table(
        "premium_discount_zones",
        sa.Column("low", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("low_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("high", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("high_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column(
            "equilibrium", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False
        ),
        sa.Column("ote_low", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("ote_high", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("high > low", name=op.f("ck_premium_discount_zones_high_above_low")),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_premium_discount_zones_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_premium_discount_zones")),
    )
    op.create_index(
        "ix_premium_discount_zones_run_confirmed",
        "premium_discount_zones",
        ["run_id", "confirmed_at"],
        unique=False,
    )
    op.create_table(
        "swing_points",
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("scope", sa.String(length=8), nullable=False),
        sa.Column("price", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("candle_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("label", sa.String(length=4), nullable=True),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "confirmed_at > candle_time", name=op.f("ck_swing_points_confirmed_after_candle")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_swing_points_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_swing_points")),
    )
    op.create_index(
        "ix_swing_points_run_confirmed", "swing_points", ["run_id", "confirmed_at"], unique=False
    )
    op.create_table(
        "trading_sessions",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("high", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("low", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=False),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "end_time > start_time", name=op.f("ck_trading_sessions_end_after_start")
        ),
        sa.CheckConstraint("high >= low", name=op.f("ck_trading_sessions_high_gte_low")),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_trading_sessions_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trading_sessions")),
    )
    op.create_index(
        "ix_trading_sessions_run_confirmed",
        "trading_sessions",
        ["run_id", "confirmed_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_trading_sessions_run_confirmed", table_name="trading_sessions")
    op.drop_table("trading_sessions")
    op.drop_index("ix_swing_points_run_confirmed", table_name="swing_points")
    op.drop_table("swing_points")
    op.drop_index("ix_premium_discount_zones_run_confirmed", table_name="premium_discount_zones")
    op.drop_table("premium_discount_zones")
    op.drop_index("ix_order_blocks_run_confirmed", table_name="order_blocks")
    op.drop_table("order_blocks")
    op.drop_index("ix_opening_prices_run_confirmed", table_name="opening_prices")
    op.drop_table("opening_prices")
    op.drop_index("ix_market_structures_run_confirmed", table_name="market_structures")
    op.drop_table("market_structures")
    op.drop_index("ix_liquidity_zones_run_confirmed", table_name="liquidity_zones")
    op.drop_table("liquidity_zones")
    op.drop_index("ix_liquidity_events_run_confirmed", table_name="liquidity_events")
    op.drop_table("liquidity_events")
    op.drop_index("ix_fair_value_gaps_run_confirmed", table_name="fair_value_gaps")
    op.drop_table("fair_value_gaps")
    op.drop_index("ix_displacements_run_confirmed", table_name="displacements")
    op.drop_table("displacements")
    op.drop_index("ix_analysis_runs_target", table_name="analysis_runs")
    op.drop_index("ix_analysis_runs_status_created", table_name="analysis_runs")
    op.drop_table("analysis_runs")
