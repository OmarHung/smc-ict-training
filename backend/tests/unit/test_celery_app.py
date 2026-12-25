"""Celery worker 的行程設定（不需要 broker 或資料庫）。"""

import pytest
from celery.signals import worker_process_init

from app.workers import celery_app as celery_app_module

pytestmark = pytest.mark.unit


class FakeEngine:
    def __init__(self) -> None:
        self.disposed: list[bool] = []

    def dispose(self, close: bool = True) -> None:
        self.disposed.append(close)


def test_forked_worker_process_drops_the_connections_inherited_from_its_parent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """子行程是 fork 出來的：連線池裡的連線與父行程共用同一個 socket，不可以拿來用。

    `close=False`：只丟掉子行程這一份連線池，不關閉 socket——那條連線還是父行程的。
    """
    engine = FakeEngine()
    monkeypatch.setattr(celery_app_module, "get_engine", lambda: engine)

    worker_process_init.send(sender="test-worker-process")

    assert engine.disposed == [False]
