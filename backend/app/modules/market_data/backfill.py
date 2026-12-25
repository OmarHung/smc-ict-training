"""歷史 K 線回補的分頁邏輯。

交易所的歷史 K 線 API 普遍是「給一個時間點，回傳更早的 N 根」，
所以回補是由新到舊往回翻頁，直到涵蓋要求的起點或交易所沒有更早的資料。
"""

from collections.abc import Iterator
from datetime import datetime

from app.core.timeframes import Timeframe, ensure_utc
from app.modules.market_data.errors import ProviderProtocolError
from app.modules.market_data.provider import CandleSource
from app.modules.market_data.types import Candle


def iter_candle_pages(
    source: CandleSource,
    symbol: str,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
    *,
    resume_before: datetime | None = None,
) -> Iterator[list[Candle]]:
    """逐頁產生開盤時間落在 [start, end) 的 K 線（每頁由舊到新，頁與頁之間由新到舊）。

    `resume_before`：上次中斷時已經回補到的位置。提供時會從這裡繼續往回，
    不重新抓取已完成的部分（斷線恢復用）。
    """
    start, end = ensure_utc(start), ensure_utc(end)
    cursor = min(end, ensure_utc(resume_before)) if resume_before else end

    while cursor > start:
        page = source.fetch_candles(
            symbol, timeframe, end=cursor, limit=source.max_candles_per_request
        )
        if not page:
            return  # 交易所沒有更早的資料了

        oldest = page[0].open_time
        if oldest >= cursor:
            raise ProviderProtocolError(
                f"分頁游標沒有前進：要求早於 {cursor.isoformat()} 的資料，"
                f"卻收到 {oldest.isoformat()}"
            )

        in_range = [candle for candle in page if start <= candle.open_time < end]
        if in_range:
            yield in_range
        cursor = oldest


def iter_candle_pages_forward(
    source: CandleSource,
    symbol: str,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
    *,
    resume_from: datetime | None = None,
) -> Iterator[tuple[list[Candle], datetime]]:
    """由舊到新逐段產生開盤時間落在 [start, end) 的 K 線，並回報已完成到哪個時間點。

    增量同步使用這個方向：進度永遠是連續的，中途失敗也不會在「已有資料」與
    「最新資料」之間留下沒人知道的空洞。每次產生 `(該段的 K 線, 已完成到的時間)`；
    該段沒有資料時 K 線為空串列，但仍會回報進度。
    """
    start, end = ensure_utc(start), ensure_utc(end)
    cursor = max(start, ensure_utc(resume_from)) if resume_from else start
    window = source.max_candles_per_request * timeframe.delta

    while cursor < end:
        window_end = min(cursor + window, end)
        yield _fetch_window(source, symbol, timeframe, cursor, window_end), window_end
        cursor = window_end


def _fetch_window(
    source: CandleSource, symbol: str, timeframe: Timeframe, start: datetime, end: datetime
) -> list[Candle]:
    """取得 [start, end) 內的全部 K 線（由舊到新）。

    不假設資料來源一次就給滿整個區段：只要拿到的最舊一根還沒接到 `start`，
    就繼續往回要，直到接上或來源沒有更早的資料為止。
    資料完整時每個區段只需要一次請求。
    """
    collected: list[Candle] = []
    page_end = end
    while page_end > start:
        page = source.fetch_candles(
            symbol, timeframe, end=page_end, limit=source.max_candles_per_request
        )
        if not page:
            break
        if any(candle.open_time >= page_end for candle in page):
            raise ProviderProtocolError(
                f"收到不早於 {page_end.isoformat()} 的 K 線，資料來源未遵守 end 參數"
            )
        collected = [candle for candle in page if candle.open_time >= start] + collected
        page_end = page[0].open_time
    return collected
