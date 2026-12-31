"""保存本地模型的 artifact 與推理設定。"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("llm_review_sets", "llm_evaluations", "memory_reflections")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("provider_profile", postgresql.JSONB(none_as_null=True)))


def downgrade() -> None:
    connection = op.get_bind()
    for name in TABLES:
        table = sa.table(name, sa.column("provider_profile", postgresql.JSONB()))
        has_profile = sa.select(table.c.provider_profile).where(
            table.c.provider_profile.is_not(None)
        )
        if connection.scalar(sa.select(has_profile.exists())):
            raise RuntimeError("有本地 LLM 工作，降版會移除模型與推理設定")
    for table in TABLES:
        op.drop_column(table, "provider_profile")
