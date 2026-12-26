"""Phase 6 backtesting

新增回測：backtest_jobs（回測工作：完整設定、用了哪些市場資料）、
backtest_results（每個策略一筆：純規則的基準，以及每個 AI 過濾；績效報告、與基準的比較、結果雜湊）、
backtest_trades（逐筆交易：每一次成交、成本的拆分、進場當下的 Setup 與模型分數）、
backtest_equity_curves（權益曲線）、backtest_metrics（分組績效）。

回測用過的模型不可以刪除（backtest_results.model_id 是 RESTRICT）。

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-26 03:28:34.921797+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "backtest_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("spec_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("backtest_version", sa.String(length=16), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("symbols", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("range_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("range_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stage", sa.String(length=16), nullable=True),
        sa.Column("source_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("source_data_version", sa.String(length=64), nullable=True),
        sa.Column("warnings", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_backtest_jobs")),
    )
    op.create_index(
        "ix_backtest_jobs_status_created", "backtest_jobs", ["status", "created_at"], unique=False
    )
    op.create_table(
        "backtest_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("variant", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_baseline", sa.Boolean(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=True),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("trade_count", sa.Integer(), nullable=False),
        sa.Column("net_profit", sa.Float(), nullable=False),
        sa.Column("total_return_pct", sa.Float(), nullable=False),
        sa.Column("max_drawdown_pct", sa.Float(), nullable=False),
        sa.Column("win_rate", sa.Float(), nullable=True),
        sa.Column("profit_factor", sa.Float(), nullable=True),
        sa.Column("average_r", sa.Float(), nullable=True),
        sa.Column("sharpe", sa.Float(), nullable=True),
        sa.Column("verdict", sa.String(length=32), nullable=True),
        sa.Column("out_of_sample_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("in_sample_trades", sa.Integer(), nullable=True),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("comparison", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "is_baseline = (model_id IS NULL)",
            name=op.f("ck_backtest_results_baseline_has_no_model"),
        ),
        sa.CheckConstraint(
            "is_baseline = (verdict IS NULL)",
            name=op.f("ck_backtest_results_baseline_has_no_verdict"),
        ),
        sa.CheckConstraint(
            "in_sample_trades BETWEEN 0 AND trade_count",
            name=op.f("ck_backtest_results_in_sample_trades_within_trades"),
        ),
        sa.CheckConstraint(
            "trade_count >= 0", name=op.f("ck_backtest_results_trade_count_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["backtest_jobs.id"],
            name=op.f("fk_backtest_results_job_id_backtest_jobs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["model_id"],
            ["model_registry.id"],
            name=op.f("fk_backtest_results_model_id_model_registry"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_backtest_results")),
        sa.UniqueConstraint("job_id", "position", name="uq_backtest_results_job_position"),
        sa.UniqueConstraint("job_id", "variant", name="uq_backtest_results_job_variant"),
    )
    op.create_table(
        "backtest_equity_curves",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("result_id", sa.Uuid(), nullable=False),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("balance", sa.Float(), nullable=False),
        sa.Column("equity", sa.Float(), nullable=False),
        sa.Column("equity_low", sa.Float(), nullable=False),
        sa.Column("drawdown_pct", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(
            ["result_id"],
            ["backtest_results.id"],
            name=op.f("fk_backtest_equity_curves_result_id_backtest_results"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_backtest_equity_curves")),
        sa.UniqueConstraint("result_id", "time", name="uq_backtest_equity_curves_result_time"),
    )
    op.create_table(
        "backtest_metrics",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("result_id", sa.Uuid(), nullable=False),
        sa.Column("dimension", sa.String(length=24), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("trades", sa.Integer(), nullable=False),
        sa.Column("wins", sa.Integer(), nullable=False),
        sa.Column("losses", sa.Integer(), nullable=False),
        sa.Column("win_rate", sa.Float(), nullable=True),
        sa.Column("win_rate_low", sa.Float(), nullable=True),
        sa.Column("win_rate_high", sa.Float(), nullable=True),
        sa.Column("net_profit", sa.Float(), nullable=False),
        sa.Column("gross_profit_before_costs", sa.Float(), nullable=False),
        sa.Column("fees", sa.Float(), nullable=False),
        sa.Column("slippage", sa.Float(), nullable=False),
        sa.Column("funding", sa.Float(), nullable=False),
        sa.Column("profit_factor", sa.Float(), nullable=True),
        sa.Column("expectancy", sa.Float(), nullable=True),
        sa.Column("average_r", sa.Float(), nullable=True),
        sa.Column("average_r_before_costs", sa.Float(), nullable=True),
        sa.Column("total_r", sa.Float(), nullable=False),
        sa.Column("average_win_r", sa.Float(), nullable=True),
        sa.Column("average_loss_r", sa.Float(), nullable=True),
        sa.Column("average_holding_seconds", sa.Float(), nullable=True),
        sa.Column("is_small_sample", sa.Boolean(), nullable=False),
        sa.CheckConstraint("trades >= 0", name=op.f("ck_backtest_metrics_trades_not_negative")),
        sa.ForeignKeyConstraint(
            ["result_id"],
            ["backtest_results.id"],
            name=op.f("fk_backtest_metrics_result_id_backtest_results"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_backtest_metrics")),
        sa.UniqueConstraint(
            "result_id", "dimension", "key", name="uq_backtest_metrics_result_dimension_key"
        ),
    )
    op.create_table(
        "backtest_trades",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("result_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("setup_id", sa.String(length=32), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("definition", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exit_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("exit_price", sa.Float(), nullable=False),
        sa.Column("contracts", sa.Float(), nullable=False),
        sa.Column("notional", sa.Float(), nullable=False),
        sa.Column("stop_loss", sa.Float(), nullable=False),
        sa.Column("take_profit", sa.Float(), nullable=False),
        sa.Column("initial_risk", sa.Float(), nullable=False),
        sa.Column("gross_pnl", sa.Float(), nullable=False),
        sa.Column("fees", sa.Float(), nullable=False),
        sa.Column("slippage_cost", sa.Float(), nullable=False),
        sa.Column("funding", sa.Float(), nullable=False),
        sa.Column("net_pnl", sa.Float(), nullable=False),
        sa.Column("r_gross", sa.Float(), nullable=False),
        sa.Column("r_net", sa.Float(), nullable=False),
        sa.Column("exit_reason", sa.String(length=24), nullable=False),
        sa.Column("sessions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("trend", sa.String(length=24), nullable=True),
        sa.Column("volatility", sa.String(length=24), nullable=True),
        sa.Column("scores", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("setup", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fills", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("notes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("contracts > 0", name=op.f("ck_backtest_trades_contracts_positive")),
        sa.CheckConstraint(
            "entry_time > detected_at", name=op.f("ck_backtest_trades_entry_after_detection")
        ),
        sa.CheckConstraint(
            "exit_time >= entry_time", name=op.f("ck_backtest_trades_exit_not_before_entry")
        ),
        sa.CheckConstraint(
            "initial_risk > 0", name=op.f("ck_backtest_trades_initial_risk_positive")
        ),
        sa.ForeignKeyConstraint(
            ["result_id"],
            ["backtest_results.id"],
            name=op.f("fk_backtest_trades_result_id_backtest_results"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_backtest_trades")),
        sa.UniqueConstraint("result_id", "sequence", name="uq_backtest_trades_result_sequence"),
    )
    op.create_index(
        "ix_backtest_trades_result_entry",
        "backtest_trades",
        ["result_id", "entry_time"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_backtest_trades_result_entry", table_name="backtest_trades")
    op.drop_table("backtest_trades")
    op.drop_table("backtest_metrics")
    op.drop_table("backtest_equity_curves")
    op.drop_table("backtest_results")
    op.drop_index("ix_backtest_jobs_status_created", table_name="backtest_jobs")
    op.drop_table("backtest_jobs")
