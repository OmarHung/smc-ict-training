"""監控 API 的應用層流程（async）。檢查由排程觸發的 worker 進行；API 只讀取結果。"""

import asyncio
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError
from app.models import MonitoringAlert, MonitoringCheck
from app.modules.monitoring.pattern_health import baseline_of
from app.schemas.model_drift import ModelDriftReport
from app.schemas.monitoring import (
    MonitoringAlertOut,
    MonitoringCheckOut,
    MonitoringOverviewOut,
    PatternHealthOut,
)
from app.services.audit import record_audit
from app.services.model_drift import latest_report
from app.services.monitoring_checks import CHECKS
from app.services.monitoring_notify import TEST_TEXT, NotificationError, send_text
from app.services.monitoring_run import stale_after
from app.services.pattern_health import latest_results


async def get_overview(db: AsyncSession, settings: Settings) -> MonitoringOverviewOut:
    order = {check.value: index for index, check in enumerate(CHECKS)}
    checks = [row for row in await db.scalars(select(MonitoringCheck)) if row.name in order]
    alerts = (
        await db.scalars(
            select(MonitoringAlert).where(MonitoringAlert.resolved_at.is_(None))
            # critical 的字母順序在 warning 之前
            .order_by(MonitoringAlert.severity, MonitoringAlert.first_seen_at, MonitoringAlert.id)
        )
    ).all()
    # 以最舊的那一項為準：任何一項沒有在跑，都不能說「沒有問題」
    checked_at = min((row.checked_at for row in checks), default=None)
    is_stale = (
        checked_at is None
        or len(checks) < len(order)
        or datetime.now(UTC) - checked_at > stale_after(settings)
    )
    return MonitoringOverviewOut(
        checked_at=checked_at,
        is_stale=is_stale,
        interval_seconds=settings.monitoring_interval_seconds,
        review_trades=settings.monitoring_review_trades,
        notifications_enabled=settings.alert_webhook_url is not None,
        unacknowledged_count=sum(alert.acknowledged_at is None for alert in alerts),
        checks=[
            MonitoringCheckOut.model_validate(row)
            for row in sorted(checks, key=lambda row: order[row.name])
        ],
        alerts=[MonitoringAlertOut.model_validate(alert) for alert in alerts],
    )


async def list_pattern_health(db: AsyncSession) -> list[PatternHealthOut]:
    """最近一次每週計算的結果；還沒有算過時是空的。"""
    found = []
    for row in await db.scalars(latest_results()):
        baseline = baseline_of(row.pattern, row.timeframe)
        fields = PatternHealthOut.model_fields.keys() - {"label"}
        found.append(
            PatternHealthOut(
                label=baseline.label if baseline else row.pattern,
                **{name: getattr(row, name) for name in fields},
            )
        )
    return found


async def get_model_drift(settings: Settings) -> ModelDriftReport | None:
    """最近一週的模型漂移；還沒有算過時是空的。"""
    return await asyncio.to_thread(latest_report, settings.ml_dir)


async def list_resolved(
    db: AsyncSession, *, limit: int, offset: int
) -> tuple[list[MonitoringAlertOut], int]:
    """已經恢復的警示，最近恢復的在前。"""
    is_resolved = MonitoringAlert.resolved_at.is_not(None)
    total = await db.scalar(select(func.count()).select_from(MonitoringAlert).where(is_resolved))
    rows = await db.scalars(
        select(MonitoringAlert)
        .where(is_resolved)
        .order_by(MonitoringAlert.resolved_at.desc(), MonitoringAlert.id)
        .limit(limit)
        .offset(offset)
    )
    return [MonitoringAlertOut.model_validate(row) for row in rows], total or 0


async def acknowledge(
    db: AsyncSession, alert_id: uuid.UUID, *, actor: str, request_ip: str | None
) -> MonitoringAlertOut:
    """標示為看過了。已經看過的再按一次不會改變是誰、什麼時候看的。"""
    alert = await db.get(MonitoringAlert, alert_id, with_for_update=True)
    if alert is None:
        raise NotFoundError(f"找不到警示 {alert_id}")
    if alert.acknowledged_at is None:
        alert.acknowledged_at = datetime.now(UTC)
        alert.acknowledged_by = actor
        record_audit(
            db,
            actor=actor,
            action="monitoring.alert.acknowledge",
            target_type="monitoring_alert",
            target_id=str(alert.id),
            request_ip=request_ip,
            detail={"code": alert.code, "subject": alert.subject_name},
        )
        await db.commit()
    return MonitoringAlertOut.model_validate(alert)


async def send_test_notification(
    db: AsyncSession, settings: Settings, *, actor: str, request_ip: str | None
) -> None:
    if settings.alert_webhook_url is None:
        raise AppError(
            "NOTIFICATIONS_NOT_CONFIGURED", "沒有設定 ALERT_WEBHOOK_URL", status_code=409
        )
    try:
        await asyncio.to_thread(send_text, settings, TEST_TEXT)
    except NotificationError as exc:
        raise AppError("NOTIFICATION_FAILED", str(exc), status_code=502) from exc
    record_audit(
        db, actor=actor, action="monitoring.notification.test", request_ip=request_ip, detail={}
    )
    await db.commit()
