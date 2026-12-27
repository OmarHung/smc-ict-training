"""下載公開的主動買賣量、溢價指數、資金費率與未平倉量。不需要金鑰，也不傳送任何個人資訊。"""

import csv
import io
import time
import zipfile
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import polars as pl

ARCHIVE = "https://data.binance.vision/data/futures/um"
BINANCE_API = "https://fapi.binance.com"
BYBIT_API = "https://api.bybit.com"
FIRST_DAY = date(2020, 1, 1)
LAST_DAY = date(2026, 12, 25)
"""和開發資料的最後一天相同（含）。"""
ATTEMPTS = 4
WORKERS = 6
HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
BYBIT_LIMIT = 200
type Rows = list[tuple[Any, ...]]


class SourceError(RuntimeError):
    """下載失敗或內容不是預期的格式。"""


def fetch(client: httpx.Client, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
    """暫時的錯誤重試；其他錯誤直接回報，不略過。"""
    for attempt in range(ATTEMPTS):
        try:
            response = client.get(url, params=params)
            if response.status_code < 500 and response.status_code != 429:
                response.raise_for_status()
                return response
        except httpx.TransportError as exc:
            if attempt == ATTEMPTS - 1:
                raise SourceError(f"連線失敗：{url}") from exc
        except httpx.HTTPStatusError as exc:
            raise SourceError(f"{exc.response.status_code}：{url}") from exc
        time.sleep(2**attempt)
    raise SourceError(f"重試 {ATTEMPTS} 次仍失敗：{url}")


def read_archive(content: bytes) -> Rows:
    """壓縮檔裡唯一的 CSV；有些檔案有標題列，有些沒有。"""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = archive.namelist()
        if len(names) != 1:
            raise SourceError(f"壓縮檔應該只有一個檔案：{names}")
        text = archive.read(names[0]).decode()
    return [tuple(row) for row in csv.reader(io.StringIO(text)) if row and row[0].isdigit()]


def archive_urls(kind: str, symbol: str) -> list[str]:
    """完整的月份用月檔，最後一個月用日檔。`kind`：klines 或 premiumIndexKlines。"""
    urls, month = [], FIRST_DAY
    while (month.year, month.month) < (LAST_DAY.year, LAST_DAY.month):
        urls.append(f"{ARCHIVE}/monthly/{kind}/{symbol}/15m/{symbol}-15m-{month:%Y-%m}.zip")
        month = (month + timedelta(days=32)).replace(day=1)
    while month <= LAST_DAY:
        urls.append(f"{ARCHIVE}/daily/{kind}/{symbol}/15m/{symbol}-15m-{month}.zip")
        month += timedelta(days=1)
    return urls


def download_candles(client: httpx.Client, kind: str, symbol: str) -> Rows:
    def one(url: str) -> Rows:
        return read_archive(fetch(client, url).content)

    with ThreadPoolExecutor(WORKERS) as pool:
        return [row for rows in pool.map(one, archive_urls(kind, symbol)) for row in rows]


def _moments() -> tuple[int, int]:
    first = datetime(FIRST_DAY.year, FIRST_DAY.month, FIRST_DAY.day, tzinfo=UTC)
    last = datetime(LAST_DAY.year, LAST_DAY.month, LAST_DAY.day, tzinfo=UTC) + timedelta(days=1)
    return int(first.timestamp() * 1000), int(last.timestamp() * 1000)


def download_funding(client: httpx.Client, symbol: str) -> Rows:
    start, end = _moments()
    rows: Rows = []
    while start < end:
        params = {"symbol": symbol, "startTime": start, "endTime": end - 1, "limit": 1000}
        found = fetch(client, f"{BINANCE_API}/fapi/v1/fundingRate", params).json()
        if not found:
            break
        rows.extend((int(item["fundingTime"]), float(item["fundingRate"])) for item in found)
        start = rows[-1][0] + 1
    return rows


def _windows(days: int) -> Iterator[tuple[int, int]]:
    start, end = _moments()
    step = days * DAY_MS
    for first in range(start, end, step):
        yield first, min(first + step, end) - 1


def download_open_interest(client: httpx.Client, symbol: str) -> Rows:
    """每小時一筆；一次最多 200 筆，所以每 8 天查一次。"""

    def one(window: tuple[int, int]) -> Rows:
        params = {
            "category": "linear",
            "symbol": symbol,
            "intervalTime": "1h",
            "startTime": window[0],
            "endTime": window[1],
            "limit": BYBIT_LIMIT,
        }
        body = fetch(client, f"{BYBIT_API}/v5/market/open-interest", params).json()
        if body.get("retCode") != 0:
            raise SourceError(f"Bybit 回報錯誤：{body.get('retMsg')}")
        items = body["result"]["list"]
        return [(int(item["timestamp"]), float(item["openInterest"])) for item in items]

    with ThreadPoolExecutor(WORKERS) as pool:
        return [row for rows in pool.map(one, _windows(8)) for row in rows]


def to_frame(rows: Rows, columns: Sequence[tuple[str, int, Callable[[Any], Any]]]) -> pl.DataFrame:
    """只留需要的欄位；`columns` 是（名稱、第幾欄、轉換）。第一欄是時間，依時間排序。"""
    data = {name: [convert(row[place]) for row in rows] for name, place, convert in columns}
    return pl.DataFrame(data).sort(columns[0][0])


CANDLES = (("time", 0, int), ("close", 4, float), ("volume", 5, float), ("taker_buy", 9, float))
PREMIUM = (("time", 0, int), ("premium", 4, float))
PAIRS = (("time", 0, int), ("value", 1, float))


def download_all(client: httpx.Client, symbol: str) -> dict[str, pl.DataFrame]:
    """`time` 是毫秒：K 線與溢價是開盤時間，資金費率是結算時間，未平倉量是取樣時間。"""
    return {
        "candles": to_frame(download_candles(client, "klines", symbol), CANDLES),
        "premium": to_frame(download_candles(client, "premiumIndexKlines", symbol), PREMIUM),
        "funding": to_frame(download_funding(client, symbol), PAIRS),
        "open_interest": to_frame(download_open_interest(client, symbol), PAIRS),
    }
