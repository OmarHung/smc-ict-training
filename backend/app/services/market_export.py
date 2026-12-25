"""把資料庫中的 K 線匯出成檔案（CSV / Parquet）。

用途：建立離線可重現的資料檔（測試 fixture、示範資料、交付給其他工具）。
匯出的內容一律來自資料庫中實際存在的資料，不補值、不內插。
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.timeframes import Timeframe, ensure_utc
from app.modules.market_data.candle_files import detect_format, write_candle_file
from app.modules.market_data.errors import MarketDataError
from app.repositories.market_data import find_symbol, load_candles

logger = logging.getLogger(__name__)


class MarketExportError(MarketDataError):
    """匯出無法進行（標的不存在、區間內沒有資料、目標檔案已存在）。"""


@dataclass(frozen=True, slots=True)
class CandleExportRequest:
    path: Path
    exchange: str
    symbol: str
    timeframe: Timeframe
    start: datetime
    end: datetime
    """匯出開盤時間落在 [start, end) 的 K 線。"""
    include_unclosed: bool = False
    overwrite: bool = False


def export_candles(session: Session, request: CandleExportRequest) -> int:
    """匯出 K 線並回傳筆數。預設只匯出已收盤的 K 線，且不覆寫既有檔案。"""
    start, end = ensure_utc(request.start), ensure_utc(request.end)
    if end <= start:
        raise MarketExportError("end 必須晚於 start")
    detect_format(request.path)  # 先確認副檔名受支援，再去查資料庫
    if request.path.exists() and not request.overwrite:
        raise MarketExportError(f"檔案已存在：{request.path}（要覆寫請明確指定 overwrite）")

    symbol = find_symbol(session, request.exchange, request.symbol)
    if symbol is None:
        raise MarketExportError(f"找不到標的 {request.exchange}:{request.symbol}")

    candles = load_candles(
        session, symbol.id, request.timeframe, start, end, closed_only=not request.include_unclosed
    )
    if not candles:
        raise MarketExportError(
            f"{request.symbol} {request.timeframe.value} 在 {start.isoformat()} ～ "
            f"{end.isoformat()} 之間沒有資料"
        )

    request.path.parent.mkdir(parents=True, exist_ok=True)
    write_candle_file(request.path, candles)
    logger.info(
        "匯出完成 file=%s symbol=%s tf=%s rows=%d",
        request.path,
        request.symbol,
        request.timeframe.value,
        len(candles),
    )
    return len(candles)
