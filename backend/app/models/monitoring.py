"""監控：每一項檢查最近一次的結果，以及發現的問題（警示）。"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class MonitoringCheck(Base):
    """一項檢查最近一次的結果；每一項只有一列。`checked_at` 太舊代表監控本身停了。"""

    __tablename__ = "monitoring_checks"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    # ok / problem / error（檢查本身沒有成功，不知道有沒有問題）
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 這一次看了幾個對象、發現幾個問題
    subject_count: Mapped[int] = mapped_column(Integer, nullable=False)
    finding_count: Mapped[int] = mapped_column(Integer, nullable=False)


class MonitoringAlert(Base):
    """一個問題從出現到恢復。恢復之後再發生是新的一筆。"""

    __tablename__ = "monitoring_alerts"
    __table_args__ = (
        CheckConstraint("severity IN ('warning', 'critical')", name="severity_known"),
        CheckConstraint(
            "(acknowledged_at IS NULL) = (acknowledged_by IS NULL)", name="acknowledged_has_actor"
        ),
        Index(
            "uq_monitoring_alerts_active",
            "code",
            "subject_id",
            unique=True,
            postgresql_where=text("resolved_at IS NULL"),
        ),
        Index("ix_monitoring_alerts_first_seen", "first_seen_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    check_name: Mapped[str] = mapped_column(String(32), nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(128), nullable=False)
    subject_name: Mapped[str] = mapped_column(String(128), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 使用者看過了：問題還在，但不再算進「還沒處理」的數量
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[str | None] = mapped_column(String(64))
    # 主動通知送出的時刻；沒有設定通知時是 NULL
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recovery_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PatternHealthResult(Base):
    """一種型態在某一週的準度：最近兩年比隨機好多少，以及和當初相比。寫入之後不再改變。"""

    __tablename__ = "pattern_health_results"
    __table_args__ = (
        UniqueConstraint(
            "as_of", "pattern", "timeframe", "policy_version", name="uq_pattern_health_results_week"
        ),
        CheckConstraint(
            "status IN ('holding', 'unclear', 'worse', 'insufficient')", name="status_known"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    pattern: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(16), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    event_count: Mapped[int] = mapped_column(Integer, nullable=False)
    # 命中率的差（比例，不是百分點）；沒有任何一次出現時是 NULL，區塊太少時沒有區間
    hit_rate: Mapped[float | None] = mapped_column(Float)
    expected_rate: Mapped[float | None] = mapped_column(Float)
    difference: Mapped[float | None] = mapped_column(Float)
    low: Mapped[float | None] = mapped_column(Float)
    high: Mapped[float | None] = mapped_column(Float)
    baseline_difference: Mapped[float] = mapped_column(Float, nullable=False)
    z_score: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
