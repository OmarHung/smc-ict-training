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

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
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
async def api_client(migrated_database: str) -> AsyncIterator[AsyncClient]:
    """連到真實測試資料庫的 API client（整合測試用）。"""
    from app.database.session import get_db
    from app.main import create_app

    engine = create_async_engine(migrated_database, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[object]:
        async with session_factory() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
