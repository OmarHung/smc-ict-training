"""監控 API 的 response schema。"""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class MonitoringCheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    status: Literal["ok", "problem", "error"] = Field(
        description="error：檢查本身沒有成功，不知道有沒有問題"
    )
    checked_at: datetime
    subject_count: int
    finding_count: int


class MonitoringAlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    check_name: str
    code: str
    severity: Literal["warning", "critical"]
    subject_type: str
    subject_id: str
    subject_name: str
    message: str
    details: dict[str, Any]
    first_seen_at: datetime
    last_seen_at: datetime
    resolved_at: datetime | None
    acknowledged_at: datetime | None
    acknowledged_by: str | None
    notified_at: datetime | None


class MonitoringOverviewOut(BaseModel):
    checked_at: datetime | None = Field(description="最近一次檢查；從來沒有檢查過時是空值")
    is_stale: bool = Field(description="監控本身停了：這時沒有警示不代表沒有問題")
    interval_seconds: int
    review_trades: int
    notifications_enabled: bool = Field(description="有沒有設定主動通知（不回傳網址）")
    unacknowledged_count: int = Field(description="進行中、還沒有人看過的警示")
    checks: list[MonitoringCheckOut]
    alerts: list[MonitoringAlertOut] = Field(description="進行中的警示，需要處理的在前")


class NotificationTestOut(BaseModel):
    sent: bool
