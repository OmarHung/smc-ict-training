"""資料庫整合測試：migration、constraint 與初始參考資料。"""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.database.session import get_async_engine, get_engine
from app.models import Base, Exchange, TradingSymbol
from app.services.bootstrap import ensure_reference_data
from tests.conftest import alembic_config, ensure_database

pytestmark = pytest.mark.integration

FOUNDATION_TABLES = {"exchanges", "trading_symbols", "system_events", "audit_logs"}


def test_migrations_create_the_foundation_tables(migrated_database: str) -> None:
    engine = create_engine(migrated_database, poolclass=NullPool)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    assert tables >= FOUNDATION_TABLES


def test_models_and_migrations_are_in_sync(migrated_database: str) -> None:
    """ORM model 與 migration 不一致時，autogenerate 會偵測到差異。"""
    engine = create_engine(migrated_database, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(connection, opts={"compare_type": True})
            differences = compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()

    assert differences == []


def test_migrations_can_be_downgraded_and_reapplied(settings: Settings) -> None:
    """在獨立的拋棄式資料庫上驗證 upgrade → downgrade → upgrade。"""
    url = make_url(settings.database_url)
    roundtrip_url = url.set(database=f"{url.database}_roundtrip").render_as_string(
        hide_password=False
    )
    ensure_database(roundtrip_url)
    config = alembic_config(roundtrip_url)

    command.upgrade(config, "head")
    command.downgrade(config, "base")
    engine = create_engine(roundtrip_url, poolclass=NullPool)
    try:
        tables_after_downgrade = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    command.upgrade(config, "head")

    assert tables_after_downgrade == {"alembic_version"}


def test_bootstrap_creates_default_exchange_and_symbols(
    db_session: Session, settings: Settings
) -> None:
    result = ensure_reference_data(db_session, settings)

    exchange = db_session.scalar(select(Exchange).where(Exchange.code == settings.default_exchange))
    symbols = set(db_session.scalars(select(TradingSymbol.symbol)))
    assert exchange is not None
    assert symbols == set(settings.default_symbols)
    assert set(result.symbols_created) == set(settings.default_symbols)


def test_bootstrap_does_not_invent_contract_specifications(
    db_session: Session, settings: Settings
) -> None:
    ensure_reference_data(db_session, settings)

    symbol = db_session.scalars(select(TradingSymbol)).first()
    assert symbol is not None
    assert symbol.contract_value is None
    assert symbol.tick_size is None
    assert symbol.spec_synced_at is None


def test_bootstrap_is_idempotent(db_session: Session, settings: Settings) -> None:
    ensure_reference_data(db_session, settings)

    second = ensure_reference_data(db_session, settings)

    count = db_session.scalar(text("SELECT count(*) FROM trading_symbols"))
    assert second.exchange_created is False
    assert second.symbols_created == ()
    assert count == len(settings.default_symbols)


def test_duplicate_symbol_on_the_same_exchange_is_rejected(db_session: Session) -> None:
    exchange = Exchange(code="dup-test", name="Dup Test")
    db_session.add(exchange)
    db_session.flush()
    db_session.add(TradingSymbol(exchange_id=exchange.id, symbol="BTC-USDT-SWAP"))
    db_session.flush()

    db_session.add(TradingSymbol(exchange_id=exchange.id, symbol="BTC-USDT-SWAP"))

    with pytest.raises(IntegrityError):
        db_session.flush()


@pytest.fixture
def database_defaulting_to_taipei_time(migrated_database: str) -> Iterator[None]:
    """暫時把測試資料庫的預設時區改成非 UTC，模擬設定不同的資料庫伺服器。"""
    name = make_url(migrated_database).database
    admin = create_engine(migrated_database, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as connection:
            connection.execute(text(f"ALTER DATABASE \"{name}\" SET timezone = 'Asia/Taipei'"))
        yield
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'ALTER DATABASE "{name}" RESET timezone'))
        admin.dispose()


def test_worker_connections_always_use_utc(database_defaulting_to_taipei_time: None) -> None:
    get_engine.cache_clear()
    engine = get_engine()
    try:
        with engine.connect() as connection:
            moment = connection.scalar(text("SELECT now()"))
    finally:
        engine.dispose()
        get_engine.cache_clear()

    assert moment.utcoffset() == timedelta(0)


async def test_api_connections_always_use_utc(database_defaulting_to_taipei_time: None) -> None:
    get_async_engine.cache_clear()
    engine = get_async_engine()
    try:
        async with engine.connect() as connection:
            moment = await connection.scalar(text("SELECT now()"))
    finally:
        await engine.dispose()
        get_async_engine.cache_clear()

    assert moment.utcoffset() == timedelta(0)


FAILING_STATEMENT = text("SELECT 1 / :divisor, :note")
PRIVATE_VALUE = "private-value-123"


def test_worker_database_errors_do_not_show_the_values_that_were_sent(
    migrated_database: str,
) -> None:
    """失敗的 SQL 會被記進日誌；語句可以出現，隨語句送出的資料不行。"""
    get_engine.cache_clear()
    engine = get_engine()
    try:
        with engine.connect() as connection, pytest.raises(DBAPIError) as caught:
            connection.execute(FAILING_STATEMENT, {"divisor": 0, "note": PRIVATE_VALUE})
    finally:
        engine.dispose()
        get_engine.cache_clear()

    assert "SELECT 1 /" in str(caught.value)
    assert PRIVATE_VALUE not in str(caught.value)


async def test_api_database_errors_do_not_show_the_values_that_were_sent(
    migrated_database: str,
) -> None:
    get_async_engine.cache_clear()
    engine = get_async_engine()
    try:
        async with engine.connect() as connection:
            with pytest.raises(DBAPIError) as caught:
                await connection.execute(FAILING_STATEMENT, {"divisor": 0, "note": PRIVATE_VALUE})
    finally:
        await engine.dispose()
        get_async_engine.cache_clear()

    assert PRIVATE_VALUE not in str(caught.value)
