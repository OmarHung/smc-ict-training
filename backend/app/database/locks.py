"""PostgreSQL advisory lock：確保同一個背景工作同時只有一個執行者。

長時間的工作可能被訊息佇列重新投遞（原本的 worker 還在執行，佇列卻以為它不見了）。
鎖放在獨立的連線上：worker 異常終止時連線中斷，鎖自動釋放，工作仍可被重新執行。
"""

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class LockNotAcquiredError(RuntimeError):
    """鎖正由另一個執行者持有。"""


def uuid_lock_key(value: uuid.UUID) -> int:
    """把 UUID 對應成 advisory lock 使用的 64 位元整數。"""
    return int.from_bytes(value.bytes[:8], "big", signed=True)


@contextmanager
def advisory_lock(session: Session, key: int) -> Iterator[None]:
    """取得鎖才進入區塊；拿不到時立刻拋出 `LockNotAcquiredError`，不等待。"""
    params = {"key": key}
    connection = session.get_bind().engine.connect()
    try:
        connection.execution_options(isolation_level="AUTOCOMMIT")
        if not connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), params):
            raise LockNotAcquiredError(f"advisory lock {key} 已被持有")
        try:
            yield
        finally:
            try:
                connection.execute(text("SELECT pg_advisory_unlock(:key)"), params)
            except SQLAlchemyError:
                logger.warning("無法釋放 advisory lock %s，改為關閉連線", key)
                connection.invalidate()  # 連線關閉後，資料庫會自動釋放鎖
    finally:
        connection.close()
