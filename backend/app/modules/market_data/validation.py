"""市場資料驗證：K 線的格式合理性、排序、重複、缺漏；資金費率的合理性。全部是純函式。"""

import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from itertools import pairwise
from typing import Literal

from app.core.timeframes import Timeframe
from app.modules.market_data.types import Candle, FundingRate

QualityStatus = Literal["pass", "warn", "fail"]

# 價格與成交量以 NUMERIC(30, 12) 儲存：整數部分最多 18 位
MAX_STORABLE_VALUE = 1e18
# 品質摘要中最多列出幾根「早該收盤卻仍未確認」的 K 線
MAX_LISTED_STALE_UNCLOSED = 50
# 單次結算的資金費率絕對值上限（1 = 100%）。真實的費率在百分之幾以內；超過代表資料有問題
MAX_ABS_FUNDING_RATE = 1.0


class IssueCode(StrEnum):
    NON_FINITE = "non_finite"
    NON_POSITIVE_PRICE = "non_positive_price"
    HIGH_BELOW_BODY = "high_below_body"
    LOW_ABOVE_BODY = "low_above_body"
    NEGATIVE_VOLUME = "negative_volume"
    OUT_OF_RANGE = "out_of_range"
    MISALIGNED_TIME = "misaligned_time"


@dataclass(frozen=True, slots=True)
class CandleIssue:
    open_time: datetime
    code: IssueCode
    message: str


@dataclass(frozen=True, slots=True)
class Gap:
    """一段連續缺漏的 K 線：`start` 與 `end` 分別是第一根與最後一根缺漏 K 線的開盤時間。"""

    start: datetime
    end: datetime
    missing: int


@dataclass(frozen=True, slots=True)
class NormalizedCandles:
    candles: tuple[Candle, ...]
    issues: tuple[CandleIssue, ...]
    duplicates_removed: int
    was_sorted: bool


@dataclass(frozen=True, slots=True)
class StoredSummary:
    """一段區間內「已儲存」K 線的完整性摘要。"""

    total_rows: int
    expected_rows: int
    missing_count: int
    unclosed_count: int
    stale_unclosed_count: int
    """收盤時間已過、卻仍未被確認為已收盤的 K 線數量。"""
    stale_unclosed: tuple[datetime, ...]
    """上述 K 線的開盤時間（最多列出 `MAX_LISTED_STALE_UNCLOSED` 根）。"""
    gaps: tuple[Gap, ...]


def validate_candle(candle: Candle, timeframe: Timeframe) -> tuple[CandleIssue, ...]:
    """檢查單根 K 線；回傳所有發現的問題（空 tuple 代表沒有問題）。"""
    found: list[CandleIssue] = []

    def flag(code: IssueCode, message: str) -> None:
        found.append(CandleIssue(candle.open_time, code, message))

    prices = (candle.open, candle.high, candle.low, candle.close)
    optional = (candle.volume_contracts, candle.quote_volume, candle.trade_count)
    amounts = (candle.volume, *(value for value in optional if value is not None))
    if not all(math.isfinite(value) for value in (*prices, *amounts)):
        flag(IssueCode.NON_FINITE, "價格或成交量不是有限數值")
        return tuple(found)

    if max(*prices, *amounts) >= MAX_STORABLE_VALUE:
        flag(IssueCode.OUT_OF_RANGE, "數值超出可儲存的範圍")
    if min(prices) <= 0:
        flag(IssueCode.NON_POSITIVE_PRICE, "價格必須大於 0")
    if candle.high < max(candle.open, candle.close):
        flag(IssueCode.HIGH_BELOW_BODY, "high 低於 open / close")
    if candle.low > min(candle.open, candle.close):
        flag(IssueCode.LOW_ABOVE_BODY, "low 高於 open / close")
    if min(amounts) < 0:
        flag(IssueCode.NEGATIVE_VOLUME, "成交量或成交筆數為負值")
    if not timeframe.is_aligned(candle.open_time):
        flag(IssueCode.MISALIGNED_TIME, f"開盤時間未對齊 {timeframe.value} 邊界")
    return tuple(found)


def confirm_closed(candle: Candle, timeframe: Timeframe, now: datetime) -> Candle:
    """收盤時間還沒到的 K 線一律視為未收盤，即使資料來源標示為已收盤。"""
    is_closed = candle.is_closed and timeframe.close_time(candle.open_time) <= now
    return candle if is_closed == candle.is_closed else replace(candle, is_closed=is_closed)


