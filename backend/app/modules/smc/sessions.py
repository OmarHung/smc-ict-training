"""交易時段、Kill Zone 與 Macro 時間窗。

時段以「當地時間」定義（例如紐約時間 02:00–05:00），換算成 UTC 時使用 IANA 時區資料庫，
所以日光節約時間開始或結束後，同一個時段對應的 UTC 時間會自動跟著改變。
程式裡沒有任何寫死的 UTC 小時。

一根 K 線屬於哪個時段，以它的**開盤時間**判斷。
"""

from collections.abc import Mapping
from datetime import UTC, datetime, time, timedelta
from types import MappingProxyType
from zoneinfo import ZoneInfo

from app.core.timeframes import ensure_utc
from app.modules.smc.config import SessionConfig, SessionDefinition
from app.modules.smc.types import Bar, OpenPrice, SessionRange
from app.modules.smc.windows import Window, WindowRange, zone_info

_ONE_DAY = timedelta(days=1)


def session_window(definition: SessionDefinition, moment: datetime) -> Window | None:
    """`moment` 所在的那一段時段（UTC）；不在時段內時回傳 None。開始時間含、結束時間不含。"""
    zone = zone_info(definition.timezone)
    local = ensure_utc(moment).astimezone(zone)
    time_of_day = local.time()
    crosses_midnight = definition.end <= definition.start

    if not crosses_midnight:
        if not definition.start <= time_of_day < definition.end:
            return None
        start_date = local.date()
    elif time_of_day >= definition.start:
        start_date = local.date()
    elif time_of_day < definition.end:
        start_date = local.date() - _ONE_DAY  # 午夜之後：屬於前一天開始的那一段
    else:
        return None

    end_date = start_date + _ONE_DAY if crosses_midnight else start_date
    start = datetime.combine(start_date, definition.start, tzinfo=zone)
    end = datetime.combine(end_date, definition.end, tzinfo=zone)
    return Window(ensure_utc(start), ensure_utc(end))


class SessionTracker:
    """追蹤每個時段的高低點；時段結束時回報一次。"""

    def __init__(self, config: SessionConfig) -> None:
        self._definitions = config.sessions
        for definition in self._definitions:
            zone_info(definition.timezone)  # 時區名稱錯誤是設定問題，建立時就拒絕
        self._ranges = {definition.name: WindowRange() for definition in self._definitions}

    def active(self, moment: datetime) -> tuple[str, ...]:
        """`moment` 當下進行中的時段名稱（依設定的順序）。"""
        return tuple(
            definition.name
            for definition in self._definitions
            if session_window(definition, moment) is not None
        )

    def category(self, name: str) -> str:
        return next(d.category for d in self._definitions if d.name == name)

    def update(self, bar: Bar) -> list[SessionRange]:
        closed: list[SessionRange] = []
        for definition in self._definitions:
            window = session_window(definition, bar.open_time)
            for completed in self._ranges[definition.name].update(bar, window):
                closed.append(
                    SessionRange(
                        name=definition.name,
                        start=completed.start,
                        end=completed.end,
                        high=completed.high,
                        low=completed.low,
                        confirmed_at=completed.confirmed_at,
                    )
                )
        return closed


# 往回找幾天：日光節約時間跳過的當地時間那一天沒有這個時刻，要再往前一天
_OCCURRENCE_LOOKBACK_DAYS = 2


def latest_occurrence(local_time: time, zone: ZoneInfo, at: datetime) -> datetime | None:
    """`at`（含）之前，當地時間最近一次正好是 `local_time` 的時刻。

    日光節約時間跳過的那個當地時間，當天沒有這個時刻；重複的那一小時取較晚的一次。
    """
    today = at.astimezone(zone).date()
    moments: list[datetime] = []
    for days_back in range(_OCCURRENCE_LOOKBACK_DAYS + 1):
        wall = datetime.combine(today - timedelta(days=days_back), local_time, tzinfo=zone)
        for fold in (0, 1):
            moment = wall.replace(fold=fold).astimezone(UTC)
            if moment <= at and moment.astimezone(zone).time() == local_time:
                moments.append(moment)
    return max(moments, default=None)


class OpeningPrices:
    """固定時刻的開盤價（Midnight Open、Daily Open……）。

    只有「正好在那個時刻開盤」的 K 線才有這個開盤價；時間框架對不上時（例如用 4H K 線看
    冬令時間的紐約午夜）不回報，不會拿鄰近 K 線的價格代替。
    """

    def __init__(self, config: SessionConfig) -> None:
        self._definitions = [
            (definition, zone_info(definition.timezone)) for definition in config.opens
        ]
        self._latest: dict[str, OpenPrice] = {}

    @property
    def latest(self) -> Mapping[str, OpenPrice]:
        """每個開盤價最近一次的值。"""
        return MappingProxyType(self._latest)

    def current(self, as_of: datetime) -> dict[str, OpenPrice]:
        """到 `as_of` 為止仍然是「目前這一個」的開盤價。

        下一次的時刻已經過了卻沒有 K 線在那時開盤（資料缺漏，或時間框架對不上）時，
        上一次的開盤價已經過期，不列入——不會把昨天（甚至幾個月前）的當成今天的。
        """
        found: dict[str, OpenPrice] = {}
        for definition, zone in self._definitions:
            opened = self._latest.get(definition.name)
            if opened is None:
                continue
            if opened.time == latest_occurrence(definition.time, zone, as_of):
                found[definition.name] = opened
        return found

    def update(self, bar: Bar) -> list[OpenPrice]:
        found: list[OpenPrice] = []
        for definition, zone in self._definitions:
            if bar.open_time.astimezone(zone).time() != definition.time:
                continue
            opened = OpenPrice(definition.name, bar.open_time, bar.open, bar.close_time)
            self._latest[definition.name] = opened
            found.append(opened)
        return found
