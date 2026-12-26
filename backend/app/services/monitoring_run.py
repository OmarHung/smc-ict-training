"""執行一輪監控：跑每一項檢查，把發現的問題寫成警示，已經恢復的結案。

- 同一個問題只有一筆進行中的警示；持續存在時只更新內容與最後看到的時刻。
- 某一項檢查本身出錯時，不知道問題還在不在：它的警示保持原樣，不當作已經恢復。
- 監控停了一陣子之後（電腦睡眠、服務重啟）的第一輪不看行情與帳戶有沒有落後：
  模擬交易也剛恢復，正在補資料，這時候提醒只會是誤報。下一輪就正常檢查。
"""

import logging
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.jsonable import json_safe
from app.core.timeframes import ensure_utc
from app.database.locks import LockNotAcquiredError, advisory_lock
from app.models import MonitoringAlert, MonitoringCheck
from app.modules.monitoring.findings import CheckName, Finding, Severity
from app.services.monitoring_checks import CHECKS, CheckResult

logger = logging.getLogger(__name__)

MONITOR_TASK = "monitoring.run"
LOCK_KEY = 0x6D6F6E69746F72
"""監控的 advisory lock（"monitor" 的 ASCII）；帳戶用的是 UUID 的前 8 個位元組，不會相同。"""
MISSED_RUNS = 3
"""錯過幾輪就算監控停過。"""
LAG_CODES = frozenset({"feed_late", "account_stalled"})
CODE_ERROR = "error"
CODE_OK = "ok"
CODE_PROBLEM = "problem"


def stale_after(settings: Settings) -> timedelta:
    """上一次檢查超過多久，就代表監控本身停了。"""
    return timedelta(seconds=MISSED_RUNS * settings.monitoring_interval_seconds)


def _is_resuming(session: Session, settings: Settings, now: datetime) -> bool:
    last = session.scalar(select(func.max(MonitoringCheck.checked_at)))
    return last is None or now - last > stale_after(settings)


def _active(session: Session, check: CheckName) -> dict[tuple[str, str], MonitoringAlert]:
    stmt = select(MonitoringAlert).where(
        MonitoringAlert.check_name == check.value, MonitoringAlert.resolved_at.is_(None)
    )
    return {(row.code, row.subject_id): row for row in session.scalars(stmt)}


def _open(check: CheckName, finding: Finding, now: datetime) -> MonitoringAlert:
    return MonitoringAlert(
        id=uuid.uuid4(),
        check_name=check.value,
        code=finding.code,
        severity=finding.severity.value,
        subject_type=finding.subject_type,
        subject_id=finding.subject_id,
        subject_name=finding.subject_name,
        message=finding.message,
        details=json_safe(dict(finding.details)),
        first_seen_at=now,
        last_seen_at=now,
    )


def _refresh(alert: MonitoringAlert, finding: Finding, now: datetime) -> None:
    alert.severity = finding.severity.value
    alert.message = finding.message
    alert.details = json_safe(dict(finding.details))
    alert.last_seen_at = now


def _reconcile(
    session: Session, check: CheckName, findings: Sequence[Finding], now: datetime
) -> None:
    """讓進行中的警示與這一次發現的問題一致。"""
    active = _active(session, check)
    found = {(finding.code, finding.subject_id): finding for finding in findings}
    for key, finding in found.items():
        if key in active:
            _refresh(active[key], finding, now)
        else:
            session.add(_open(check, finding, now))
            level = logging.ERROR if finding.severity is Severity.CRITICAL else logging.WARNING
            logger.log(level, "監控：%s", finding.message)
    for key, alert in active.items():
        if key not in found:
            alert.resolved_at = now
            logger.info("監控：已恢復 %s %s", alert.code, alert.subject_name)


def _known_only(
    session: Session, check: CheckName, findings: Sequence[Finding]
) -> Sequence[Finding]:
    """剛恢復的那一輪：不新增「落後」的警示；原本就有的照常更新。"""
    active = _active(session, check)
    return [
        finding
        for finding in findings
        if finding.code not in LAG_CODES or (finding.code, finding.subject_id) in active
    ]


def _record(
    session: Session, check: CheckName, now: datetime, status: str, result: CheckResult | None
) -> None:
    row = session.get(MonitoringCheck, check.value) or MonitoringCheck(name=check.value)
    row.status = status
    row.checked_at = now
    row.subject_count = result.subject_count if result else 0
    row.finding_count = len(result.findings) if result else 0
    session.add(row)


def _run_check(
    session: Session, check: CheckName, settings: Settings, now: datetime, *, is_resuming: bool
) -> str:
    try:
        with session.begin_nested():
            result = CHECKS[check](session, settings, now)
            findings = (
                _known_only(session, check, result.findings) if is_resuming else result.findings
            )
            _reconcile(session, check, findings, now)
            kept = CheckResult(result.subject_count, findings)
            status = CODE_PROBLEM if findings else CODE_OK
            _record(session, check, now, status, kept)
        return status
    except Exception:
        logger.exception("監控的檢查 %s 沒有成功", check.value)
        _record(session, check, now, CODE_ERROR, None)
        return CODE_ERROR


def run_monitoring(
    session: Session, settings: Settings, *, now: datetime | None = None
) -> Mapping[str, Any]:
    """跑完所有檢查並 commit。另一個執行者正在跑時不做任何事。"""
    moment = ensure_utc(now) if now else datetime.now(UTC)
    try:
        with advisory_lock(session, LOCK_KEY):
            is_resuming = _is_resuming(session, settings, moment)
            statuses = {
                check.value: _run_check(session, check, settings, moment, is_resuming=is_resuming)
                for check in CHECKS
            }
            session.commit()
            return statuses
    except LockNotAcquiredError:
        return {}
