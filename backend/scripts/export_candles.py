"""把資料庫中的 K 線匯出成 CSV / Parquet。

用法（在 backend/ 目錄下）：

    uv run python -m scripts.export_candles \\
        --symbol BTC-USDT-SWAP --timeframe 1H \\
        --start 2026-11-01T00:00:00Z --end 2026-12-01T00:00:00Z \\
        --out ../data/raw/demo/okx_BTC-USDT-SWAP_1H_2026-11.csv

- `--start` / `--end` 必須帶時區（例如結尾的 Z）；匯出開盤時間落在 [start, end) 的 K 線。
- 預設只匯出已收盤的 K 線，且不覆寫既有檔案。
"""

import argparse
import logging
from collections.abc import Sequence
from pathlib import Path

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.timeframes import parse_timeframe
from app.database.session import session_scope
from app.modules.market_data.errors import MarketDataError
from app.services.market_export import CandleExportRequest, export_candles
from scripts.cli_args import aware_datetime

logger = logging.getLogger("scripts.export_candles")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="把資料庫中的 K 線匯出成檔案")
    parser.add_argument("--symbol", required=True, help="標的，例如 BTC-USDT-SWAP")
    parser.add_argument("--timeframe", required=True, type=parse_timeframe, help="例如 15m、1H")
    parser.add_argument("--start", required=True, type=aware_datetime, help="起始時間（含）")
    parser.add_argument("--end", required=True, type=aware_datetime, help="結束時間（不含）")
    parser.add_argument("--out", required=True, type=Path, help="輸出檔案（.csv 或 .parquet）")
    parser.add_argument("--exchange", default=None, help="交易所代碼；省略時使用預設交易所")
    parser.add_argument("--include-unclosed", action="store_true", help="一併匯出尚未收盤的 K 線")
    parser.add_argument("--overwrite", action="store_true", help="覆寫既有檔案")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    request = CandleExportRequest(
        path=args.out,
        exchange=args.exchange or settings.default_exchange,
        symbol=args.symbol,
        timeframe=args.timeframe,
        start=args.start,
        end=args.end,
        include_unclosed=args.include_unclosed,
        overwrite=args.overwrite,
    )
    try:
        with session_scope() as session:
            count = export_candles(session, request)
    except MarketDataError as exc:
        logger.error("匯出失敗：%s", exc)
        return 1
    logger.info("匯出成功：%d 根 K 線 → %s", count, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
