"""Phase 1 foundation：exchanges、trading_symbols、system_events、audit_logs

Revision ID: 0001
Revises:
Create Date: 2026-12-25 15:24:39.485023+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=True),
        sa.Column("target_id", sa.String(length=64), nullable=True),
        sa.Column("request_ip", sa.String(length=64), nullable=True),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"], unique=False)
    op.create_index("ix_audit_logs_occurred_at", "audit_logs", ["occurred_at"], unique=False)
    op.create_table(
        "exchanges",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "capabilities",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exchanges")),
        sa.UniqueConstraint("code", name=op.f("uq_exchanges_code")),
    )
    op.create_table(
        "system_events",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("level", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_system_events")),
    )
    op.create_index("ix_system_events_occurred_at", "system_events", ["occurred_at"], unique=False)
    op.create_index(
        "ix_system_events_source_event_type",
        "system_events",
        ["source", "event_type"],
        unique=False,
    )
    op.create_table(
        "trading_symbols",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("exchange_id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=64), nullable=False),
        sa.Column("market_type", sa.String(length=16), server_default="swap", nullable=False),
        sa.Column("base_asset", sa.String(length=16), nullable=True),
        sa.Column("quote_asset", sa.String(length=16), nullable=True),
        sa.Column("settle_asset", sa.String(length=16), nullable=True),
        sa.Column(
            "contract_value", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True
        ),
        sa.Column("contract_value_currency", sa.String(length=16), nullable=True),
        sa.Column(
            "contract_multiplier",
            sa.Numeric(precision=30, scale=12, asdecimal=False),
            nullable=True,
        ),
        sa.Column("tick_size", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True),
        sa.Column("lot_size", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True),
        sa.Column(
            "min_order_size", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True
        ),
        sa.Column(
            "max_leverage", sa.Numeric(precision=30, scale=12, asdecimal=False), nullable=True
        ),
        sa.Column("listed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("spec_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_spec", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["exchange_id"],
            ["exchanges.id"],
            name=op.f("fk_trading_symbols_exchange_id_exchanges"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trading_symbols")),
        sa.UniqueConstraint("exchange_id", "symbol", name="uq_trading_symbols_exchange_symbol"),
    )


def downgrade() -> None:
    op.drop_table("trading_symbols")
    op.drop_index("ix_system_events_source_event_type", table_name="system_events")
    op.drop_index("ix_system_events_occurred_at", table_name="system_events")
    op.drop_table("system_events")
    op.drop_table("exchanges")
    op.drop_index("ix_audit_logs_occurred_at", table_name="audit_logs")
    op.drop_index("ix_audit_logs_action", table_name="audit_logs")
    op.drop_table("audit_logs")
