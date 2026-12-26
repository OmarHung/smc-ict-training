"""知識庫：來源與切好的段落。

只有 `approved`、沒有撤回、而且授權允許 `retrieval` 的來源可以被檢索。內容匯入之後不再更動；
要改內容就匯入新的版本，再撤回舊的。撤回的來源保留紀錄：過去的審查引用過它。
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.dataset import CHECKSUM_LENGTH
from app.models.training import ACTOR_LENGTH

SLUG_LENGTH = 64
SOURCE_VERSION_LENGTH = 32
TITLE_LENGTH = 200


class KnowledgeSource(Base):
    __tablename__ = "knowledge_sources"
    __table_args__ = (
        UniqueConstraint("slug", "version", name="uq_knowledge_sources_slug_version"),
        CheckConstraint("status IN ('pending', 'approved', 'revoked')", name="status_known"),
        CheckConstraint(
            "temporal_policy IN ('static_definition', 'dated')", name="temporal_policy_known"
        ),
        CheckConstraint(
            "status = 'pending' OR reviewed_by IS NOT NULL", name="reviewed_unless_pending"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(SLUG_LENGTH), nullable=False)
    version: Mapped[str] = mapped_column(String(SOURCE_VERSION_LENGTH), nullable=False)
    title: Mapped[str] = mapped_column(String(TITLE_LENGTH), nullable=False)
    author: Mapped[str] = mapped_column(String(TITLE_LENGTH), nullable=False)
    license: Mapped[str] = mapped_column(String(TITLE_LENGTH), nullable=False)
    # 授權允許的用途：retrieval（檢索）、training（訓練）
    permitted_uses: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    # static_definition：不隨行情改變的定義；dated：某個時間才知道的內容，檢索時遵守 available_at
    temporal_policy: Mapped[str] = mapped_column(String(32), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    # 匯入時清理掉了哪些東西（隱藏字元、指令、連結……），審核的人應該留意
    findings: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    created_by: Mapped[str] = mapped_column(String(ACTOR_LENGTH), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    reviewed_by: Mapped[str | None] = mapped_column(String(ACTOR_LENGTH))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KnowledgeChunkRecord(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("chunk_key", name="uq_knowledge_chunks_chunk_key"),
        UniqueConstraint("source_id", "position", name="uq_knowledge_chunks_source_position"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"), nullable=False
    )
    # Agent 引用時用的識別碼：<slug>@<version>#<position>
    chunk_key: Mapped[str] = mapped_column(String(128), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    heading: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(CHECKSUM_LENGTH), nullable=False)
    # 在（清理過的）原文裡的行號
    line_start: Mapped[int] = mapped_column(Integer, nullable=False)
    line_end: Mapped[int] = mapped_column(Integer, nullable=False)
