"""FastAPI 應用程式進入點。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import Response

from app.api.v1.router import api_router
from app.core.body_limit import MAX_REQUEST_BODY_BYTES, BodySizeLimitMiddleware
from app.core.config import APP_VERSION, Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.host_guard import HostAllowListMiddleware
from app.core.logging import configure_logging
from app.core.metrics import MetricsMiddleware, metrics_response
from app.core.rate_limit import RateLimitMiddleware, SlidingWindowRateLimiter
from app.core.startup import validate_settings
from app.database.session import get_async_engine
from app.schemas.system import LivenessReport

API_DESCRIPTION = (
    "SMC / ICT AI Trading Research & Training Platform。"
    "僅支援研究、回測與 Paper Trading；本系統不包含實盤下單功能。"
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await get_async_engine().dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    validate_settings(settings)
    configure_logging(settings.log_level, json_output=settings.environment == "production")

    app = FastAPI(
        title=settings.app_name,
        version=APP_VERSION,
        description=API_DESCRIPTION,
        lifespan=lifespan,
    )

    # 最先加入 = 最內層（緊貼路由）：超過上限時是在路由讀取內容的當下丟出例外，
    # 中間不能隔著 BaseHTTPMiddleware（它會把例外包成 ExceptionGroup，變成 400）
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=MAX_REQUEST_BODY_BYTES)
    app.add_middleware(
        RateLimitMiddleware, limiter=SlidingWindowRateLimiter(settings.rate_limit_per_minute)
    )
    app.add_middleware(MetricsMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-API-Key"],
    )
    # 最後加入 = 最外層：Host 不在清單裡的請求在這裡就被拒絕，不會進到任何其他處理
    app.add_middleware(HostAllowListMiddleware, allowed_hosts=settings.allowed_hosts)
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/health", response_model=LivenessReport, tags=["system"], summary="Liveness")
    async def liveness() -> LivenessReport:
        """只確認行程存活，不檢查外部依賴（readiness 請用 `/api/v1/health`）。"""
        return LivenessReport(status="ok", version=APP_VERSION)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return metrics_response()

    return app


app = create_app()
