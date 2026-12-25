"""市場資料的資料存取。

查詢語句由 `*_stmt` 函式建構，API（async）與 worker（sync）共用同一份語句；
本模組另外提供 worker 使用的同步執行函式。
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select, func, literal_column, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe
from app.models import (
    Exchange,
    FundingRateRecord,
    MarketCandle,
    OpenInterestRecord,
    OrderBookSnapshotRecord,
    TradingSymbol,
)
from app.modules.market_data.types import (
    Candle,
    FundingRate,
    InstrumentSpec,
    OpenInterestPoint,
    OrderBookSnapshot,
)

UPSERT_BATCH_SIZE = 1000
_CANDLE_KEY = ("symbol_id", "timeframe", "open_time")
_CANDLE_MUTABLE = (
    "close_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "volume_contracts",
    "quote_volume",
    "trade_count",
    "is_closed",
    "source",
)


@dataclass(frozen=True, slots=True)
class UpsertCounts:
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0

    def __add__(self, other: "UpsertCounts") -> "UpsertCounts":
        return UpsertCounts(
            self.inserted + other.inserted,
            self.updated + other.updated,
            self.unchanged + other.unchanged,
        )


def _chunks(rows: Sequence[dict[str, Any]], size: int) -> Iterable[Sequence[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


# ---- 標的 ----
def symbol_stmt(exchange_code: str, symbol: str) -> Select[tuple[TradingSymbol]]:
    return (
        select(TradingSymbol)
        .join(Exchange, Exchange.id == TradingSymbol.exchange_id)
        .where(Exchange.code == exchange_code.lower(), TradingSymbol.symbol == symbol)
    )


def symbols_stmt(exchange_code: str | None = None) -> Select[tuple[TradingSymbol, str]]:
    stmt = (
        select(TradingSymbol, Exchange.code)
        .join(Exchange, Exchange.id == TradingSymbol.exchange_id)
        .order_by(Exchange.code, TradingSymbol.symbol)
    )
    if exchange_code:
        stmt = stmt.where(Exchange.code == exchange_code.lower())
    return stmt


def find_symbol(session: Session, exchange_code: str, symbol: str) -> TradingSymbol | None:
    return session.scalar(symbol_stmt(exchange_code, symbol))


def apply_instrument_spec(row: TradingSymbol, spec: InstrumentSpec, synced_at: datetime) -> None:
    """把交易所回傳的合約規格寫入標的資料列。"""
    row.market_type = spec.market_type
    row.base_asset = spec.base_asset
    row.quote_asset = spec.quote_asset
    row.settle_asset = spec.settle_asset
    row.contract_value = spec.contract_value
    row.contract_value_currency = spec.contract_value_currency
    row.contract_multiplier = spec.contract_multiplier
    row.tick_size = spec.tick_size
    row.lot_size = spec.lot_size
    row.min_order_size = spec.min_order_size
    row.max_leverage = spec.max_leverage
    row.listed_at = spec.listed_at
    row.raw_spec = spec.raw
    row.spec_synced_at = synced_at


# ---- K 線 ----
def _candle_row(
    symbol_id: int, timeframe: Timeframe, candle: Candle, source: str
) -> dict[str, Any]:
    return {
        "symbol_id": symbol_id,
        "timeframe": timeframe.value,
        "open_time": candle.open_time,
        "close_time": timeframe.close_time(candle.open_time),
        "open": candle.open,
        "high": candle.high,
        "low": candle.low,
        "close": candle.close,
        "volume": candle.volume,
        "volume_contracts": candle.volume_contracts,
        "quote_volume": candle.quote_volume,
        "trade_count": candle.trade_count,
        "is_closed": candle.is_closed,
        "source": source,
    }


def upsert_candles(
    session: Session,
    symbol_id: int,
    timeframe: Timeframe,
    candles: Sequence[Candle],
    *,
    source: str,
) -> UpsertCounts:
    """寫入 K 線。

    - 不存在 → 新增。
    - 已存在且尚未收盤 → 以新資料更新（包含變成已收盤）。
    - 已存在且已收盤 → 不動。已收盤的 K 線是不可變的歷史事實。
    """
    rows = [_candle_row(symbol_id, timeframe, candle, source) for candle in candles]
    total = UpsertCounts()
    for batch in _chunks(rows, UPSERT_BATCH_SIZE):
        insert_stmt = pg_insert(MarketCandle).values(list(batch))
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=list(_CANDLE_KEY),
            set_={name: insert_stmt.excluded[name] for name in _CANDLE_MUTABLE},
            where=MarketCandle.is_closed.is_(False),
        ).returning(literal_column("(xmax = 0)").label("was_inserted"))
        flags = list(session.execute(stmt).scalars())
        inserted = sum(1 for flag in flags if flag)
        updated = len(flags) - inserted
        total = total + UpsertCounts(inserted, updated, len(batch) - len(flags))
    return total


def candles_stmt(
    symbol_id: int,
    timeframe: Timeframe,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    closed_only: bool = True,
    limit: int | None = None,
    newest_first: bool = False,
) -> Select[tuple[MarketCandle]]:
    """開盤時間落在 [start, end) 的 K 線。預設只回傳已收盤的 K 線。"""
    stmt = select(MarketCandle).where(
        MarketCandle.symbol_id == symbol_id, MarketCandle.timeframe == timeframe.value
    )
    if start is not None:
        stmt = stmt.where(MarketCandle.open_time >= start)
    if end is not None:
        stmt = stmt.where(MarketCandle.open_time < end)
    if closed_only:
        stmt = stmt.where(MarketCandle.is_closed.is_(True))
    order = MarketCandle.open_time.desc() if newest_first else MarketCandle.open_time.asc()
    stmt = stmt.order_by(order)
    return stmt.limit(limit) if limit is not None else stmt


def to_candle(row: MarketCandle) -> Candle:
    return Candle(
        open_time=row.open_time,
        open=row.open,
        high=row.high,
        low=row.low,
        close=row.close,
        volume=row.volume,
        is_closed=row.is_closed,
        volume_contracts=row.volume_contracts,
        quote_volume=row.quote_volume,
        trade_count=row.trade_count,
    )


def load_candles(
    session: Session,
    symbol_id: int,
    timeframe: Timeframe,
    start: datetime | None,
    end: datetime | None,
    *,
    closed_only: bool = True,
) -> list[Candle]:
    stmt = candles_stmt(symbol_id, timeframe, start=start, end=end, closed_only=closed_only)
    return [to_candle(row) for row in session.scalars(stmt)]


def candle_presence_stmt(
    symbol_id: int, timeframe: Timeframe, start: datetime, end: datetime
) -> Select[tuple[datetime, bool]]:
    """[start, end) 內每根 K 線的 `(open_time, is_closed)`，依時間排序。

    只取檢查完整性需要的兩個欄位，搭配串流讀取時記憶體用量與資料量無關。
    """
    return (
        select(MarketCandle.open_time, MarketCandle.is_closed)
        .where(
            MarketCandle.symbol_id == symbol_id,
            MarketCandle.timeframe == timeframe.value,
            MarketCandle.open_time >= start,
            MarketCandle.open_time < end,
        )
        .order_by(MarketCandle.open_time)
    )


def oldest_unclosed_open_time(
    session: Session, symbol_id: int, timeframe: Timeframe
) -> datetime | None:
    """最早一根尚未確認為已收盤的 K 線。"""
    stmt = select(func.min(MarketCandle.open_time)).where(
        MarketCandle.symbol_id == symbol_id,
        MarketCandle.timeframe == timeframe.value,
        MarketCandle.is_closed.is_(False),
    )
    return session.scalar(stmt)


def latest_candle_open_time(
    session: Session, symbol_id: int, timeframe: Timeframe, *, closed_only: bool = True
) -> datetime | None:
    stmt = select(func.max(MarketCandle.open_time)).where(
        MarketCandle.symbol_id == symbol_id, MarketCandle.timeframe == timeframe.value
    )
    if closed_only:
        stmt = stmt.where(MarketCandle.is_closed.is_(True))
    return session.scalar(stmt)


def coverage_stmt() -> Select[Any]:
    """每個標的 × 時間框架已收集的 K 線範圍與數量。"""
    closed = func.count().filter(MarketCandle.is_closed.is_(True))
    return (
        select(
            Exchange.code.label("exchange"),
            TradingSymbol.symbol,
            MarketCandle.timeframe,
            func.min(MarketCandle.open_time).label("first_open_time"),
            func.max(MarketCandle.open_time).label("last_open_time"),
            func.count().label("total_rows"),
            closed.label("closed_rows"),
        )
        .join(TradingSymbol, TradingSymbol.id == MarketCandle.symbol_id)
        .join(Exchange, Exchange.id == TradingSymbol.exchange_id)
        .group_by(Exchange.code, TradingSymbol.symbol, MarketCandle.timeframe)
        .order_by(Exchange.code, TradingSymbol.symbol, MarketCandle.timeframe)
    )


# ---- 其他市場資料 ----
def upsert_funding_rates(
    session: Session, symbol_id: int, rates: Sequence[FundingRate], *, source: str
) -> int:
    """寫入資金費率；已存在的結算時間不覆寫。回傳實際新增的筆數。"""
    if not rates:
        return 0
    rows = [
        {
            "symbol_id": symbol_id,
            "funding_time": rate.funding_time,
            "funding_rate": rate.funding_rate,
            "realized_rate": rate.realized_rate,
            "source": source,
        }
        for rate in rates
    ]
    stmt = (
        pg_insert(FundingRateRecord)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["symbol_id", "funding_time"])
        .returning(FundingRateRecord.funding_time)
    )
    return len(list(session.execute(stmt)))


def upsert_open_interest(
    session: Session, symbol_id: int, points: Sequence[OpenInterestPoint], *, source: str
) -> int:
    if not points:
        return 0
    rows = [
        {
            "symbol_id": symbol_id,
            "observed_at": point.timestamp,
            "open_interest": point.open_interest,
            "open_interest_base": point.open_interest_base,
            "open_interest_usd": point.open_interest_usd,
            "source": source,
        }
        for point in points
    ]
    stmt = (
        pg_insert(OpenInterestRecord)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["symbol_id", "observed_at"])
        .returning(OpenInterestRecord.observed_at)
    )
    return len(list(session.execute(stmt)))


def insert_order_book_snapshot(
    session: Session, symbol_id: int, snapshot: OrderBookSnapshot, *, source: str
) -> None:
    best_bid = snapshot.bids[0].price if snapshot.bids else None
    best_ask = snapshot.asks[0].price if snapshot.asks else None
    has_both = best_bid is not None and best_ask is not None
    session.add(
        OrderBookSnapshotRecord(
            symbol_id=symbol_id,
            captured_at=snapshot.timestamp,
            depth=max(len(snapshot.bids), len(snapshot.asks)),
            best_bid=best_bid,
            best_ask=best_ask,
            spread=(best_ask - best_bid) if has_both else None,  # type: ignore[operator]
            bids=[[level.price, level.size] for level in snapshot.bids],
            asks=[[level.price, level.size] for level in snapshot.asks],
            source=source,
        )
    )
