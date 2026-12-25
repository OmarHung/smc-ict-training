"""資料庫整合測試：migration、constraint 與初始參考資料。"""

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import Settings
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
