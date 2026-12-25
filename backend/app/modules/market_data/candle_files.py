"""K 線檔案的讀寫：CSV（含 TradingView 匯出格式）與 Parquet。純函式，不碰資料庫。

讀檔時的原則：
- 時間一律轉成 UTC；沒有時區資訊的時間必須由呼叫端明確指定時區，不自行假設。
- 無法解析的資料列會列在 `row_errors`，不會被默默丟棄。
- 這裡只負責「讀得懂」；價格是否合理、時間是否對齊由 `validation` 模組判斷。
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import polars as pl
from polars.exceptions import NoDataError, PolarsError

from app.modules.market_data.errors import MarketDataError
from app.modules.market_data.types import Candle

FileFormat = Literal["csv", "parquet"]

_FORMAT_BY_SUFFIX: Mapping[str, FileFormat] = {
    ".csv": "csv",
    ".parquet": "parquet",
    ".pq": "parquet",
}

# 欄位別名（不分大小寫）。依序比對，取第一個存在的欄位。
_COLUMN_ALIASES: Mapping[str, tuple[str, ...]] = {
    "open_time": ("open_time", "timestamp", "datetime", "time", "date", "ts"),
    "open": ("open",),
    "high": ("high",),
    "low": ("low",),
    "close": ("close",),
    "volume": ("volume", "vol"),
    "volume_contracts": ("volume_contracts",),
    "quote_volume": ("quote_volume",),
    "trade_count": ("trade_count",),
    "is_closed": ("is_closed", "confirm"),
}
_REQUIRED_COLUMNS = ("open_time", "open", "high", "low", "close", "volume")

# 數字形式的時間必須落在 2000-01-01 到 2100-01-01 之間：
# 太小的值無法分辨是 epoch 還是 20260101 這類日期；太大的值多半是 20260101000000 這類
# 緊湊格式被誤認成 epoch。兩種都拒絕，不猜測。
MIN_EPOCH_SECONDS = 946_684_800
MAX_EPOCH_SECONDS = 4_102_444_800
# 依數值大小判斷 epoch 單位：(上限, 換算成秒要除以多少)
_EPOCH_UNITS = ((1e11, 1.0), (1e14, 1e3), (1e17, 1e6), (math.inf, 1e9))

_TRUE_TEXT = frozenset({"true", "t", "1", "yes", "y"})
_FALSE_TEXT = frozenset({"false", "f", "0", "no", "n"})

_OUTPUT_SCHEMA: Mapping[str, Any] = {
    "open_time": pl.Datetime("us", "UTC"),
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "volume_contracts": pl.Float64,
    "quote_volume": pl.Float64,
    "trade_count": pl.Int64,
    "is_closed": pl.Boolean,
}
_CSV_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class CandleFileError(MarketDataError):
    """檔案本身有問題（不存在、格式不支援、缺少必要欄位、沒有資料）。"""


@dataclass(frozen=True, slots=True)
class RowError:
    row: int
    """資料列編號（不含標題列，從 1 開始）。"""
    message: str


@dataclass(frozen=True, slots=True)
class ParsedCandleFile:
    candles: tuple[Candle, ...]
    row_errors: tuple[RowError, ...]
    total_rows: int
    file_format: FileFormat
    closed_flag_missing: bool = False
    """檔案沒有 `is_closed` 欄位，或有資料列沒填：無法得知最後一根 K 線是否已收盤。"""


def detect_format(path: Path) -> FileFormat:
    file_format = _FORMAT_BY_SUFFIX.get(path.suffix.lower())
    if file_format is None:
        supported = ", ".join(sorted(_FORMAT_BY_SUFFIX))
        raise CandleFileError(f"不支援的檔案格式 {path.suffix!r}（支援：{supported}）")
    return file_format


# ---- 時間 ----
@lru_cache(maxsize=32)
def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise CandleFileError(
            f"無法辨識的時區 {name!r}（請使用 IANA 名稱，例如 Asia/Taipei）"
        ) from exc


def _from_epoch(number: float) -> datetime:
    if not math.isfinite(number):
        raise ValueError("時間不是有限數值")
    divisor = next(divisor for limit, divisor in _EPOCH_UNITS if abs(number) < limit)
    seconds = number / divisor
    if not MIN_EPOCH_SECONDS <= seconds < MAX_EPOCH_SECONDS:
        raise ValueError(
            f"無法判斷時間格式：{number:g}（數字形式的時間必須是 2000 到 2100 年之間的 epoch）"
        )
    try:
        return datetime.fromtimestamp(seconds, UTC)
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError(f"時間超出可表示的範圍：{number:g}") from exc


def _localize(moment: datetime, naive_timezone: str | None) -> datetime:
    if moment.tzinfo is not None:
        return moment.astimezone(UTC)
    if naive_timezone is None:
        raise ValueError("時間沒有時區資訊，必須明確指定時區（naive_timezone / --timezone）")
    return moment.replace(tzinfo=_zone(naive_timezone)).astimezone(UTC)


def parse_timestamp(value: object, naive_timezone: str | None) -> datetime:
    """把檔案中的時間值轉成 UTC。

    支援：datetime / date、epoch（秒、毫秒、微秒、奈秒，依數值大小判斷）、ISO-8601 字串。
    沒有時區資訊的時間以 `naive_timezone`（IANA 名稱）解讀，並依該時區的日光節約規則換算。
    """
    if isinstance(value, datetime):
        return _localize(value, naive_timezone)
    if isinstance(value, date):
        return _localize(datetime.combine(value, time.min), naive_timezone)
    if isinstance(value, bool) or value is None:
        raise ValueError("時間是空的或格式錯誤")
    if isinstance(value, int | float):
        return _from_epoch(float(value))
    if not isinstance(value, str):
        raise ValueError(f"無法解析的時間型別：{type(value).__name__}")

    text = value.strip()
    if not text:
        raise ValueError("時間是空的")
    try:
        number = float(text)
    except ValueError:
        number = None
    if number is not None:
        return _from_epoch(number)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"無法解析的時間：{text!r}") from exc
    return _localize(parsed, naive_timezone)


# ---- 數值 ----
def _is_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _number(value: object, label: str) -> float:
    if _is_blank(value):
        raise ValueError(f"{label} 是空的")
    if isinstance(value, bool):
        raise ValueError(f"{label} 不是數值：{value!r}")
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 不是數值：{value!r}") from exc


def _optional_number(value: object, label: str) -> float | None:
    return None if _is_blank(value) else _number(value, label)


def _optional_count(value: object, label: str) -> int | None:
    number = _optional_number(value, label)
    if number is None:
        return None
    if not number.is_integer() or number < 0:
        raise ValueError(f"{label} 必須是非負整數：{value!r}")
    return int(number)


def _closed_flag(value: object) -> bool:
    """沒有這個欄位或值為空時暫時視為已收盤，並在 `closed_flag_missing` 標示出來；

    是否真的已收盤由匯入流程依時間判斷。
    """
    if _is_blank(value):
        return True
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE_TEXT:
        return True
    if text in _FALSE_TEXT:
        return False
    raise ValueError(f"is_closed 不是布林值：{value!r}")


# ---- 讀檔 ----
def _load_frame(path: Path, file_format: FileFormat) -> pl.DataFrame:
    try:
        if file_format == "csv":
            return pl.read_csv(path, infer_schema=False)  # 全部讀成字串，由本模組自行解析
        return pl.read_parquet(path)
    except NoDataError as exc:
        raise CandleFileError(f"檔案沒有資料：{path.name}") from exc
    except (PolarsError, OSError) as exc:
        raise CandleFileError(f"無法讀取檔案 {path.name}：{exc}") from exc


def _resolve_columns(names: Sequence[str]) -> dict[str, str]:
    """把檔案的欄位名稱對應到標準欄位；缺少必要欄位時一次列出全部。"""
    lookup = {name.strip().lstrip("\ufeff").lower(): name for name in names}
    resolved = {
        canonical: lookup[alias]
        for canonical, aliases in _COLUMN_ALIASES.items()
        for alias in aliases[::-1]  # 反向走訪，讓排在前面的別名最後寫入而勝出
        if alias in lookup
    }
    missing = [name for name in _REQUIRED_COLUMNS if name not in resolved]
    if missing:
        raise CandleFileError(
            f"缺少必要欄位：{', '.join(missing)}（檔案中的欄位：{', '.join(names)}）"
        )
    return resolved


def _row_to_candle(
    row: Mapping[str, Any], columns: Mapping[str, str], naive_timezone: str | None
) -> Candle:
    def cell(name: str) -> object:
        column = columns.get(name)
        return row[column] if column is not None else None

    try:
        open_time = parse_timestamp(cell("open_time"), naive_timezone)
    except ValueError as exc:
        raise ValueError(f"{columns['open_time']}：{exc}") from exc
    return Candle(
        open_time=open_time,
        open=_number(cell("open"), "open"),
        high=_number(cell("high"), "high"),
        low=_number(cell("low"), "low"),
        close=_number(cell("close"), "close"),
        volume=_number(cell("volume"), "volume"),
        is_closed=_closed_flag(cell("is_closed")),
        volume_contracts=_optional_number(cell("volume_contracts"), "volume_contracts"),
        quote_volume=_optional_number(cell("quote_volume"), "quote_volume"),
        trade_count=_optional_count(cell("trade_count"), "trade_count"),
    )


def read_candle_file(
    path: Path, *, naive_timezone: str | None = None, file_format: FileFormat | None = None
) -> ParsedCandleFile:
    """讀取 K 線檔案。檔案層級的問題拋出 `CandleFileError`；個別資料列的問題收集在結果中。"""
    resolved_format = file_format or detect_format(path)
    if not path.is_file():
        raise CandleFileError(f"找不到檔案：{path}")
    if naive_timezone is not None:
        _zone(naive_timezone)  # 時區名稱錯誤是設定問題，不應變成每一列的錯誤

    frame = _load_frame(path, resolved_format)
    if frame.height == 0:
        raise CandleFileError(f"檔案沒有資料：{path.name}")
    columns = _resolve_columns(frame.columns)

    closed_column = columns.get("is_closed")
    closed_flag_missing = closed_column is None
    candles: list[Candle] = []
    errors: list[RowError] = []
    for number, row in enumerate(frame.iter_rows(named=True), start=1):
        if closed_column is not None and _is_blank(row[closed_column]):
            closed_flag_missing = True
        try:
            candles.append(_row_to_candle(row, columns, naive_timezone))
        except ValueError as exc:
            errors.append(RowError(number, str(exc)))
    return ParsedCandleFile(
        tuple(candles), tuple(errors), frame.height, resolved_format, closed_flag_missing
    )


# ---- 寫檔 ----
def write_candle_file(
    path: Path, candles: Sequence[Candle], *, file_format: FileFormat | None = None
) -> None:
    """把 K 線寫成檔案。CSV 的時間為 ISO-8601（UTC，結尾 Z）；Parquet 為 UTC 的 datetime。"""
    if not candles:
        raise CandleFileError("沒有 K 線可以寫入")
    resolved_format = file_format or detect_format(path)
    frame = pl.DataFrame(
        {name: [getattr(candle, name) for candle in candles] for name in _OUTPUT_SCHEMA},
        schema=dict(_OUTPUT_SCHEMA),
    )
    try:
        if resolved_format == "parquet":
            frame.write_parquet(path)
        else:
            frame.with_columns(pl.col("open_time").dt.strftime(_CSV_TIME_FORMAT)).write_csv(path)
    except (PolarsError, OSError) as exc:
        raise CandleFileError(f"無法寫入檔案 {path}：{exc}") from exc


def scale_contract_volume(
    candles: Sequence[Candle], *, contract_value: float
) -> tuple[Candle, ...]:
    """把以「合約張數」表示的成交量換算成 base asset 數量，並保留原本的張數。"""
    if contract_value <= 0:
        raise ValueError("合約面值必須大於 0")
    return tuple(
        replace(candle, volume=candle.volume * contract_value, volume_contracts=candle.volume)
        for candle in candles
    )
