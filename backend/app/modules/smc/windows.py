"""時間視窗內的高低點累積：前一日 / 週 / 月與交易時段共用。

**哪些 K 線算在視窗內**：整根都落在視窗裡的 K 線（開盤不早於視窗開頭、收盤不晚於視窗結尾）。
跨過視窗邊界的 K 線，高低點有一部分發生在視窗之外，不屬於這個視窗。

**什麼時候回報**：視窗結束、而且視窗內最後一根 K 線已收盤時。

- 正常情況：視窗內最後一根 K 線收盤時回報，確認時間是那根 K 線的收盤時間（等於視窗的結尾）。
- 最後一根 K 線缺漏時：等到下一根（視窗之後的）K 線出現才回報，確認時間是視窗的結尾，
  不會晚於觸發回報的那根 K 線的開盤時間。

兩種情況的確認時間都晚於前一根 K 線的收盤時間，所以「只送入前 N 根 K 線」與
「送入全部 K 線」在同一個時間點看到的結果完全相同。

**不回報的情況**（算出來的不是整個視窗的高低點）：

- 視窗開頭沒有 K 線：資料從視窗中途才開始，或 K 線的開盤時間對不上視窗的開頭
  （例如用 1H K 線看 08:30 開始的時段）。
- 有 K 線跨過視窗的結尾（例如用 4H K 線看 3 小時的時段）。

也就是說，時間框架必須對得上視窗的邊界，才會有這個視窗的高低點。
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.modules.smc.types import Bar

Period = Literal["day", "week", "month"]
_ONE_DAY = timedelta(days=1)


MAX_SHOWN_NAME = 80


def zone_info(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError, TypeError) as exc:
        # OSError：名稱剛好是時區資料庫裡的目錄（例如 "America"）
        shown = str(name)[:MAX_SHOWN_NAME]  # 輸入可能很長，訊息裡只引用開頭
        raise ValueError(f"無法辨識的時區 {shown!r}（請使用 IANA 名稱）") from exc


@dataclass(frozen=True, slots=True)
class Window:
    """一段時間 [start, end)，UTC。"""

    start: datetime
    end: datetime


def period_window(period: Period, moment: datetime, zone: ZoneInfo) -> Window:
    """`moment` 所在的日 / 週（週一開始）/ 月，界線依 `zone` 的當地時間決定。"""
    local = moment.astimezone(zone)
    day_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "day":
        start, end = day_start, day_start + _ONE_DAY
    elif period == "week":
        start = day_start - local.weekday() * _ONE_DAY
        end = start + 7 * _ONE_DAY
    else:
        start = day_start.replace(day=1)
        end = (start + 32 * _ONE_DAY).replace(day=1)
    # 同一個時區內的加減是以當地時間計算，跨過日光節約時間的切換日仍會落在當地午夜
    return Window(start.astimezone(UTC), end.astimezone(UTC))


@dataclass(frozen=True, slots=True)
class CompletedRange:
    start: datetime
    end: datetime
    high: float
    low: float
    confirmed_at: datetime
    open: float
    """視窗內第一根 K 線的開盤價。"""
    close: float
    """視窗內最後一根 K 線的收盤價。"""
    high_time: datetime
    """最高價所在的 K 線；有多根相同時取最早的一根。"""
    low_time: datetime


class _Running:
    __slots__ = (
        "close",
        "covered_from_start",
        "high",
        "high_time",
        "low",
        "low_time",
        "open",
        "reported",
        "window",
    )

    def __init__(self, window: Window, bar: Bar) -> None:
        self.window = window
        self.open, self.close = bar.open, bar.close
        self.high, self.high_time = bar.high, bar.open_time
        self.low, self.low_time = bar.low, bar.open_time
        self.reported = False
        self.covered_from_start = bar.open_time == window.start

    def extend(self, bar: Bar) -> None:
        if bar.high > self.high:
            self.high, self.high_time = bar.high, bar.open_time
        if bar.low < self.low:
            self.low, self.low_time = bar.low, bar.open_time
        self.close = bar.close

    def complete(self) -> CompletedRange:
        # 視窗內的 K 線收盤都不晚於視窗結尾，所以確認時間就是視窗的結尾
        self.reported = True
        window = self.window
        return CompletedRange(
            start=window.start,
            end=window.end,
            high=self.high,
            low=self.low,
            confirmed_at=window.end,
            open=self.open,
            close=self.close,
            high_time=self.high_time,
            low_time=self.low_time,
        )


class WindowRange:
    """追蹤目前所在的視窗；視窗結束時回報它的高低點，每個視窗只回報一次。"""

    def __init__(self) -> None:
        self._running: _Running | None = None

    def update(self, bar: Bar, window: Window | None) -> list[CompletedRange]:
        """`window` 是這根 K 線的開盤時間所在的視窗；不在任何視窗內時為 None。"""
        is_inside = window is not None and bar.close_time <= window.end

        completed: list[CompletedRange] = []
        running = self._running
        if running is not None and (not is_inside or window.start != running.window.start):
            straddles_end = bar.open_time < running.window.end
            if not running.reported and running.covered_from_start and not straddles_end:
                completed.append(running.complete())
            running = self._running = None
        if window is None or not is_inside:
            return completed

        if running is None:
            running = self._running = _Running(window, bar)
        else:
            running.extend(bar)
        can_report = not running.reported and running.covered_from_start
        if can_report and bar.close_time >= window.end:
            completed.append(running.complete())
        return completed
