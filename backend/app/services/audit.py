"""稽核紀錄：高風險或會改變系統狀態的操作都要留下紀錄。"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models import AuditLog


def record_audit(
    db: AsyncSession | Session,
    *,
    actor: str,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    request_ip: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """把稽核紀錄加入目前的交易；由呼叫端負責 commit，確保與業務操作同進同退。"""
    db.add(
        AuditLog(
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=target_id,
            request_ip=request_ip,
            detail=detail,
        )
    )
