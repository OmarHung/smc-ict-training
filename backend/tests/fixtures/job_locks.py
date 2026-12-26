"""測試用：假裝有一個 worker 正在執行某個背景工作（持有它的 advisory lock）。"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.database.locks import uuid_lock_key


@contextmanager
def held_lock(key: int) -> Iterator[None]:
    """區塊執行期間，另一條連線持有這把 advisory lock；離開時連線關閉、鎖釋放。"""
    engine = create_engine(get_settings().database_url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
            yield
    finally:
        engine.dispose()


@contextmanager
def held_by_a_worker(job_id: uuid.UUID | str) -> Iterator[None]:
    """區塊執行期間，另一條連線持有這個工作的鎖；離開時連線關閉、鎖釋放。"""
    with held_lock(uuid_lock_key(uuid.UUID(str(job_id)))):
        yield
