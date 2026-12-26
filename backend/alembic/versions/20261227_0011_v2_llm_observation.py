"""V2 LLM observation

審查可以跟著一個模擬帳戶（llm_review_sets.account_id），一個帳戶同時只有一份進行中的旁觀。
只新增一個可以是 NULL 的欄位：既有的審查都不是旁觀，內容不變。

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-27 00:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "llm_review_sets"
INDEX = "uq_llm_review_sets_observing_account"
FOREIGN_KEY = "fk_llm_review_sets_account_id_trading_accounts"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("account_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f(FOREIGN_KEY), TABLE, "trading_accounts", ["account_id"], ["id"], ondelete="RESTRICT"
    )
    op.create_index(
        INDEX,
        TABLE,
        ["account_id"],
        unique=True,
        postgresql_where=sa.text("status = 'observing'"),
    )


def _refuse_if_results_would_be_lost() -> None:
    """沒有這個欄位時，旁觀的判斷就不知道屬於哪個帳戶。停下來讓使用者決定。"""
    kept = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM llm_review_sets WHERE account_id IS NOT NULL")
    )
    if kept:
        raise RuntimeError(
            f"有 {kept} 份模擬交易的旁觀，降版之後會不知道它們屬於哪個帳戶。"
            "請先備份並自行刪除，再執行 downgrade"
        )


def downgrade() -> None:
    _refuse_if_results_would_be_lost()
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_constraint(op.f(FOREIGN_KEY), TABLE, type_="foreignkey")
    op.drop_column(TABLE, "account_id")
