"""開發資料之後的 15 分鐘 K 線，和 `forward_pattern_net` 共用同一份檔案。只讀公開行情。

補資料的規則和 `forward_pattern_net.new_candles` 相同；那支是已經固定的實驗（需要 PyTorch），
不改它，所以另外寫在這裡。
"""

import os
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl

from app.modules.research.catalog import DEVELOPMENT
from app.modules.smc.types import Bar
from app.services.research_data import PATH_TIMEFRAME
from scripts.fetch_research_data import fetch

CANDLE_FOLDER = Path(__file__).resolve().parents[2] / "data" / "raw" / "pattern_forward"
SETTLE_DELAY = timedelta(minutes=1)
"""K 線收盤後等一下再下載，避免拿到交易所還沒確認的最後一根。"""


class CandleGapError(Exception):
    """新的 K 線有缺漏，這次不能用。"""


def new_candles(symbol: str, now: datetime, folder: Path = CANDLE_FOLDER) -> list[Bar]:
    """先補上還沒有的，再確認中間沒有缺；有缺就不存檔。"""
    path = folder / f"{symbol}.parquet"
    saved = pl.read_parquet(path) if path.is_file() else None
    start = DEVELOPMENT.end if saved is None else saved["open_time"][-1] + PATH_TIMEFRAME.delta
    end = PATH_TIMEFRAME.floor(now - SETTLE_DELAY)
    if start < end:
        added = fetch(symbol, start, end)
        saved = added if saved is None else pl.concat([saved, added])
        if len(saved) != PATH_TIMEFRAME.count_between(DEVELOPMENT.end, end):
            raise CandleGapError(f"{symbol} 的新 K 線有缺漏，這次不記錄；請稍後再更新")
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        saved.write_parquet(temporary)
        os.replace(temporary, path)
    if saved is None:
        return []
    return [Bar(row[0], row[0] + PATH_TIMEFRAME.delta, *row[1:]) for row in saved.iter_rows()]
