"""時間框架定義與時間對齊工具。

所有支援的時間框架都以 UTC epoch 為基準對齊（1D 從 UTC 00:00 開始）。
週線、月線需要不同的對齊規則，目前不支援。
"""

from datetime import UTC, datetime, timedelta
from enum import StrEnum

_SECONDS_PER_MINUTE = 60
_SECONDS_PER_HOUR = 3600
_SECONDS_PER_DAY = 86400

# 系統接受的年份。更極端的時間換算成 UTC、或再往前後推算（暖機、觀察視窗）時，
# 會超出 datetime 可以表示的範圍；真實的市場資料也不會落在這個範圍之外
MIN_YEAR = 2000
MAX_YEAR = 2100
UNSUPPORTED_TIME_MESSAGE = f"時間必須介於 {MIN_YEAR} 年與 {MAX_YEAR} 年之間"


def is_supported_time(moment: datetime) -> bool:
    """只看 `moment` 自己標示的年份，不做時區換算——換算本身就可能超出範圍。"""
    return MIN_YEAR <= moment.year < MAX_YEAR


def ensure_utc(moment: datetime) -> datetime:
    """確認 datetime 帶有時區並轉成 UTC；不接受 naive datetime。"""
    if moment.tzinfo is None:
        raise ValueError(f"datetime 必須帶有時區資訊：{moment!r}")
    return moment.astimezone(UTC)


class Timeframe(StrEnum):
    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    H1 = "1H"
    H4 = "4H"
    D1 = "1D"

    @property
    def seconds(self) -> int:
        return _TIMEFRAME_SECONDS[self]

    @property
    def delta(self) -> timedelta:
        return timedelta(seconds=self.seconds)

    def floor(self, moment: datetime) -> datetime:
        """回傳包含 `moment` 的那根 K 線的開盤時間。"""
        epoch = int(ensure_utc(moment).timestamp())
        return datetime.fromtimestamp(epoch - epoch % self.seconds, tz=UTC)

    def ceil(self, moment: datetime) -> datetime:
        """回傳開盤時間不早於 `moment` 的第一根 K 線的開盤時間。"""
        floored = self.floor(moment)
        return floored if floored >= ensure_utc(moment) else floored + self.delta

    def is_aligned(self, moment: datetime) -> bool:
        aligned = ensure_utc(moment)
        return aligned.microsecond == 0 and int(aligned.timestamp()) % self.seconds == 0

    def close_time(self, open_time: datetime) -> datetime:
        """K 線的收盤時間，也就是這根 K 線「可以被知道」的最早時間。"""
        return ensure_utc(open_time) + self.delta

    def count_between(self, start: datetime, end: datetime) -> int:
        """開盤時間落在 [start, end) 內的 K 線數量。邊界帶有小數秒時也精確。"""
        start, end = ensure_utc(start), ensure_utc(end)
        if end <= start:
            return 0
        first = self.ceil(start)
        last = self.floor(end)
        if last >= end:  # 結尾剛好在邊界上：那一根的開盤時間不在區間內
            last -= self.delta
        if last < first:
            return 0
        return (last - first) // self.delta + 1


_TIMEFRAME_SECONDS: dict[Timeframe, int] = {
    Timeframe.M1: _SECONDS_PER_MINUTE,
    Timeframe.M5: 5 * _SECONDS_PER_MINUTE,
    Timeframe.M15: 15 * _SECONDS_PER_MINUTE,
    Timeframe.H1: _SECONDS_PER_HOUR,
    Timeframe.H4: 4 * _SECONDS_PER_HOUR,
    Timeframe.D1: _SECONDS_PER_DAY,
}

# 小時與日線允許大小寫混用；分鐘必須是小寫 m，因為大寫 M 通常代表「月」。
_ALIASES: dict[str, Timeframe] = {
    **{tf.value: tf for tf in Timeframe},
    "1h": Timeframe.H1,
    "4h": Timeframe.H4,
    "1d": Timeframe.D1,
}


MAX_ECHO_LENGTH = 32


def _shown(value: str) -> str:
    """錯誤訊息裡引用輸入值：過長的只顯示開頭，不把大量輸入原樣寫回去。"""
    if len(value) <= MAX_ECHO_LENGTH:
        return repr(value)
    return f"{value[:MAX_ECHO_LENGTH]!r}…（共 {len(value)} 個字元）"


def parse_timeframe(value: str) -> Timeframe:
    timeframe = _ALIASES.get(value.strip())
    if timeframe is None:
        supported = ", ".join(tf.value for tf in Timeframe)
        raise ValueError(f"不支援的時間框架：{_shown(value)}（支援：{supported}）")
    return timeframe
