"""分析（規則引擎 + 資料庫）測試共用的建構工具。"""

from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe
from app.modules.market_data.types import Candle
from app.modules.smc.config import SmcConfig
from app.modules.smc.engine import SmcEngine
from app.modules.smc.types import Bar, EngineEvent
from app.repositories.market_data import upsert_candles
from tests.fixtures.bars import DEFAULT_TIMEFRAME, random_walk_bars

PRICE_DECIMALS = 2


def candles_from_bars(bars: Sequence[Bar], *, is_closed: bool = True) -> list[Candle]:
    return [
        Candle(bar.open_time, bar.open, bar.high, bar.low, bar.close, bar.volume, is_closed)
        for bar in bars
    ]


def store_bars(
    session: Session,
    symbol_id: int,
    bars: Sequence[Bar],
    *,
    timeframe: Timeframe = DEFAULT_TIMEFRAME,
    is_closed: bool = True,
) -> None:
    """把合成 K 線寫進測試交易（測試結束時會 rollback，不會留在資料庫）。"""
    candles = candles_from_bars(bars, is_closed=is_closed)
    upsert_candles(session, symbol_id, timeframe, candles, source="test")


def engine_output(bars: Sequence[Bar], config: SmcConfig) -> tuple[SmcEngine, list[EngineEvent]]:
    """直接執行規則引擎，作為「資料庫裡應該有什麼」的對照。"""
    engine = SmcEngine(config)
    events = [event for bar in bars for event in engine.on_bar(bar)]
    return engine, events


def priced_bars(count: int, *, seed: int) -> list[Bar]:
    """價格取到小數兩位的隨機合成 K 線。

    資料庫以固定小數位數儲存價格；小數位數有限的價格（真實行情都是）存入再讀出時不會改變，
    所以「直接執行引擎」與「經過資料庫再執行」可以逐位元比較。
    """

    def rounded(bar: Bar) -> Bar:
        values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
        prices = (round(value, PRICE_DECIMALS) for value in values)
        return Bar(bar.open_time, bar.close_time, *prices)

    return [rounded(bar) for bar in random_walk_bars(count, seed=seed)]
