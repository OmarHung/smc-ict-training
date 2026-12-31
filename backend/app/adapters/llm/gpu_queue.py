"""A single GPU lease shared by callers using the same Redis database and slot."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from math import ceil
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from app.core.config import Settings
from app.modules.llm.provider import LLMError

logger = logging.getLogger(__name__)
POLL_SECONDS = 0.10

# KEYS: FIFO, ticket expiry, sequence, active lease, persistent recovery marker.
# ARGV: ticket, max waiting, remaining wait ms, lease ms.
_ENTER = """
local clock = redis.call('TIME')
local now = clock[1] * 1000 + math.floor(clock[2] / 1000)
local ticket = ARGV[1]
for _, expired in ipairs(redis.call('ZRANGEBYSCORE', KEYS[2], '-inf', now)) do
    redis.call('ZREM', KEYS[1], expired)
    redis.call('ZREM', KEYS[2], expired)
end
if not redis.call('ZSCORE', KEYS[1], ticket) then
    if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then
        return {'full'}
    end
    local order = redis.call('INCR', KEYS[3])
    redis.call('ZADD', KEYS[1], order, ticket)
    redis.call('ZADD', KEYS[2], now + tonumber(ARGV[3]), ticket)
end
local first = redis.call('ZRANGE', KEYS[1], 0, 0)
if first[1] == ticket and redis.call('SET', KEYS[4], ticket, 'NX', 'PX', ARGV[4]) then
    redis.call('ZREM', KEYS[1], ticket)
    redis.call('ZREM', KEYS[2], ticket)
    return {'granted', redis.call('GET', KEYS[5]) or ''}
end
return {'waiting'}
"""

_CANCEL = """
redis.call('ZREM', KEYS[1], ARGV[1])
redis.call('ZREM', KEYS[2], ARGV[1])
-- Also handles interruption after Redis granted the ticket but before the caller received it.
if redis.call('GET', KEYS[3]) == ARGV[1] then
    redis.call('DEL', KEYS[3])
end
return 1
"""

_MARK = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then
    return 0
end
if ARGV[2] == '' then
    redis.call('DEL', KEYS[2])
else
    redis.call('SET', KEYS[2], ARGV[2])
end
return 1
"""


def _redis_error() -> LLMError:
    return LLMError("單 GPU 佇列的 Redis 無法使用", code="gpu_queue_unavailable")


@dataclass(frozen=True, slots=True)
class GpuLease:
    queue: "GpuQueue"
    token: str
    interrupted_operation: str

    def check(self) -> None:
        try:
            owner = self.queue.redis.get(self.queue.keys[3])
        except RedisError as exc:
            raise _redis_error() from exc
        if owner != self.token:
            raise LLMError("單 GPU 租約已失效", code="gpu_lease_lost")

    def mark(self, operation: str = "") -> None:
        if self.queue.eval(_MARK, self.queue.keys[3:], self.token, operation) != 1:
            raise LLMError("單 GPU 租約已失效", code="gpu_lease_lost")


class GpuQueue:
    def __init__(self, redis: Redis, *, slot: str, max_waiting: int) -> None:
        self.redis = redis
        self.max_waiting = max_waiting
        prefix = f"smc:gpu:{{{slot}}}"
        self.keys = tuple(
            f"{prefix}:{key}" for key in ("fifo", "expiry", "sequence", "owner", "recovery")
        )

    def eval(self, script: str, keys: tuple[str, ...], *args: str | int) -> Any:
        try:
            return self.redis.eval(script, len(keys), *keys, *args)
        except RedisError as exc:
            raise _redis_error() from exc

    @contextmanager
    def acquire(self, *, wait_deadline: float, lease_deadline: float) -> Iterator[GpuLease]:
        token = uuid4().hex
        started = monotonic()
        try:
            while True:
                now = monotonic()
                if now >= wait_deadline:
                    raise LLMError("等待單 GPU 佇列逾時", code="gpu_queue_timeout")
                result = self.eval(
                    _ENTER,
                    self.keys,
                    token,
                    self.max_waiting,
                    ceil((wait_deadline - now) * 1_000),
                    max(1, ceil((lease_deadline - now) * 1_000)),
                )
                if result[0] == "granted":
                    if monotonic() >= wait_deadline:
                        raise LLMError("等待單 GPU 佇列逾時", code="gpu_queue_timeout")
                    logger.info("單 GPU 租約取得 queue_ms=%.1f", (monotonic() - started) * 1_000)
                    yield GpuLease(self, token, result[1])
                    return
                if result[0] == "full":
                    raise LLMError("單 GPU 佇列已滿", code="gpu_queue_full")
                sleep(min(POLL_SECONDS, max(0, wait_deadline - monotonic())))
        finally:
            try:
                self.eval(_CANCEL, (*self.keys[:2], self.keys[3]), token)
            except LLMError:
                # A lost Redis connection leaves the ticket/lease to expire. The recovery
                # marker has deliberately no TTL and is never cleared by releasing a lease.
                logger.warning("無法釋放單 GPU 佇列票券，等待租約到期")


@contextmanager
def gpu_queue(settings: Settings) -> Iterator[GpuQueue]:
    with Redis.from_url(
        settings.redis_dsn,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
        retry=Retry(NoBackoff(), 0),
    ) as redis:
        yield GpuQueue(redis, slot=settings.ollama_gpu_slot, max_waiting=settings.ollama_queue_size)
