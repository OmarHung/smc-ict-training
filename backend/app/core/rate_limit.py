"""簡易的行程內 Rate Limiter（滑動視窗）。

單機研究平台使用即可；若未來以多個 API 行程部署，應改成 Redis 為後端的實作。
"""

import time
from collections import deque
from collections.abc import Callable

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from app.schemas.common import fail

WINDOW_SECONDS = 60.0
EXEMPT_PATHS = frozenset({"/health", "/metrics"})
# 追蹤的來源數量上限，避免記憶體被大量不同來源撐爆。
MAX_TRACKED_CLIENTS = 10_000


class SlidingWindowRateLimiter:
    """每個 key 在 `window_seconds` 內最多允許 `limit` 次。"""

    def __init__(
        self,
        limit: int,
        window_seconds: float = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        if self._limit <= 0:
            return True
        now = self._clock()
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= MAX_TRACKED_CLIENTS:
                self._evict_idle(now)
            hits = self._hits.setdefault(key, deque())
        cutoff = now - self._window
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= self._limit:
            return False
        hits.append(now)
        return True

    def _evict_idle(self, now: float) -> None:
        cutoff = now - self._window
        idle = [key for key, hits in self._hits.items() if not hits or hits[-1] <= cutoff]
        for key in idle:
            del self._hits[key]


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, limiter: SlidingWindowRateLimiter) -> None:
        super().__init__(app)
        self._limiter = limiter

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path in EXEMPT_PATHS:
            return await call_next(request)
        client_key = request.client.host if request.client else "unknown"
        if not self._limiter.allow(client_key):
            body = fail("RATE_LIMITED", "請求過於頻繁，請稍後再試").model_dump(mode="json")
            return JSONResponse(
                status_code=429, content=body, headers={"Retry-After": str(int(WINDOW_SECONDS))}
            )
        return await call_next(request)
