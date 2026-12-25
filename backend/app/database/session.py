"""資料庫 Engine 與 Session 管理。

- API 層（FastAPI）使用 async engine / `AsyncSession`，不阻塞 event loop。
- 背景工作（Celery）、腳本與 Alembic 使用同步 engine / `Session`。

兩者使用同一個連線字串：psycopg 3 的 `postgresql+psycopg://` 同時支援 sync 與 async。
"""

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

# 每條連線都固定使用 UTC，不受資料庫伺服器或資料庫本身的預設時區影響：
# 讀出來的時間一律是 UTC 表示，API 與報告的輸出才會一致。
CONNECT_ARGS = {"options": "-c timezone=utc"}
# 資料庫錯誤的訊息與日誌不附上 SQL 的參數值：參數是實際的資料（設定內容、價格、使用者輸入），
# 不應該因為一次寫入失敗就整批出現在日誌裡。SQL 語句本身仍然會記錄，足以判斷是哪一步出錯。
HIDE_PARAMETERS = True


@lru_cache
def get_engine() -> Engine:
    """同步 engine：Celery worker、腳本使用。"""
    settings = get_settings()
    return create_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        connect_args=CONNECT_ARGS,
        hide_parameters=HIDE_PARAMETERS,
    )


@lru_cache
def get_async_engine() -> AsyncEngine:
    """非同步 engine：FastAPI endpoint 使用。"""
    settings = get_settings()
    return create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        connect_args=CONNECT_ARGS,
        hide_parameters=HIDE_PARAMETERS,
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


@lru_cache
def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(bind=get_async_engine(), autoflush=False, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency：每個 request 一個 AsyncSession，結束時自動關閉。"""
    async with get_async_session_factory()() as session:
        yield session


@contextmanager
def session_scope() -> Iterator[Session]:
    """背景工作 / 腳本使用：成功則 commit，例外則 rollback。"""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
