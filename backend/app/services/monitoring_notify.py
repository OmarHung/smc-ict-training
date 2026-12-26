"""把警示送到使用者設定的 webhook（Slack 或 Discord）。

- 沒有設定 `ALERT_WEBHOOK_URL` 時不送出任何東西。
- 網址本身就是憑證：不寫進日誌、錯誤訊息與 API 的回應。
- 送不出去時下一輪再試。同一個問題只通知一次，恢復時再通知一次。
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import MonitoringAlert

logger = logging.getLogger(__name__)
# httpx 會把每個請求的完整網址寫進 INFO 日誌；webhook 的網址就是憑證，不可以留在那裡
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

TIMEOUT_SECONDS = 10.0
MAX_PER_RUN = 10
"""一輪最多送幾則，其餘的下一輪再送：通訊軟體會限制傳送的頻率。"""
MAX_TEXT_LENGTH = 1_500
"""Discord 一則最多 2,000 個字。"""
SEVERITY_LABELS = {"critical": "需要處理", "warning": "留意"}
TEST_TEXT = "[測試] SMC/ICT 監控的通知可以送到這裡"


class NotificationError(Exception):
    """沒有送出。訊息可以直接告訴使用者，不含網址。"""


def send_text(settings: Settings, text: str, *, client: httpx.Client | None = None) -> None:
    """送出一則訊息；失敗時丟出 `NotificationError`。"""
    url = settings.alert_webhook_url
    if url is None:
        raise NotificationError("沒有設定 ALERT_WEBHOOK_URL")
    body = text[:MAX_TEXT_LENGTH]
    # Slack 讀 `text`，Discord 讀 `content`；`allowed_mentions` 讓內容裡的 @ 不會真的通知到人
    payload = {"text": body, "content": body, "allowed_mentions": {"parse": []}}
    used = client or httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=False)
    try:
        response = used.post(url.get_secret_value(), json=payload)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise NotificationError(f"通知沒有送出：{type(exc).__name__}") from None
    finally:
        if client is None:
            used.close()
    if not response.is_success:
        raise NotificationError(f"通知沒有送出：對方回應 HTTP {response.status_code}")


def _pending(session: Session) -> Sequence[MonitoringAlert]:
    """還沒通知的問題，以及通知過、已經恢復但還沒告知的。"""
    is_new = MonitoringAlert.resolved_at.is_(None) & MonitoringAlert.notified_at.is_(None)
    is_recovered = (
        MonitoringAlert.resolved_at.is_not(None)
        & MonitoringAlert.notified_at.is_not(None)
        & MonitoringAlert.recovery_notified_at.is_(None)
    )
    stmt = (
        select(MonitoringAlert)
        .where(is_new | is_recovered)
        .order_by(MonitoringAlert.severity, MonitoringAlert.first_seen_at)  # critical 在前
        .limit(MAX_PER_RUN)
    )
    return session.scalars(stmt).all()


def _describe(alert: MonitoringAlert) -> str:
    label = "已恢復" if alert.resolved_at else SEVERITY_LABELS[alert.severity]
    return f"[{label}] {alert.message}"


def notify(
    session: Session,
    settings: Settings,
    *,
    client: httpx.Client | None = None,
    now: datetime | None = None,
) -> int:
    """送出還沒通知的警示，回傳送出幾則。"""
    if settings.alert_webhook_url is None:
        return 0
    sent = 0
    for alert in _pending(session):
        try:
            send_text(settings, _describe(alert), client=client)
        except NotificationError as exc:
            logger.warning("%s；下一輪再試", exc)
            break
        moment = now or datetime.now(UTC)
        if alert.resolved_at is None:
            alert.notified_at = moment
        else:
            alert.recovery_notified_at = moment
        session.commit()  # 每一則各自 commit：後面失敗時，已經送出的不會再送一次
        sent += 1
    return sent