def _prefer(current: Candle, candidate: Candle) -> Candle:
    """同一時間有兩筆資料時：已收盤的優先；狀態相同則取較晚出現的那筆。"""
    if current.is_closed and not candidate.is_closed:
        return current
    return candidate


def normalize_candles(candles: Iterable[Candle], timeframe: Timeframe) -> NormalizedCandles:
    """排序、去除重複、剔除不合理的 K 線。被剔除的 K 線會列在 `issues`，不會被默默丟棄。"""
    items = list(candles)
    was_sorted = all(a.open_time <= b.open_time for a, b in pairwise(items))

    issues: list[CandleIssue] = []
    unique: dict[datetime, Candle] = {}
    duplicates = 0
    for item in items:
        problems = validate_candle(item, timeframe)
        if problems:
            issues.extend(problems)
            continue
        existing = unique.get(item.open_time)
        if existing is None:
            unique[item.open_time] = item
        else:
            duplicates += 1
            unique[item.open_time] = _prefer(existing, item)

    ordered = tuple(unique[key] for key in sorted(unique))
    return NormalizedCandles(ordered, tuple(issues), duplicates, was_sorted)


def find_gaps(
    open_times: Iterable[datetime], timeframe: Timeframe, range_start: datetime, range_end: datetime
) -> tuple[Gap, ...]:
    """找出 [range_start, range_end) 內缺漏的 K 線。`open_times` 必須已排序且不重複。

    只走訪 `open_times` 一次，所以可以直接接上資料庫的串流查詢。
    """
    step = timeframe.delta
    gaps: list[Gap] = []

    def add_gap(first_missing: datetime, next_present: datetime) -> None:
        missing = timeframe.count_between(first_missing, next_present)
        if missing > 0:
            gaps.append(Gap(first_missing, next_present - step, missing))

    expected = timeframe.floor(range_start)
    if expected < range_start:
        expected += step
    for open_time in open_times:
        if open_time < expected or open_time >= range_end:
            continue
        add_gap(expected, open_time)
        expected = open_time + step
    # 區間結尾若未對齊，最後一根開盤時間 < range_end 的 K 線仍在檢查範圍內
    end_boundary = timeframe.floor(range_end)
    if end_boundary < range_end:
        end_boundary += step
    add_gap(expected, end_boundary)
    return tuple(gaps)


def summarize_stored(
    rows: Iterable[tuple[datetime, bool]],
    timeframe: Timeframe,
    range_start: datetime,
    range_end: datetime,
    *,
    now: datetime,
) -> StoredSummary:
    """對 [range_start, range_end) 內已儲存的 K 線產生完整性摘要。

    `rows` 是依開盤時間排序的 `(open_time, is_closed)`。只走訪一次、不保留全部資料，
    記憶體用量與 K 線數量無關，所以一分鐘線回補數年也能檢查。
    """
    total = unclosed = stale_count = 0
    stale: list[datetime] = []

    def open_times() -> Iterator[datetime]:
        nonlocal total, unclosed, stale_count
        for open_time, is_closed in rows:
            if not range_start <= open_time < range_end:
                continue
            total += 1
            if not is_closed:
                unclosed += 1
                if timeframe.close_time(open_time) <= now:
                    stale_count += 1
                    if len(stale) < MAX_LISTED_STALE_UNCLOSED:
                        stale.append(open_time)
            yield open_time

    gaps = find_gaps(open_times(), timeframe, range_start, range_end)
    return StoredSummary(
        total_rows=total,
        expected_rows=timeframe.count_between(range_start, range_end),
        missing_count=sum(gap.missing for gap in gaps),
        unclosed_count=unclosed,
        stale_unclosed_count=stale_count,
        stale_unclosed=tuple(stale),
        gaps=gaps,
    )


# ---- 資金費率 ----
def _is_usable_rate(value: float) -> bool:
    return math.isfinite(value) and abs(value) <= MAX_ABS_FUNDING_RATE


def usable_funding_rates(rates: Iterable[FundingRate]) -> tuple[list[FundingRate], int]:
    """剔除不能用的資金費率；回傳（可以用的, 剔除的筆數）。

    不是有限的數值（NaN、無限大）或大到不合理的費率不可以進資料庫：它會直接算進持倉的損益與
    模型的特徵，而且存下來之後不會被覆寫。實際結算的費率有問題時整筆都不收。
    """
    usable: list[FundingRate] = []
    rejected = 0
    for rate in rates:
        values = [rate.funding_rate]
        if rate.realized_rate is not None:
            values.append(rate.realized_rate)
        if all(_is_usable_rate(value) for value in values):
            usable.append(rate)
        else:
            rejected += 1
    return usable, rejected
