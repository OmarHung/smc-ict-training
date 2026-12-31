import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from redis import Redis
from redis.exceptions import RedisError

from app.adapters.llm.gpu_queue import GpuQueue
from app.core.config import Settings
from app.modules.llm.provider import LLMError

pytestmark = pytest.mark.integration


@pytest.fixture
def queues(settings: Settings):
    slot = "test-" + uuid4().hex
    with (
        Redis.from_url(settings.redis_dsn, decode_responses=True, socket_timeout=2) as primary,
        Redis.from_url(settings.redis_dsn, decode_responses=True, socket_timeout=2) as second,
    ):
        try:
            primary.ping()
            second.ping()
        except RedisError:
            pytest.skip("Redis unavailable")
        a = GpuQueue(primary, slot=slot, max_waiting=2)
        b = GpuQueue(second, slot=slot, max_waiting=2)
        try:
            yield a, b
        finally:
            primary.delete(*a.keys)


def _wait_for(queue: GpuQueue, size: int) -> None:
    stop = monotonic() + 3
    while queue.redis.zcard(queue.keys[0]) != size:
        assert monotonic() < stop
        sleep(0.02)


def test_fifo_limit_and_timeout(queues) -> None:
    a, b = queues
    order = []
    second_entered, release_second = Event(), Event()

    def waiting(which: int) -> None:
        with b.acquire(wait_deadline=monotonic() + 4, lease_deadline=monotonic() + 6):
            order.append(which)
            if which == 1:
                second_entered.set()
                assert release_second.wait(3)

    with ThreadPoolExecutor(2) as pool:
        with a.acquire(wait_deadline=monotonic() + 1, lease_deadline=monotonic() + 6):
            with (
                pytest.raises(LLMError) as timed_out,
                b.acquire(wait_deadline=monotonic() + 0.2, lease_deadline=monotonic() + 4),
            ):
                pytest.fail("timeout must not enter")
            assert timed_out.value.code == "gpu_queue_timeout"
            assert a.redis.zcard(a.keys[0]) == 0
            one = pool.submit(waiting, 1)
            _wait_for(a, 1)
            two = pool.submit(waiting, 2)
            _wait_for(a, 2)
            with (
                pytest.raises(LLMError) as full,
                b.acquire(wait_deadline=monotonic() + 1, lease_deadline=monotonic() + 4),
            ):
                pytest.fail("a full queue must not enter")
            assert full.value.code == "gpu_queue_full"
            assert not order
        assert second_entered.wait(3)
        assert order == [1]
        release_second.set()
        one.result(timeout=3)
        two.result(timeout=3)
    assert order == [1, 2]


def test_cancelled_lease_does_not_clear_uncertain_operation(queues) -> None:
    a, b = queues
    with (
        pytest.raises(KeyboardInterrupt),
        a.acquire(wait_deadline=monotonic() + 1, lease_deadline=monotonic() + 3) as lease,
    ):
        lease.mark("ollama:model:4b")
        raise KeyboardInterrupt
    with b.acquire(wait_deadline=monotonic() + 1, lease_deadline=monotonic() + 3) as lease:
        assert lease.interrupted_operation == "ollama:model:4b"
        lease.mark()


def test_worker_process_death_leaves_marker_and_releases_expired_token(queues) -> None:
    a, b = queues
    address = a.redis.connection_pool.connection_kwargs
    program = """
import json, os, sys
from time import monotonic
from redis import Redis
from app.adapters.llm.gpu_queue import GpuQueue

client = Redis(**json.load(sys.stdin))
client.ping()
q = GpuQueue(client, slot=sys.argv[1], max_waiting=2)
with q.acquire(wait_deadline=monotonic() + 1, lease_deadline=monotonic() + 0.5) as lease:
    lease.mark("ollama:model:4b")
    os._exit(7)
"""
    # The fixture may point at a password-protected Redis. Pass credentials in stdin.
    connection = {
        key: address[key]
        for key in ("host", "port", "db", "username", "password", "decode_responses")
        if key in address
    }
    slot = a.keys[0].split("{")[1].split("}")[0]
    child = subprocess.run(
        [sys.executable, "-c", program, slot],
        input=json.dumps(connection),
        text=True,
        capture_output=True,
        timeout=8,
        check=False,
    )
    assert child.returncode == 7, child.stderr
    with b.acquire(wait_deadline=monotonic() + 2, lease_deadline=monotonic() + 3) as lease:
        assert lease.interrupted_operation == "ollama:model:4b"
        assert b.redis.get(b.keys[3]) == lease.token
