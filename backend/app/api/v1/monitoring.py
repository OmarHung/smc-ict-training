"""監控 API：模擬交易、行情與策略表現有沒有問題。

檢查由排程觸發的 worker 進行，這裡只讀取結果。監控只提醒，不會停止帳戶或改變策略。
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.v1.params import AppSettings, Db
from app.core.security import require_admin
from app.schemas.common import ApiResponse, ok
from app.schemas.model_drift import ModelDriftReport
from app.schemas.monitoring import (
    MonitoringAlertOut,
    MonitoringOverviewOut,
    NotificationTestOut,
    PatternHealthOut,
)
from app.services import monitoring_api

router = APIRouter(prefix="/monitoring", tags=["monitoring"])

DEFAULT_LIMIT = 20
MAX_LIMIT = 100
MAX_OFFSET = 100_000
Admin = Annotated[str, Depends(require_admin)]


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("", response_model=ApiResponse[MonitoringOverviewOut], summary="監控總覽")
async def get_monitoring(db: Db, settings: AppSettings) -> ApiResponse[MonitoringOverviewOut]:
    """每一項檢查的結果與進行中的警示。`is_stale` 是 true 時監控本身停了。"""
    return ok(await monitoring_api.get_overview(db, settings))


@router.get(
    "/patterns",
    response_model=ApiResponse[list[PatternHealthOut]],
    summary="型態現在還準不準",
)
async def get_pattern_health(db: Db) -> ApiResponse[list[PatternHealthOut]]:
    """最近兩年比隨機好多少，以及和當初相比有沒有明顯變差。每週更新。"""
    return ok(await monitoring_api.list_pattern_health(db))


@router.get(
    "/models",
    response_model=ApiResponse[ModelDriftReport | None],
    summary="模型的輸入與輸出有沒有漂移",
)
async def get_model_drift(settings: AppSettings) -> ApiResponse[ModelDriftReport | None]:
    """固定的模型最近的輸入、分數和訓練期相比。每週更新；還沒有算過時 `data` 是空值。"""
    return ok(await monitoring_api.get_model_drift(settings))


@router.get(
    "/alerts/resolved",
    response_model=ApiResponse[list[MonitoringAlertOut]],
    summary="已經恢復的警示",
)
async def get_resolved_alerts(
    db: Db,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> ApiResponse[list[MonitoringAlertOut]]:
    alerts, total = await monitoring_api.list_resolved(db, limit=limit, offset=offset)
    return ok(alerts, meta={"total": total, "limit": limit, "offset": offset})


@router.post(
    "/alerts/{alert_id}/acknowledge",
    response_model=ApiResponse[MonitoringAlertOut],
    summary="把警示標示為看過了",
)
async def acknowledge_alert(
    alert_id: uuid.UUID, request: Request, db: Db, actor: Admin
) -> ApiResponse[MonitoringAlertOut]:
    """問題還在時警示會留著，只是不再算進還沒處理的數量。"""
    alert = await monitoring_api.acknowledge(db, alert_id, actor=actor, request_ip=_ip(request))
    return ok(alert)


@router.post(
    "/test-notification",
    response_model=ApiResponse[NotificationTestOut],
    summary="送出一則測試通知",
)
async def send_test_notification(
    request: Request, db: Db, settings: AppSettings, actor: Admin
) -> ApiResponse[NotificationTestOut]:
    """沒有設定 `ALERT_WEBHOOK_URL` 時回 409；對方沒有收下時回 502。"""
    await monitoring_api.send_test_notification(db, settings, actor=actor, request_ip=_ip(request))
    return ok(NotificationTestOut(sent=True))
