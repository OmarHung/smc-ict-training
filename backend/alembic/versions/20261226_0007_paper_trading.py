"""Phase 7 paper trading

新增模擬交易：trading_strategies / strategy_versions（策略與它的每一個版本：完整的設定與當時的
規則、Setup、特徵、撮合引擎版本）、trading_accounts（模擬帳戶 = 一次模擬交易；只接受 mode =
'paper'）、trading_signals（每一個 Setup 與決策：進場的、被拒絕的、沒有進場的）、
trading_orders（進場單與它的結局）、trading_positions（還持有的與已經出場的部位）、
trading_transactions（每一筆讓餘額改變的事：成交與資金費率）、trading_equity_points（權益）。

模擬交易用過的模型不可以刪除（strategy_versions.model_id 是 RESTRICT）。

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-26 06:54:05.188305+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "trading_strategies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trading_strategies")),
        sa.UniqueConstraint("name", name="uq_trading_strategies_name"),
    )
    op.create_table(
        "strategy_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("strategy_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("rule_version", sa.String(length=16), nullable=False),
        sa.Column("setup_version", sa.String(length=16), nullable=False),
        sa.Column("feature_version", sa.String(length=16), nullable=False),
        sa.Column("engine_version", sa.String(length=16), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=True),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(model_id IS NULL) = (threshold IS NULL)",
            name=op.f("ck_strategy_versions_model_has_threshold"),
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_strategy_versions_version_positive")),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["model_registry.id"],
            name=op.f("fk_strategy_versions_model_id_model_registry"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["strategy_id"],
            ["trading_strategies.id"],
            name=op.f("fk_strategy_versions_strategy_id_trading_strategies"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_strategy_versions")),
        sa.UniqueConstraint(
            "strategy_id", "fingerprint", name="uq_strategy_versions_strategy_fingerprint"
        ),
        sa.UniqueConstraint("strategy_id", "version", name="uq_strategy_versions_strategy_version"),
    )
    op.create_table(
        "trading_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("mode", sa.String(length=8), server_default="paper", nullable=False),
        sa.Column("strategy_version_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="running", nullable=False),
        sa.Column("stop_reason", sa.String(length=16), nullable=True),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("symbols", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("execution_timeframe", sa.String(length=8), nullable=False),
        sa.Column("initial_equity", sa.Float(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=True),
        sa.Column("waiting_for", sa.Text(), nullable=True),
        sa.Column("balance", sa.Float(), nullable=False),
        sa.Column("equity", sa.Float(), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("performance", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("history_checksum", sa.String(length=64), nullable=True),
        sa.Column("source_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("warnings", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ticks", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_tick_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_advanced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "consecutive_failures", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("requested_by", sa.String(length=64), nullable=False),
        sa.Column("stop_requested_by", sa.String(length=64), nullable=True),
        sa.Column("stop_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("mode = 'paper'", name=op.f("ck_trading_accounts_paper_only")),
        sa.CheckConstraint(
            "expires_at > started_at", name=op.f("ck_trading_accounts_expires_after_start")
        ),
        sa.CheckConstraint(
            "initial_equity > 0", name=op.f("ck_trading_accounts_initial_equity_positive")
        ),
        sa.ForeignKeyConstraint(
            ["strategy_version_id"],
            ["strategy_versions.id"],
            name=op.f("fk_trading_accounts_strategy_version_id_strategy_versions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trading_accounts")),
    )
    op.create_index(
        "ix_trading_accounts_status_created",
        "trading_accounts",
        ["status", "created_at"],
        unique=False,
    )
    op.create_table(
        "trading_equity_points",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("balance", sa.Float(), nullable=False),
        sa.Column("equity", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
            name=op.f("fk_trading_equity_points_account_id_trading_accounts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trading_equity_points")),
        sa.UniqueConstraint("account_id", "time", name="uq_trading_equity_points_account_time"),
    )
    op.create_table(
        "trading_orders",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("setup_id", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("order_type", sa.String(length=8), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("stop_loss", sa.Float(), nullable=False),
        sa.Column("take_profit", sa.Float(), nullable=False),
        sa.Column("contracts", sa.Float(), nullable=False),
        sa.Column("risk_amount", sa.Float(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'pending') = (closed_at IS NULL)",
            name=op.f("ck_trading_orders_pending_is_not_closed"),
        ),
        sa.CheckConstraint("contracts > 0", name=op.f("ck_trading_orders_contracts_positive")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
            name=op.f("fk_trading_orders_account_id_trading_accounts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trading_orders")),
        sa.UniqueConstraint("account_id", "setup_id", name="uq_trading_orders_account_setup"),
    )
    op.create_index(
        "ix_trading_orders_account_submitted",
        "trading_orders",
        ["account_id", "submitted_at"],
        unique=False,
    )
    op.create_table(
        "trading_positions",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("setup_id", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("definition", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=True),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("initial_contracts", sa.Float(), nullable=False),
        sa.Column("contracts", sa.Float(), nullable=False),
        sa.Column("notional", sa.Float(), nullable=False),
        sa.Column("initial_stop_loss", sa.Float(), nullable=False),
        sa.Column("stop_loss", sa.Float(), nullable=False),
        sa.Column("take_profit", sa.Float(), nullable=False),
        sa.Column("initial_risk", sa.Float(), nullable=False),
        sa.Column("mark_price", sa.Float(), nullable=True),
        sa.Column("unrealized_pnl", sa.Float(), nullable=True),
        sa.Column("holding_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fees", sa.Float(), nullable=False),
        sa.Column("funding", sa.Float(), nullable=False),
        sa.Column("exit_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_price", sa.Float(), nullable=True),
        sa.Column("gross_pnl", sa.Float(), nullable=True),
        sa.Column("slippage_cost", sa.Float(), nullable=True),
        sa.Column("net_pnl", sa.Float(), nullable=True),
        sa.Column("r_gross", sa.Float(), nullable=True),
        sa.Column("r_net", sa.Float(), nullable=True),
        sa.Column("exit_reason", sa.String(length=24), nullable=True),
        sa.Column("sessions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("trend", sa.String(length=24), nullable=True),
        sa.Column("volatility", sa.String(length=24), nullable=True),
        sa.Column("scores", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fills", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("notes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "(status = 'closed') = (exit_time IS NOT NULL)",
            name=op.f("ck_trading_positions_closed_has_exit"),
        ),
        sa.CheckConstraint(
            "(status = 'closed') = (sequence IS NOT NULL)",
            name=op.f("ck_trading_positions_closed_has_sequence"),
        ),
        sa.CheckConstraint(
            "status IN ('open', 'closed')", name=op.f("ck_trading_positions_status_known")
        ),
        sa.CheckConstraint(
            "initial_contracts > 0", name=op.f("ck_trading_positions_initial_contracts_positive")
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
            name=op.f("fk_trading_positions_account_id_trading_accounts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trading_positions")),
        sa.UniqueConstraint("account_id", "setup_id", name="uq_trading_positions_account_setup"),
    )
    op.create_index(
        "ix_trading_positions_account_status",
        "trading_positions",
        ["account_id", "status", "entry_time"],
        unique=False,
    )
    op.create_table(
        "trading_signals",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("setup_id", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("definition", sa.String(length=64), nullable=False),
        sa.Column("definition_version", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("setup_status", sa.String(length=16), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action", sa.String(length=8), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=True),
        sa.Column("checks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("risk_checks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("stop_loss", sa.Float(), nullable=False),
        sa.Column("take_profit", sa.Float(), nullable=False),
        sa.Column("contracts", sa.Float(), nullable=True),
        sa.Column("notional", sa.Float(), nullable=True),
        sa.Column("margin", sa.Float(), nullable=True),
        sa.Column("risk_amount", sa.Float(), nullable=True),
        sa.Column("risk_budget", sa.Float(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("scored_by", sa.String(length=128), nullable=True),
        sa.Column("sessions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("trend", sa.String(length=24), nullable=True),
        sa.Column("volatility", sa.String(length=24), nullable=True),
        sa.Column("setup", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("features", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
            name=op.f("fk_trading_signals_account_id_trading_accounts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trading_signals")),
        sa.UniqueConstraint("account_id", "setup_id", name="uq_trading_signals_account_setup"),
    )
    op.create_index(
        "ix_trading_signals_account_detected",
        "trading_signals",
        ["account_id", "detected_at"],
        unique=False,
    )
    op.create_table(
        "trading_transactions",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("setup_id", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("contracts", sa.Float(), nullable=True),
        sa.Column("price", sa.Float(), nullable=True),
        sa.Column("reference_price", sa.Float(), nullable=True),
        sa.Column("is_taker", sa.Boolean(), nullable=True),
        sa.Column("fee", sa.Float(), nullable=False),
        sa.Column("rate", sa.Float(), nullable=True),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint("sequence >= 1", name=op.f("ck_trading_transactions_sequence_positive")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
            name=op.f("fk_trading_transactions_account_id_trading_accounts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trading_transactions")),
        sa.UniqueConstraint(
            "account_id", "sequence", name="uq_trading_transactions_account_sequence"
        ),
    )
    op.create_index(
        "ix_trading_transactions_account_time",
        "trading_transactions",
        ["account_id", "time"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_trading_transactions_account_time", table_name="trading_transactions")
    op.drop_table("trading_transactions")
    op.drop_index("ix_trading_signals_account_detected", table_name="trading_signals")
    op.drop_table("trading_signals")
    op.drop_index("ix_trading_positions_account_status", table_name="trading_positions")
    op.drop_table("trading_positions")
    op.drop_index("ix_trading_orders_account_submitted", table_name="trading_orders")
    op.drop_table("trading_orders")
    op.drop_table("trading_equity_points")
    op.drop_index("ix_trading_accounts_status_created", table_name="trading_accounts")
    op.drop_table("trading_accounts")
    op.drop_table("strategy_versions")
    op.drop_table("trading_strategies")
