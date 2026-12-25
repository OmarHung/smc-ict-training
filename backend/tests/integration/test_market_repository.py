"""K 線儲存的整合測試：唯一性、已收盤資料不可覆寫、未收盤資料可更新。"""

from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.timeframes import Timeframe
from app.models import MarketCandle, TradingSymbol
from app.repositories.market_data import (
    find_symbol,
    latest_candle_open_time,
    load_candles,
    upsert_candles,
)
from app.services.bootstrap import ensure_reference_data
from tests.fixtures.market import T0, make_candle

pytestmark = pytest.mark.integration

H1 = Timeframe.H1
RANGE_END = T0 + timedelta(days=30)


@pytest.fixture
def symbol(db_session: Session, settings: Settings) -> TradingSymbol:
    ensure_reference_data(db_session, settings)
    found = find_symbol(db_session, settings.default_exchange, settings.default_symbols[0])
    assert found is not None
    return found


def count_candles(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(MarketCandle)) or 0


def test_upserted_candles_can_be_loaded_back_in_time_order(
    db_session: Session, symbol: TradingSymbol
) -> None:
    candles = [make_candle(2), make_candle(0), make_candle(1)]

    counts = upsert_candles(db_session, symbol.id, H1, candles, source="test")

    loaded = load_candles(db_session, symbol.id, H1, T0, RANGE_END)
    assert (counts.inserted, counts.updated, counts.unchanged) == (3, 0, 0)
    assert loaded == [make_candle(0), make_candle(1), make_candle(2)]


def test_collecting_the_same_candles_twice_does_not_create_duplicates(
    db_session: Session, symbol: TradingSymbol
) -> None:
    candles = [make_candle(i) for i in range(5)]
    upsert_candles(db_session, symbol.id, H1, candles, source="test")

    counts = upsert_candles(db_session, symbol.id, H1, candles, source="test")

    assert count_candles(db_session) == 5
    assert (counts.inserted, counts.updated, counts.unchanged) == (0, 0, 5)


def test_unclosed_candle_is_updated_when_its_closed_version_arrives(
    db_session: Session, symbol: TradingSymbol
) -> None:
    forming = make_candle(0, close=101.0, high=103.0, is_closed=False)
    final = make_candle(0, close=104.0, high=108.0, is_closed=True)
    upsert_candles(db_session, symbol.id, H1, [forming], source="test")

    counts = upsert_candles(db_session, symbol.id, H1, [final], source="test")

    assert counts.updated == 1
    assert load_candles(db_session, symbol.id, H1, T0, RANGE_END) == [final]


def test_closed_candle_is_never_overwritten(db_session: Session, symbol: TradingSymbol) -> None:
    original = make_candle(0)
    conflicting = make_candle(0, close=999.0, high=1000.0)
    upsert_candles(db_session, symbol.id, H1, [original], source="test")

    counts = upsert_candles(db_session, symbol.id, H1, [conflicting], source="test")

    assert counts.unchanged == 1
    assert load_candles(db_session, symbol.id, H1, T0, RANGE_END) == [original]


def test_unclosed_candles_are_excluded_unless_explicitly_requested(
    db_session: Session, symbol: TradingSymbol
) -> None:
    forming = make_candle(1, is_closed=False)
    upsert_candles(db_session, symbol.id, H1, [make_candle(0), forming], source="test")

    closed_only = load_candles(db_session, symbol.id, H1, T0, RANGE_END)
    everything = load_candles(db_session, symbol.id, H1, T0, RANGE_END, closed_only=False)

    assert closed_only == [make_candle(0)]
    assert everything == [make_candle(0), forming]


def test_load_uses_a_half_open_time_range(db_session: Session, symbol: TradingSymbol) -> None:
    upsert_candles(db_session, symbol.id, H1, [make_candle(i) for i in range(5)], source="test")

    loaded = load_candles(
        db_session, symbol.id, H1, T0 + timedelta(hours=1), T0 + timedelta(hours=3)
    )

    assert loaded == [make_candle(1), make_candle(2)]


def test_same_open_time_on_different_timeframes_are_separate_rows(
    db_session: Session, symbol: TradingSymbol
) -> None:
    upsert_candles(db_session, symbol.id, H1, [make_candle(0)], source="test")
    upsert_candles(
        db_session, symbol.id, Timeframe.H4, [make_candle(0, Timeframe.H4)], source="test"
    )

    assert count_candles(db_session) == 2


def test_latest_candle_time_ignores_unclosed_candles_by_default(
    db_session: Session, symbol: TradingSymbol
) -> None:
    candles = [make_candle(0), make_candle(1), make_candle(2, is_closed=False)]
    upsert_candles(db_session, symbol.id, H1, candles, source="test")

    assert latest_candle_open_time(db_session, symbol.id, H1) == T0 + timedelta(hours=1)
    assert latest_candle_open_time(db_session, symbol.id, H1, closed_only=False) == (
        T0 + timedelta(hours=2)
    )


def test_latest_candle_time_is_none_when_there_is_no_data(
    db_session: Session, symbol: TradingSymbol
) -> None:
    assert latest_candle_open_time(db_session, symbol.id, H1) is None


def test_database_rejects_inconsistent_ohlc_as_a_last_line_of_defence(
    db_session: Session, symbol: TradingSymbol
) -> None:
    db_session.add(
        MarketCandle(
            symbol_id=symbol.id,
            timeframe="1H",
            open_time=T0,
            close_time=T0 + timedelta(hours=1),
            open=100,
            high=90,  # high 低於 open：不合理
            low=80,
            close=95,
            volume=1,
            is_closed=True,
            source="test",
        )
    )

    with pytest.raises(IntegrityError):
        db_session.flush()
