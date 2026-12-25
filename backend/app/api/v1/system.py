"""系統層級 endpoint：readiness health check 與系統資訊。"""

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import APP_VERSION, Settings, get_settings
from app.core.modules import PLATFORM_MODULES
from app.database.session import get_db
from app.schemas.common import ApiResponse, ok
from app.schemas.system import HealthReport, ModuleInfo, SystemInfo
from app.services.health import build_health_report

router = APIRouter(tags=["system"])


@router.get(
    "/health",
    response_model=ApiResponse[HealthReport],
    summary="Readiness：實際檢查資料庫、migration、Redis 與 worker",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiResponse[HealthReport]}},
)
async def health(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    report = await build_health_report(db, settings)
    http_status = (
        status.HTTP_503_SERVICE_UNAVAILABLE if report.status == "down" else status.HTTP_200_OK
    )
    return JSONResponse(status_code=http_status, content=ok(report).model_dump(mode="json"))


@router.get(
    "/system/info",
    response_model=ApiResponse[SystemInfo],
    summary="系統設定摘要與各模組的實作狀態",
)
async def system_info(settings: Settings = Depends(get_settings)) -> ApiResponse[SystemInfo]:
    modules = [
        ModuleInfo(key=m.key, name=m.name, phase=m.phase, status=m.status) for m in PLATFORM_MODULES
    ]
    return ok(
        SystemInfo(
            app_name=settings.app_name,
            version=APP_VERSION,
            environment=settings.environment,
            live_trading_enabled=settings.live_trading_enabled,
            default_exchange=settings.default_exchange,
            default_symbols=settings.default_symbols,
            default_timeframes=settings.default_timeframes,
            modules=modules,
        )
    )
