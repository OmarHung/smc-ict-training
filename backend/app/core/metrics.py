"""Prometheus 指標：HTTP 請求數量與延遲。"""

import time

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

HTTP_REQUESTS = Counter("smc_http_requests_total", "HTTP 請求總數", ["method", "route", "status"])
HTTP_LATENCY = Histogram(
    "smc_http_request_duration_seconds", "HTTP 請求處理時間（秒）", ["method", "route"]
)
UNMATCHED_ROUTE = "unmatched"


def _route_template(request: Request) -> str:
    """使用路由樣板（而非實際路徑）當 label，避免 label 數量無限成長。"""
    route = request.scope.get("route")
    return getattr(route, "path", UNMATCHED_ROUTE)


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            route = _route_template(request)
            HTTP_REQUESTS.labels(request.method, route, str(status_code)).inc()
            HTTP_LATENCY.labels(request.method, route).observe(time.perf_counter() - started)


def metrics_response() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
