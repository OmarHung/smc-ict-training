"""測試共用設定與 fixture。

環境變數必須在匯入 `app` 之前設定好，所以放在檔案最上方。
整合測試使用獨立的 `<POSTGRES_DB>_test` 資料庫，不會動到開發資料。
"""

import os
from collections.abc import AsyncIterator, Iterator

TEST_ADMIN_KEY = "test-admin-key"

os.environ["ENVIRONMENT"] = "test"
os.environ["ADMIN_API_KEY"] = TEST_ADMIN_KEY
os.environ["RATE_LIMIT_PER_MINUTE"] = "0"
os.environ["LIVE_TRADING_ENABLED"] = "false"
# 測試的 client 用 http://test 連線
os.environ["ALLOWED_HOSTS"] = "test"
# 測試不可以寫到真的追蹤伺服器，即使 .env 裡設定了網址
os.environ["MLFLOW_TRACKING_URI"] = ""
# 測試不可以呼叫真的 LLM，即使 .env 裡設定了供應商與金鑰
os.environ["LLM_PROVIDER"] = "disabled"
os.environ["ANTHROPIC_API_KEY"] = ""
# 價格與截止日同理：.env 的設定不可以影響測試的結果
for _name in ("INPUT", "OUTPUT", "CACHE_READ", "CACHE_WRITE"):
    os.environ[f"LLM_PRICE_{_name}"] = ""
os.environ["LLM_KNOWLEDGE_CUTOFF"] = ""
# 測試不可以送出真的通知
os.environ["ALERT_WEBHOOK_URL"] = ""

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.core.config import BACKEND_DIR, Settings, get_settings  # noqa: E402

TEST_DB_SUFFIX = "_test"

_base_db_name = Settings().postgres_db
if not _base_db_name.endswith(TEST_DB_SUFFIX):
    os.environ["POSTGRES_DB"] = f"{_base_db_name}{TEST_DB_SUFFIX}"
get_settings.cache_clear()


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    # configparser 會把 % 當成插值符號，需要跳脫
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def ensure_database(database_url: str) -> None:
    """若測試資料庫不存在就建立它。"""
    url = make_url(database_url)
    admin_engine = create_engine(
        url.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    try:
        with admin_engine.connect() as conn:
            exists = conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
            )
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        admin_engine.dispose()


@pytest.fixture(scope="session")
def settings() -> Settings:
    return get_settings()


@pytest.fixture(scope="session")
def migrated_database(settings: Settings) -> str:
    """建立測試資料庫並以 Alembic 升級到 head（同時驗證 migration 可執行）。"""
    database_url = settings.database_url
    try:
        ensure_database(database_url)
    except OperationalError as exc:
        pytest.skip(f"PostgreSQL 無法連線，略過整合測試：{exc.orig}")
    command.upgrade(alembic_config(database_url), "head")
    return database_url


@pytest.fixture
def db_session(migrated_database: str) -> Iterator[Session]:
    """同步 Session：整個測試包在一個交易中，結束時 rollback，測試之間互不影響。"""
    engine = create_engine(migrated_database, poolclass=NullPool)
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
        engine.dispose()


@pytest_asyncio.fixture
async def async_connection(migrated_database: str) -> AsyncIterator[AsyncConnection]:
    """整個測試共用一條 async 連線並包在交易中，結束時 rollback。"""
    engine = create_async_engine(migrated_database, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                yield connection
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def async_session_factory(
    async_connection: AsyncConnection,
) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=async_connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )


@pytest_asyncio.fixture
async def async_db(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """測試的 arrange 階段使用：與 API 共用同一個交易，寫入的資料 API 看得到。"""
    async with async_session_factory() as session:
        yield session


@pytest.fixture(autouse=True)
def fresh_coverage_cache() -> None:
    """資料涵蓋範圍有短暫的快取；每個測試都從空的快取開始，互不影響。"""
    from app.services import market_api

    market_api.clear_coverage_cache()


@pytest.fixture
def dispatched_jobs() -> list[tuple[str, str]]:
    """假的工作派送器記錄到的 (task 名稱, job id)。"""
    return []


@pytest_asyncio.fixture
async def api_client(
    async_session_factory: async_sessionmaker[AsyncSession],
    dispatched_jobs: list[tuple[str, str]],
) -> AsyncIterator[AsyncClient]:
    """連到真實測試資料庫的 API client；背景工作派送改為記錄，不需要 Redis。"""
    from app.database.session import get_db
    from app.main import create_app
    from app.services.job_dispatch import get_job_dispatcher

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with async_session_factory() as session:
            yield session

    def fake_dispatch(task_name: str, job_id: str) -> str:
        dispatched_jobs.append((task_name, job_id))
        return f"task-{len(dispatched_jobs)}"

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_job_dispatcher] = lambda: fake_dispatch
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()
