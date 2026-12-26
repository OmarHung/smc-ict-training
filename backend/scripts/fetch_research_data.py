"""下載策略研究用的 15 分鐘 K 線，存成本機檔案；不讀寫資料庫。

只印出筆數、範圍、缺漏與內容的雜湊，不印價格：封存資料在開封之前不可以看。

python -m scripts.fetch_research_data development BTC-USDT-SWAP
python -m scripts.fetch_research_data holdout BTC-USDT
"""

import argparse
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from app.adapters.exchanges.okx import OkxProvider
from app.core.config import get_settings
from app.services.research_data import (
    COLUMNS,
    PATH_TIMEFRAME,
    content_digest,
    development_file,
    holdout_file,
)

PAGE_SIZE = 300
RANGES = {
    "development": (datetime(2019, 12, 29, 21, tzinfo=UTC), datetime(2026, 12, 26, tzinfo=UTC)),
    "holdout": (datetime(2017, 1, 1, tzinfo=UTC), datetime(2020, 1, 1, tzinfo=UTC)),
}
SYMBOLS = {
    "development": ("BTC-USDT-SWAP", "ETH-USDT-SWAP"),
    "holdout": ("BTC-USDT", "ETH-USDT"),
}


def fetch(symbol: str, start: datetime, end: datetime) -> pl.DataFrame:
    rows: list[tuple] = []
    with closing(OkxProvider()) as provider:
        while end > start:
            page = provider.fetch_candles(symbol, PATH_TIMEFRAME, end=end, limit=PAGE_SIZE)
            if not page:
                break
            rows.extend(tuple(getattr(item, name) for name in COLUMNS) for item in page)
            end = page[0].open_time
    frame = pl.DataFrame(rows, schema=list(COLUMNS), orient="row")
    return frame.filter(pl.col("open_time") >= start).unique("open_time").sort("open_time")


def save(frame: pl.DataFrame, path: Path) -> None:
    if path.exists():
        raise SystemExit(f"{path} 已經存在；要重新下載請先自行移走")
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.write_parquet(path)


def describe(frame: pl.DataFrame, end: datetime) -> str:
    first = frame["open_time"][0]
    missing = PATH_TIMEFRAME.count_between(first, end) - len(frame)
    return f"{first:%Y-%m-%d %H:%M} 起 {len(frame)} 根，缺 {missing} 根\n{content_digest(frame)}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("purpose", choices=tuple(RANGES))
    parser.add_argument("symbol")
    arguments = parser.parse_args()
    if arguments.symbol not in SYMBOLS[arguments.purpose]:
        parser.error(f"symbol 只能是 {'、'.join(SYMBOLS[arguments.purpose])}")
    start, end = RANGES[arguments.purpose]
    locate = holdout_file if arguments.purpose == "holdout" else development_file
    path = locate(get_settings().data_dir, arguments.symbol)
    frame = fetch(arguments.symbol, start, end)
    save(frame, path)
    print(arguments.symbol, describe(frame, end))


if __name__ == "__main__":
    main()
