"""從 CSV / Parquet（含 TradingView 匯出）匯入 K 線。

用法（在 backend/ 目錄下）：

    uv run python -m scripts.import_candles \\
        --file ../data/raw/demo/okx_BTC-USDT-SWAP_1H_2026-11.csv \\
        --symbol BTC-USDT-SWAP --timeframe 1H

- 檔案中的時間若沒有時區資訊，必須用 `--timezone`（IANA 名稱）指定，系統不會自行假設。
- 成交量若是合約張數，加上 `--volume-unit contracts`（需要先同步過合約規格）。
- 已存在且已收盤的 K 線不會被覆寫。
- 檔案沒有 `is_closed` 欄位時，用 `--as-of` 指定檔案匯出的時間（帶時區），
  系統才能判斷最後一根 K 線是否已收盤；沒有指定時最後一根會以未收盤儲存。
- 只要有任何一列被拒絕就不會匯入；加上 `--allow-rejected` 才會只匯入有效的列。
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
from app.services.market_import import CandleImportRequest, VolumeUnit, import_candle_file
from scripts.cli_args import aware_datetime

logger = logging.getLogger("scripts.import_candles")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="從檔案匯入 K 線")
    parser.add_argument("--file", required=True, type=Path, help="CSV 或 Parquet 檔案路徑")
    parser.add_argument("--symbol", required=True, help="標的，例如 BTC-USDT-SWAP")
    parser.add_argument("--timeframe", required=True, type=parse_timeframe, help="例如 15m、1H")
    parser.add_argument("--exchange", default=None, help="交易所代碼；省略時使用預設交易所")
    parser.add_argument("--timezone", default=None, help="檔案中無時區時間所屬的時區（IANA 名稱）")
    parser.add_argument(
        "--volume-unit",
        default=VolumeUnit.BASE.value,
        choices=[unit.value for unit in VolumeUnit],
        help="成交量單位：base（預設）或 contracts（合約張數）",
    )
    parser.add_argument(
        "--as-of",
        default=None,
        type=aware_datetime,
        help="檔案內容的截止時間（匯出時間，需帶時區）；收盤時間晚於它的 K 線存成未收盤",
    )
    parser.add_argument(
        "--allow-rejected",
        action="store_true",
        help="有資料列被拒絕時仍匯入其餘有效的列（預設整個檔案都不匯入）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    request = CandleImportRequest(
        path=args.file,
        exchange=args.exchange or settings.default_exchange,
        symbol=args.symbol,
        timeframe=args.timeframe,
        naive_timezone=args.timezone,
        volume_unit=VolumeUnit(args.volume_unit),
        as_of=args.as_of,
        allow_rejected=args.allow_rejected,
    )
    try:
        with session_scope() as session:
            job = import_candle_file(session, request)
            summary = (
                job.id,
                job.rows_fetched,
                job.rows_inserted,
                job.rows_updated,
                job.rows_rejected,
            )
    except MarketDataError as exc:
        logger.error("匯入失敗：%s", exc)
        return 1
    logger.info("匯入成功 job=%s 檔案列數=%d 新增=%d 更新=%d 拒絕=%d", *summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
